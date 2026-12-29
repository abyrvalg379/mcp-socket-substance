# -*- coding: utf-8 -*-
"""Decal / marking placement plans and lazy Painter adapter."""
from __future__ import annotations

from pathlib import Path

from . import common as c

_DECALS = {}
SUPPORTED_EXT = (".png", ".tif", ".tiff", ".tga", ".jpg", ".jpeg", ".exr", ".svg")
PROJECTIONS = ("Planar", "UV", "Triplanar", "Spherical", "Cylindrical")


def plan_decal(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise ValueError("Decal spec must be an object")
    name = spec.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Decal name is required")
    image = spec.get("image")
    if not image or not Path(image).is_file():
        raise ValueError("Decal image file not found: %s" % image)
    ext = Path(image).suffix.lower()
    if ext not in SUPPORTED_EXT:
        raise ValueError("Unsupported decal image format: " + ext)
    projection = spec.get("projection", "Planar")
    if projection not in PROJECTIONS:
        raise ValueError("projection must be one of " + ", ".join(PROJECTIONS))
    position = spec.get("position", [0.0, 0.0, 0.0])
    rotation = spec.get("rotation", [0.0, 0.0, 0.0])
    scale = spec.get("scale", [1.0, 1.0, 1.0])
    for arr, label in ((position, "position"), (rotation, "rotation"), (scale, "scale")):
        if not isinstance(arr, list) or len(arr) != 3 or not all(type(x) in (int, float) for x in arr):
            raise ValueError("%s must be a 3-number array" % label)
    if any(x == 0 for x in scale):
        raise ValueError("scale components must be non-zero")
    opacity = c.unit(spec.get("opacity", 1.0), "opacity")
    roughness = c.unit(spec.get("roughness", 0.62), "roughness")
    metalness = c.unit(spec.get("metalness", 0.0), "metalness")
    height = c.as_float(spec.get("height", 0.0), "height", -1.0, 1.0)
    wear = c.unit(spec.get("wear", 0.0), "wear")
    fade = c.unit(spec.get("fade", 0.0), "fade")
    seed = c.seed_int(spec.get("seed", 0))
    region = spec.get("region")
    if isinstance(region, str):
        from . import regions
        if region not in regions._REGIONS:
            raise ValueError("Unknown region: " + region)
    return {"status": "preview", "name": name, "image": str(Path(image).resolve()), "format": ext[1:],
            "projection": projection,
            "coordinate_system": "Painter projection parameters: UV scale/offset are relative UV units; Planar/Triplanar use normalized projection-space transforms; not world-space coordinates",
            "position": [float(x) for x in position], "rotation": [float(x) for x in rotation],
            "scale": [float(x) for x in scale], "opacity": opacity, "roughness": roughness,
            "metalness": metalness, "height": height, "wear": wear, "fade": fade, "seed": seed,
            "region": region, "channels": ["BaseColor", "SpecularRoughness", "BaseMetalness"],
            "requires_live_test": True, "exact_pixel_transfer": False,
            "warnings": (["SVG rasterization depends on available Qt/QGuiApplication; PNG/JPEG/EXR are preferred."] if ext == ".svg" else [])}


def _resolve_group(server, p, name):
    import substance_painter.layerstack as ls
    from . import authoring as a
    from . import effects as fx
    stack = a._stack(p)
    nodes = fx.layers(stack)
    if p.get("parent_uid"):
        parent = a._lookup(nodes, p["parent_uid"])
        if not isinstance(parent, ls.GroupLayerNode):
            raise ValueError("parent_uid must be a group")
        return stack, parent, nodes
    matches = [n for n in nodes if n.get_name() == name and isinstance(n, ls.GroupLayerNode)]
    if len(matches) > 1:
        raise ValueError("Multiple decal groups named " + name)
    if matches:
        return stack, matches[0], nodes
    return stack, None, nodes


def _apply_live(server, p, plan):
    import substance_painter.layerstack as ls
    import substance_painter.resource as res
    from . import authoring as a
    from . import effects as fx
    stack, group, nodes = _resolve_group(server, p, p.get("group_name", "Decals"))
    if any(n.get_name() == plan["name"] for n in group.sub_layers()) if group is not None else any(n.get_name() == plan["name"] for n in nodes):
        raise ValueError("Decal layer already exists: " + plan["name"])
    image = plan["image"]
    selection=None
    if plan.get("region") is not None:
        from . import regions
        spec=regions._region_spec(plan)
        ts=stack.material()
        regions.check_target(spec,ts.name())
        _,_,available=regions._live_available(server,p)
        resolved=regions.resolve(spec,available)
        meshes,udims=resolved["matched_meshes"],resolved["matched_udims"]
        if bool(meshes)==bool(udims):
            raise ValueError("Select exactly one nonempty mesh or tile region")
        selection=ls.GeometryMaskMeshParams(True,meshes) if meshes else ls.GeometryMaskUVTilesParams(True,[tile for tile in ts.all_uv_tiles() if 1001+tile.u+10*tile.v in udims])
    from PySide6 import QtGui
    import tempfile,uuid
    img=QtGui.QImage(image)
    if img.isNull():
        raise ValueError("Cannot decode decal. Supply a raster PNG with alpha.")
    texture=res.import_project_resource if p.get("project_import") is True else res.import_session_resource
    suffix=uuid.uuid4().hex[:10]
    alpha=None
    with tempfile.TemporaryDirectory() as td:
        if img.hasAlphaChannel():
            # Extract alpha separately so roughness and height follow the image silhouette.
            rgba=img.convertToFormat(QtGui.QImage.Format_RGBA8888)
            data=bytes(rgba.constBits())[3::4]
            mask=QtGui.QImage(data,img.width(),img.height(),img.width(),QtGui.QImage.Format_Grayscale8)
            path=str(Path(td)/"coverage.png")
            if not mask.save(path): raise ValueError("Could not save coverage")
            alpha=texture(path,res.Usage.TEXTURE,name="coverage_"+suffix).identifier()
            path=str(Path(td)/"color.png")
            if not img.convertToFormat(QtGui.QImage.Format_RGB888).save(path): raise ValueError("Could not save color")
            image=path
        rid=texture(image,res.Usage.TEXTURE,name="decal_"+suffix).identifier()
    def project(target):
        mode=plan["projection"]
        fields=dict(mode=mode)
        if mode=="UV":
            fields.update(scale=plan["scale"][:2],offset=plan["position"][:2],rotation=plan["rotation"][2])
        else:
            fields.update(scale_3d=plan["scale"],offset_3d=plan["position"],rotation_3d=plan["rotation"])
        if mode!="Triplanar": fields["wrap"]="RepeatNone"
        fx.projection(target,fields,True)
    with ls.ScopedModification("MCP decal: " + plan["name"]):
        if group is None:
            pos = ls.InsertPosition.from_textureset_stack(stack)
            group = ls.insert_group(pos)
            group.set_name(p.get("group_name", "Decals"))
        pos = ls.InsertPosition.inside_node(group, ls.NodeStack.Substack)
        fill = ls.insert_fill(pos)
        fill.set_visible(False)
        fill.set_name(plan["name"])
        if selection is not None: fill.set_geometry_mask(selection)
        channels = {ch.name: ch for ch in stack.all_channels()}
        active = {channels[k] for k in ("BaseColor", "SpecularRoughness", "BaseMetalness") if k in channels}
        if "Height" in channels and plan["height"] != 0:
            active.add(channels["Height"])
        fill.active_channels = active
        if "BaseColor" in channels:
            fill.set_source(channels["BaseColor"], rid)
        if "SpecularRoughness" in channels:
            fill.set_source(channels["SpecularRoughness"], ls.Color(*([plan["roughness"]]*3)))
        if "BaseMetalness" in channels:
            fill.set_source(channels["BaseMetalness"], ls.Color(*([plan["metalness"]]*3)))
        if "Height" in channels and plan["height"] != 0:
            fill.set_source(channels["Height"], ls.Color(*([plan["height"]]*3)))
        for ch in active:
            fill.set_opacity(plan["opacity"]*(1-plan["fade"]),ch)
        project(fill)
        if alpha or plan["wear"]:
            fill.add_mask(ls.MaskBackground.White)
            if alpha:
                coverage=ls.insert_fill(ls.InsertPosition.inside_node(fill,ls.NodeStack.Mask))
                coverage.set_name("MCP decal coverage")
                coverage.set_source(None,alpha)
                project(coverage)
            if plan["wear"]:
                from . import masks
                result=masks.apply_chain_to_node(fill,[dict(id="wear",type="fill",resource="grunge_dirt_scratched/grunge_dirt_scratched",scale=3,seed=plan["seed"],blend="Multiply",opacity=plan["wear"])])
                if result["errors"]: raise ValueError(str(result["errors"]))
        fill.set_visible(True)
    from .materials import material_key
    _DECALS[material_key(stack,fill)] = {"uid": str(fill.uid()), "group_uid": str(group.uid()), "spec": dict(plan)}
    return {"status": "success", "operation_id": None, "uid": str(fill.uid()), "group_uid": str(group.uid()),
            "created": [{"kind": "decal_layer", "uid": str(fill.uid()), "name": plan["name"]}],
            "modified": [], "skipped": [], "warnings": plan["warnings"], "errors": [],
            "checkpoint": None, "rollback_available": False, "restore_errors": [], "elapsed_ms": 0,
            "plan": plan, "resource": {"name": rid.name, "url": rid.url()}}


def handle(action, p, server):
    if action == "create_decal":
        spec = p.get("decal") if isinstance(p.get("decal"), dict) else p
        plan = plan_decal(spec)
        if p.get("execute") is not True:
            return plan
        return _apply_live(server, p, plan)
    if action in ("inspect_decal", "update_decal"):
        from . import authoring as a
        from . import effects as fx
        stack = a._stack(p)
        nodes = fx.layers(stack)
        if p.get("uid"):
            node = a._lookup(nodes, p["uid"])
        elif p.get("name"):
            matches = [n for n in nodes if n.get_name() == p["name"]]
            if len(matches) != 1:
                raise ValueError("Expected one decal by name")
            node = matches[0]
        else:
            raise ValueError("Supply decal uid or name")
        if action == "inspect_decal":
            info = fx.describe(node)
            info.update(active_channels=sorted(ch.name for ch in getattr(node, "active_channels", []) or []),
                        has_mask=node.has_mask(),
                        projection=fx.attempt(lambda: fx.projection(node, {}, False), None),
                        geometry=fx.attempt(lambda: fx.geometry(stack, node, {}, False), None),
                        parameters=fx.attempt(lambda:fx.settings(node,stack,{"channel":"BaseColor"}),{}))
            from .materials import material_key
            reg = _DECALS.get(material_key(stack,node))
            if reg:
                info["registered_spec"] = reg.get("spec")
            return info
        report = {"status": "preview", "uid": str(node.uid()), "created": [], "modified": [], "skipped": [],
                  "warnings": [], "errors": [], "checkpoint": None, "rollback_available": False,
                  "restore_errors": [], "elapsed_ms": 0}
        changes = {k: p[k] for k in ("opacity", "roughness", "metalness", "height", "visible", "name", "projection") if k in p}
        report["planned_changes"] = changes
        if p.get("execute") is not True:
            return report
        import substance_painter.layerstack as ls
        from .materials import material_key
        reg=_DECALS.get(material_key(stack,node))
        if not reg or not isinstance(node,ls.FillLayerNode):
            raise ValueError("Choose a decal created in this session")
        with ls.ScopedModification("MCP decal update"):
            channels = {ch.name: ch for ch in stack.all_channels()}
            if "name" in p:
                if not p["name"].strip() or any(n.get_name() == p["name"] and n.uid() != node.uid() for n in nodes):
                    raise ValueError("Choose a unique decal name")
                node.set_name(p["name"]); report["modified"].append({"uid": str(node.uid()), "field": "name"})
            if "visible" in p:
                if type(p["visible"]) is not bool:
                    raise ValueError("visible must be boolean")
                node.set_visible(p["visible"]); report["modified"].append({"uid": str(node.uid()), "field": "visible"})
            for ch_name, val, label in (("SpecularRoughness", p.get("roughness"), "roughness"),
                                        ("BaseMetalness", p.get("metalness"), "metalness"),
                                        ("Height", p.get("height"), "height")):
                if val is None or ch_name not in channels or channels[ch_name] not in getattr(node, "active_channels", set()):
                    continue
                try:
                    node.set_source(channels[ch_name], ls.Color(float(val), float(val), float(val)))
                    report["modified"].append({"uid": str(node.uid()), "field": label})
                except Exception as exc:
                    report["warnings"].append({label: str(exc)})
            if "opacity" in p:
                op = c.unit(p["opacity"], "opacity")
                for ch in getattr(node, "active_channels", []) or []:
                    node.set_opacity(op, ch)
                report["modified"].append({"uid": str(node.uid()), "field": "opacity"})
            if "projection" in p:
                if p["projection"] not in PROJECTIONS:
                    raise ValueError("Unsupported projection")
                try:
                    targets=[node]+([it for it in node.mask_effects() if it.get_name()=="MCP decal coverage"] if node.has_mask() else [])
                    for target in targets:
                        fx.projection(target,dict(mode=p["projection"]),True)
                        if p["projection"]!="Triplanar": fx.projection(target,dict(wrap="RepeatNone"),True)
                    report["modified"].append({"uid": str(node.uid()), "field": "projection"})
                except Exception as exc:
                    report["warnings"].append({"projection": str(exc)})
        if not report["warnings"]: reg["spec"].update(changes)
        report["status"] = "partial" if report["errors"] or report["warnings"] else "success"
        return report
    raise ValueError("Unknown decal action: " + action)
