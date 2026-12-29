# -*- coding: utf-8 -*-
"""Material dependency graph, state comparison and component-level update."""
from __future__ import annotations

from . import common as c
from . import materials as mat

SEMANTIC_DEPS = {
    "primer": ["substrate"], "paint": ["primer", "substrate"],
    "paint_variation": ["paint"], "chips": ["paint", "primer"], "oxidized_chips": ["chips", "paint"],
    "fresh_chips": ["paint", "primer"], "scratches": ["paint"], "deep_scratches": ["paint", "primer"],
    "exposed_metal": ["primer", "substrate"], "rust": ["exposed_metal", "chips"], "oxidation": ["rust"],
    "dirt": ["substrate"], "dust": ["substrate"], "oil": ["substrate"], "humidity": ["substrate"],
    "edge_wear": ["paint"], "polish": ["paint", "substrate"], "casting": ["substrate"],
    "humidity": ["paint", "substrate"], "moss": ["dirt"], "soot": ["dirt"],
    "decal_wear": ["paint", "primer"],
}


def build_graph(template: dict) -> dict:
    layers = template.get("layers", [])
    names = [l["name"] for l in layers]
    by_comp = {}
    for l in layers:
        by_comp.setdefault(l.get("component", ""), []).append(l["name"])
    nodes, edges, missing = [], [], []
    comp_to_layer = {c_: v[0] for c_, v in by_comp.items() if v}
    for l in layers:
        name, comp = l["name"], l.get("component", "")
        nodes.append({"name": name, "component": comp})
        deps = [comp_to_layer[l["mask_parent"]]] if l.get("mask_parent") in comp_to_layer else []
        if isinstance(l.get("depends_on"), list):
            deps.extend(l["depends_on"])
        for cdep in SEMANTIC_DEPS.get(comp, []):
            if cdep in comp_to_layer and comp_to_layer[cdep] != name:
                deps.append(comp_to_layer[cdep])
        if isinstance(l.get("mask"), dict):
            for anchor in (l["mask"].get("depends_on"), l["mask"].get("anchor")):
                if isinstance(anchor, str):
                    deps.append(anchor)
        for dep in sorted(set(deps)):
            if dep not in names:
                missing.append({"layer": name, "dependency": dep})
            elif dep != name:
                edges.append({"from": name, "to": dep})
    # cycle check (dependency -> required layer)
    adj = {n: [] for n in names}
    for e in edges:
        adj[e["from"]].append(e["to"])
    state, order, cycles = {}, [], []
    def visit(n, stack):
        st = state.get(n, 0)
        if st == 1:
            cycles.append(stack[stack.index(n):] + [n] if n in stack else [n])
            return
        if st == 2:
            return
        state[n] = 1; stack.append(n)
        for d in adj.get(n, []):
            visit(d, stack)
        stack.pop(); state[n] = 2; order.append(n)
    for n in names:
        visit(n, [])
    # creation order bottom-to-top must place dependencies before dependents
    rank = {n: i for i, n in enumerate(names)}
    recommended = sorted(names, key=lambda n: (max([rank.get(d, 0) for d in adj[n]] or [0]), rank[n]))
    return {"template_id": template.get("id"), "name": template.get("name"), "nodes": nodes,
            "edges": edges, "missing_dependencies": missing, "cycles": cycles,
            "valid": not cycles and not missing, "topological_order": list(reversed(order)),
            "recommended_build_order": recommended, "components": sorted(by_comp)}


def _component_map(template: dict):
    return {k: [l["name"] for l in template.get("layers", []) if l.get("component") == k]
            for k in sorted({l.get("component", "") for l in template.get("layers", [])})}


def inspect_dependencies(p, server):
    if p.get("template") or p.get("template_id") or p.get("material"):
        template = mat.get_template(p.get("template") or p.get("template_id") or p.get("material"))
        graph = build_graph(template)
        graph["status"] = "success"
        graph["component_layers"] = _component_map(template)
        graph["anchors_supported"] = True
        graph["mask_links"]=[dict(source=x["mask_parent"],target=x["component"]) for x in template["layers"] if x.get("mask_parent")]
        return graph
    if p.get("layers") and isinstance(p.get("layers"), list):
        graph = build_graph({"id": "inline", "name": p.get("name", "inline"), "layers": p["layers"]})
        graph["status"] = "success"
        return graph
    raise ValueError("Supply template id or inline layers array")


def _find_group(server, p):
    from . import authoring as a
    from . import effects as fx
    import substance_painter.layerstack as ls
    stack = a._stack(p)
    nodes = fx.layers(stack)
    if p.get("uid"):
        group = a._lookup(nodes, p["uid"])
    elif p.get("name"):
        matches = [n for n in nodes if n.get_name() == p["name"]]
        if len(matches) != 1:
            raise ValueError("Expected one material group by name")
        group = matches[0]
    else:
        raise ValueError("Supply material group uid or name")
    if not isinstance(group, ls.GroupLayerNode):
        raise ValueError("Target is not a group")
    return stack, group


def compare_state(server, p):
    stack, group = _find_group(server, p)
    built = mat._BUILT.get(mat.material_key(stack,group), {})
    template_id = p.get("template") or built.get("template_id")
    if not template_id:
        raise ValueError("template is required when the group was not built in this session")
    base_params = dict(built.get("params", {}))
    base_params.update(p.get("parameters") or {})
    plan = mat.material_plan(template_id, group.get_name(), base_params)
    from . import effects as fx
    children = {n.get_name(): n for n in group.sub_layers()}
    changes, conflicts, missing = [], [], []
    old_expected = built.get("expected", {})
    for layer in plan["layers"]:
        node = children.get(layer["name"])
        if node is None:
            missing.append({"layer": layer["name"], "reason": "missing in group"})
            continue
        current = mat._layer_signature(node, stack)
        expected = old_expected.get(layer["name"])
        if expected is not None and current != expected:
            for field in sorted(set(current) | set(expected)):
                if current.get(field) != expected.get(field):
                    conflicts.append({"uid": str(node.uid()), "layer_path": [group.get_name(), layer["name"]],
                                      "field": field, "expected": expected.get(field),
                                      "current": current.get(field),
                                      "proposed": {"color": layer["color"], "opacity": layer["opacity"]},
                                      "actions": ["SKIP_MODIFIED", "EXPLICIT_OVERWRITE", "CREATE_VARIANT"]})
        proposed = {"color": layer["color"], "roughness": layer["roughness"],
                    "metalness": layer["metalness"], "opacity": layer["opacity"]}
        cur_state = {"color": (current.get("channels") or {}).get("BaseColor", {}).get("value"),
                     "opacity": (current.get("channels") or {}).get("BaseColor",{}).get("opacity")}
        changes.append({"uid": str(node.uid()), "layer": layer["name"], "current": cur_state,
                        "proposed": proposed, "user_modified": bool(expected is not None and current != expected)})
    return {"status": "success", "group_uid": str(group.uid()), "name": group.get_name(),
            "template_id": template_id, "parameters": plan["parameters"],
            "changes": changes, "conflicts": conflicts, "missing_layers": missing,
            "user_edits_detected": bool(conflicts), "rollback_available": False,
            "checkpoint": None, "note": "Comparison uses the last material build recorded in this Painter session."}


def update_components(server, p):
    strategy = str(p.get("strategy", "SKIP_MODIFIED")).upper()
    if strategy not in ("SKIP_MODIFIED", "UPDATE_UNCHANGED", "CREATE_VARIANT", "EXPLICIT_OVERWRITE"):
        raise ValueError("Unknown update strategy: " + strategy)
    stack, group = _find_group(server, p)
    built = mat._BUILT.get(mat.material_key(stack,group), {})
    template_id = p.get("template") or built.get("template_id")
    if not template_id:
        raise ValueError("template is required when the group was not built in this session")
    base_params = dict(built.get("params", {}))
    base_params.update(p.get("parameters") or {})
    components = p.get("components")
    plan = mat.material_plan(template_id, group.get_name(), base_params, components,
                             p.get("disable_components"))
    selected = set(p.get("components") or [l["component"] for l in plan["layers"]])
    report = {"status": "preview", "operation_id": None, "group_uid": str(group.uid()),
              "strategy": strategy, "template_id": template_id, "created": [], "modified": [],
              "skipped": [], "warnings": [], "errors": [], "conflicts": [],
              "checkpoint": None, "rollback_available": False, "restore_errors": [], "elapsed_ms": 0}
    if p.get("execute") is not True:
        report["planned_changes"] = [{"layer": l["name"], "component": l["component"],
                                      "color": l["color"], "opacity": l["opacity"]} for l in plan["layers"]
                                     if l["component"] in selected]
        return report
    if strategy == "CREATE_VARIANT":
        new_name = p.get("variant_name") or (group.get_name() + " Variant")
        args = {"template": template_id, "name": new_name, "parameters": plan["parameters"],
                "components": components, "disable_components": p.get("disable_components"),
                "execute": True}
        for key in ("texture_set", "stack", "parent_uid"):
            if key in p:
                args[key] = p[key]
        if group.get_parent(): args["parent_uid"]=str(group.get_parent().uid())
        res = mat.build_material(server, args)
        report.update(status=res.get("status", "success"), created=res.get("created", []),
                      warnings=list(res.get("warnings", [])), errors=list(res.get("errors", [])),
                      variant_group_uid=res.get("group_uid"))
        return report
    from . import effects as fx
    import substance_painter.layerstack as ls
    children = {n.get_name(): n for n in group.sub_layers()}
    old_expected = built.get("expected", {})
    if len(children)!=len(group.sub_layers()): raise ValueError("Duplicate child names")
    overwrite = strategy == "EXPLICIT_OVERWRITE"
    with ls.ScopedModification("MCP material components: " + group.get_name()):
        for layer in plan["layers"]:
            if layer["component"] not in selected:
                report["skipped"].append({"layer": layer["name"], "reason": "component not selected"})
                continue
            node = children.get(layer["name"])
            if node is None:
                report["skipped"].append({"layer": layer["name"], "reason": "missing in existing group"})
                continue
            if not isinstance(node, ls.FillLayerNode):
                report["skipped"].append({"layer": layer["name"], "reason": "not a fill layer"})
                continue
            current = mat._layer_signature(node, stack)
            modified = current != old_expected.get(layer["name"])
            if modified and not overwrite:
                diffs = [k for k in sorted(set(current) | set(old_expected.get(layer["name"],{})))
                         if current.get(k) != old_expected.get(layer["name"],{}).get(k)]
                report["conflicts"].append({"uid": str(node.uid()),
                                            "layer_path": [group.get_name(), layer["name"]],
                                            "changed_fields": diffs, "expected": old_expected.get(layer["name"]),
                                            "current": current,
                                            "actions": ["SKIP_MODIFIED", "EXPLICIT_OVERWRITE", "CREATE_VARIANT"]})
                report["skipped"].append({"layer": layer["name"], "reason": "user-modified layer protected"})
                continue
            try:
                channels = {ch.name: ch for ch in stack.all_channels()}
                values = {"BaseColor": layer["color"], "SpecularRoughness": layer["roughness"],
                          "BaseMetalness": layer["metalness"]}
                if abs(layer.get("height", 0.0)) > 1e-9 and "Height" in channels:
                    values["Height"] = layer["height"]
                for name, value in values.items():
                    if name in channels and channels[name] in node.active_channels:
                        if isinstance(value, list):
                            node.set_source(channels[name], ls.Color(*value))
                        elif name == "BaseColor":
                            node.set_source(channels[name], ls.Color(value, value, value))
                        else:
                            node.set_source(channels[name], ls.Color(value,value,value))
                for ch in node.active_channels:
                    node.set_opacity(layer.get("opacity", 1.0), ch)
                mode_name = layer.get("blend", "Normal")
                if mode_name in ls.BlendingMode.__members__:
                    try:
                        node.set_blending_mode(ls.BlendingMode.__members__[mode_name], channels.get("BaseColor"))
                    except Exception as exc:
                        report["warnings"].append({"layer": layer["name"], "blending": str(exc)})
                projection = layer.get("projection")
                if p.get("update_projection") is True and projection:
                    details=[it for it in node.mask_effects() if it.get_name()==node.get_name()+" detail"] if node.has_mask() else []
                    if not details:
                        report["warnings"].append({"layer":layer["name"],"reason":"No generated detail map to project"})
                    for detail in details:
                        fx.projection(detail,dict(mode="UV",scale=projection["scale"],offset=projection["offset"],
                                      rotation=float(p.get("rotation",0))),True)
                        src=detail.get_source(None)
                        if hasattr(src,"get_parameters") and "$randomseed" in src.get_parameters():
                            src.set_parameters({"$randomseed":layer["seed"]})
                old_expected[layer["name"]] = mat._layer_signature(node, stack)
                report["modified"].append({"uid": str(node.uid()), "layer": layer["name"],
                                           "component": layer["component"]})
            except Exception as exc:
                report["errors"].append({"layer": layer["name"], "error": str(exc)})
    if not report["conflicts"]:
        mat._BUILT[mat.material_key(stack,group)] = {"template_id": plan["template_id"], "params": plan["parameters"],
                                        "expected": old_expected, "stack": stack.name(), "layers": plan["layers"]}
    report["status"] = "partial" if report["errors"] or report["conflicts"] else "success"
    if report["errors"] and not report["modified"]:
        report["status"] = "failed"
    return report


def handle(action, p, server):
    if action == "inspect_material_dependencies":
        return inspect_dependencies(p, server)
    if action == "compare_material_state":
        return compare_state(server, p)
    if action == "update_material_components":
        return update_components(server, p)
    raise ValueError("Unknown material graph action: " + action)
