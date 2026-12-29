"""Painter 12 authoring helpers. All Painter imports are deferred."""
import dataclasses
import math
import tempfile
import uuid
from pathlib import Path
from . import authoring as a


def attempt(f, default=None):
    try:
        return f()
    except Exception:
        return default


def props(x):
    if dataclasses.is_dataclass(x):
        return {f.name: props(getattr(x, f.name)) for f in dataclasses.fields(x)}
    if isinstance(x, (tuple, list)):
        return [props(i) for i in x]
    if isinstance(x, dict):
        return {str(k): props(v) for k, v in x.items()}
    if hasattr(x, "name"):
        return x.name
    if isinstance(x, (bool, float, int, str)) or x is None:
        return x
    return str(x)[:150]


def walk(nodes):
    import substance_painter.layerstack as l
    for n in nodes:
        yield n
        if isinstance(n, l.GroupLayerNode):
            yield from walk(n.sub_layers())


def layers(stack):
    import substance_painter.layerstack as l
    return list(walk(l.get_root_layer_nodes(stack)))


def effects(n):
    return list(n.content_effects()) + (list(n.mask_effects()) if n.has_mask() else [])


def find(stack, p):
    node = a._lookup(layers(stack), p["uid"])
    if "effect_uid" in p:
        return a._lookup(effects(node), p["effect_uid"])
    return node


def resource(p, kind=None):
    import substance_painter.resource as r
    shelf = p.get("shelf", "starter_assets")
    if shelf in ("project", "session"):
        method = r.ResourceID.from_project if shelf == "project" else r.ResourceID.from_session
        rid = method(p["resource"])
        items = r.Resource.retrieve(rid)
    else:
        items = [i for h in r.Shelves.all() if h.name() == shelf for i in h.resources("")
                 if i.identifier().name == p["resource"]]
    if kind:
        items = [i for i in items if i.type().name == kind]
    if len(items) != 1:
        raise ValueError("Check shelf, resource type and exact resource ID: " + p["resource"])
    return items[0].identifier()


def channel(stack, n, p):
    if n.is_in_mask_stack():
        if "channel" in p:
            raise ValueError("Mask has no channel argument")
        return None
    channels = {c.name: c for c in stack.all_channels()}
    key = p.get("channel")
    if key not in channels:
        raise ValueError("Select an available channel: " + ", ".join(channels))
    return channels[key]


def vector(v, length):
    if not isinstance(v, list) or len(v) != length or not all(type(x) in (float, int) and math.isfinite(x) for x in v):
        raise ValueError("Expected %d finite numbers" % length)
    return list(map(float, v))


def patch_settings(obj, values):
    known = {f.name for f in dataclasses.fields(obj)}
    if not values or set(values) - known:
        raise ValueError("Allowed fields: " + ", ".join(sorted(known)))
    changes = {}
    for key, value in values.items():
        prev = getattr(obj, key)
        if isinstance(prev, tuple):
            value = tuple(vector(value, len(prev)))
        elif hasattr(type(prev), "__members__"):
            value = type(prev).__members__[value]
        elif type(prev) is float:
            value = vector([value], 1)[0]
        elif type(value) != type(prev):
            raise ValueError("Invalid value for " + key)
        changes[key] = value
    return dataclasses.replace(obj, **changes)


def projection(n, p, update):
    import substance_painter.layerstack as l
    if not isinstance(n, (l.FillLayerNode, l.FillEffectNode)):
        raise ValueError("Choose a fill")
    if update:
        if p.get("mode") not in (None, "UV","Triplanar","Planar","Spherical","Cylindrical"):
            raise ValueError("Unsupported projection")
        mode = l.ProjectionMode.__members__[p["mode"]] if "mode" in p else n.get_projection_mode()
        if mode.name in ("UV", "Fill") and any(k.endswith("_3d") for k in p):
            raise ValueError("3D transform needs a 3D projection")
        fields = {}
        for k in ("scale", "offset", "rotation", "scale_3d", "offset_3d", "rotation_3d"):
            if k in p:
                val = vector([p[k]], 1)[0] if k == "rotation" else vector(p[k], 3 if k.endswith("_3d") else 2)
                if k.startswith("scale") and 0 in val:
                    raise ValueError("Scale must be non-zero")
                fields[k] = val
        wrap = l.UVWrapMode.__members__[p["wrap"]] if "wrap" in p else None
        if wrap is not None and mode.name == "Triplanar":
            raise ValueError("Triplanar has no wrap")
        if "mode" in p and n.get_projection_mode() != mode:
            n.set_projection_mode(mode)
        params = n.get_projection_parameters()
        if not params:
            raise ValueError("Choose a projection first")
        for key, val in fields.items():
            dest = params.projection_3d if key.endswith("_3d") else params.uv_transformation
            setattr(dest, key.replace("_3d",""), val)
        if wrap is not None:
            params.uv_wrapping_mode = wrap
        if fields or wrap is not None:
            n.set_projection_parameters(params)
    return dict(mode=n.get_projection_mode().name, settings=props(n.get_projection_parameters()))


def geometry(stack, n, p, update):
    import substance_painter.layerstack as l
    ts = stack.material()
    names = ts.all_mesh_names()
    tiles = {1001 + item.u + 10*item.v: item for item in ts.all_uv_tiles()}
    if update:
        if ("tiles" in p) == ("meshes" in p):
            raise ValueError("Supply either tiles or meshes")
        if "tiles" in p:
            if not p["tiles"] or set(p["tiles"]) - tiles.keys():
                raise ValueError("Unknown or empty UDIM selection")
            n.set_geometry_mask(l.GeometryMaskUVTilesParams(True, [tiles[k] for k in p["tiles"]]))
        else:
            if not p["meshes"] or set(p["meshes"]) - set(names):
                raise ValueError("Unknown or empty mesh selection")
            n.set_geometry_mask(l.GeometryMaskMeshParams(True, p["meshes"]))
    mode = n.get_geometry_mask_type().name
    return dict(mode=mode, meshes=names, tiles=list(tiles),
                enabled=n.get_geometry_mask_enabled_meshes() if mode=="Mesh" else
                [1001 + i.u + 10*i.v for i in n.get_geometry_mask_enabled_uv_tiles()])


def describe(n):
    return dict(uid=str(n.uid()), name=n.get_name(), type=n.get_type().name, visible=n.is_visible())


def source(n, stack, p):
    if p.get("material"):
        return n.get_material_source()
    if hasattr(n, "get_projection_mode"):
        return n.get_source(channel(stack, n, p))
    return n.get_source()


def settings(n, stack, p):
    if hasattr(n,"get_parameters"):
        return props(n.get_parameters())
    if not hasattr(n, "get_source"):
        return {}
    src = source(n,stack,p)
    if hasattr(src, "get_parameters"):
        return props(src.get_parameters())
    if hasattr(src,"get_color"):
        return {"color": list(src.get_color().value)}
    return {}


def set_settings(n, stack, p):
    fields = p["parameters"]
    if hasattr(n, "get_parameters"):
        n.set_parameters(patch_settings(n.get_parameters(), fields))
    else:
        a._parameters(source(n,stack,p), fields)
    actual = settings(n,stack,p)
    return {k: actual.get(k) for k in fields}


def assign(n,stack,p):
    import substance_painter.layerstack as l
    if "value" in p and "resource" in p:
        raise ValueError("Use one source")
    if "resource" in p or "value" in p:
        if "resource" in p:
            value = resource(p)
        else:
            rgb = p["value"]
            rgb = rgb if isinstance(rgb,list) else [rgb]*3
            value = l.Color(*[a._number(x) for x in vector(rgb,3)])
        if p.get("material"):
            n.set_material_source(value)
        else:
            n.set_source(channel(stack,n,p), value)
    if "parameters" in p:
        return set_settings(n,stack,p)
    return dict(source=type(source(n,stack,p)).__name__)


def add_effect(node,stack,p):
    import substance_painter.layerstack as l
    mask = p.get("context","mask") == "mask"
    if p.get("context","mask") not in ("mask","content") or mask and not node.has_mask():
        raise ValueError("Supply a valid context and create the mask first")
    pos = l.InsertPosition.inside_node(node,l.NodeStack.Mask if mask else l.NodeStack.Content)
    kind = p["kind"]
    if kind == "smart_mask":
        if not mask:
            raise ValueError("Use mask context")
        return [describe(x) for x in l.insert_smart_mask(pos,resource(p,"SMART_MASK"))]
    insert = {"levels":l.insert_levels_effect,"paint":l.insert_paint,
              "fill":l.insert_fill,"compare":l.insert_compare_mask_effect}
    if kind not in insert or (kind=="compare" and not mask):
        raise ValueError("Invalid effect/context")
    if kind == "fill" and "resource" in p:
        resource(p)
    if not mask and kind in ("fill","levels"):
        ch = channel(stack,node,p)
    n = insert[kind](pos)
    try:
        if kind == "fill":
            if not mask:
                n.active_channels={ch}
            assign(n,stack,p)
        else:
            if kind=="levels" and not mask:
                n.affected_channel=ch
            if "parameters" in p:
                set_settings(n,stack,p)
    except Exception as exc:
        raise ValueError("Inserted effect %s. Setup failed, use Undo: %s" % (n.uid(),exc)) from exc
    return describe(n)


def mask(node,stack,action):
    import substance_painter.layerstack as l
    if action in ("black","white"):
        if node.has_mask():
            raise ValueError("Mask already exists")
        node.add_mask(l.MaskBackground.Black if action=="black" else l.MaskBackground.White)
    elif not node.has_mask():
        raise ValueError("Mask required")
    elif action in ("enable","disable"):
        node.enable_mask(action=="enable")
    elif action=="invert":
        return add_effect(node,stack,dict(kind="levels",parameters=dict(output_min=1.,output_max=0.)))
    else:
        raise ValueError("Unknown mask action")
    return dict(uid=str(node.uid()),enabled=node.is_mask_enabled(),background=node.get_mask_background().name)


def reorder(n,stack,p):
    import substance_painter.layerstack as l
    import substance_painter.textureset as ts
    if ts.get_active_stack()!=stack:
        raise ValueError("Select the target stack")
    parent=find(stack,{"uid":p["uid"]})
    read=parent.mask_effects if n.is_in_mask_stack() else parent.content_effects
    old=a._ids(read())
    index=old.index(p["effect_uid"])
    title,where={"up":("up",index-1),"down":("down",index+1),
                 "top":("to top",0),"bottom":("to bottom",len(old)-1)}[p["direction"]]
    where=max(0,min(where,len(old)-1))
    if where!=index:
        panel=a._panel()
        l.set_selected_nodes([n])
        actions=[x for x in panel.actions() if x.text()=="Move effect(s) "+title and x.isEnabled()]
        if len(actions)!=1 or a._ids(l.get_selected_nodes(stack))!=[p["effect_uid"]]:
            raise RuntimeError("English Layers move action unavailable for this selection")
        actions[0].trigger()
        expected=old[:]
        expected.insert(where,expected.pop(index))
        if a._ids(read())!=expected:
            raise RuntimeError("Order differs, inspect before retrying")
    return dict(uid=p["effect_uid"],index=where)


def link(n,stack,p):
    import substance_painter.layerstack as l
    anchors=[x for row in layers(stack) for x in effects(row) if isinstance(x,l.AnchorPointEffectNode)]
    anchor=a._lookup(anchors,p["anchor_uid"])
    if "input" in p:
        src=source(n,stack,p)
        if p["input"] not in src.image_inputs:
            raise ValueError("Unknown image input")
        src.set_source(p["input"],anchor)
    else:
        n.set_source(channel(stack,n,p),anchor)
    return dict(uid=str(n.uid()),anchor_uid=str(anchor.uid()))


def handle(action,p):
    import substance_painter.layerstack as l
    stack=a._stack(p)
    n=find(stack,p)
    if action=="inspect_effect":
        out=describe(n)
        values=settings(n,stack,p)
        out["parameters"]={k:v for k,v in values.items() if not p.get("keys") or k in p["keys"]}
        return out
    if action=="get_geometry":
        return geometry(stack,n,p,False)
    if action=="inspect_projection":
        return projection(n,p,False)
    if action=="move_effect":
        return reorder(n,stack,p)
    with l.ScopedModification("MCP Socket: "+action):
        if action=="edit_mask":
            return mask(n,stack,p["action"])
        if action=="add_effect":
            return add_effect(n,stack,p)
        if action=="set_geometry_mask":
            return geometry(stack,n,p,True)
        if action=="set_projection":
            return projection(n,p,True)
        if action=="set_channel_source":
            return assign(n,stack,p)
        if action=="link_anchor_point":
            return link(n,stack,p)
        if action=="edit_effect":
            values=set_settings(n,stack,p) if "parameters" in p else {}
            if "visible" in p:
                n.set_visible(p["visible"])
            if "name" in p:
                n.set_name(p["name"])
            return dict(describe(n),parameters=values)
    raise ValueError("Unknown command")



def color_label(n, stack, value):
    """Select an exact visible layer and use Painter's native palette action."""
    import substance_painter.layerstack as l
    import substance_painter.textureset as ts
    from PySide6 import QtWidgets as w, QtGui, QtCore
    if ts.get_active_stack()!=stack or w.QApplication.activePopupWidget() is not None:
        raise RuntimeError("Show active stack and close popups")
    names=["none","red","orange","yellow","green","teal","blue","purple"]
    index=names.index(value)
    panel=a._panel()
    if sum(x.get_name()==n.get_name() for x in layers(stack))!=1:
        raise ValueError("Color labels require unique layer names")
    matches=[y for y in panel.findChildren(w.QWidget) if y.isVisible()
             and y.metaObject().className()=="Alg::LayerView"
             and any(x.text()==n.get_name() for x in y.findChildren(w.QLabel))]
    if len(matches)!=1:
        raise ValueError("Expose one expanded target row")
    row=matches[0]
    l.set_selected_nodes([n])
    pt=row.rect().center()
    if not row.visibleRegion().contains(pt):
        raise ValueError("Scroll the target into view")
    ok=[]
    def select():
        menu=w.QApplication.activePopupWidget()
        if not isinstance(menu,w.QMenu):
            return
        try:
            buttons=[x for x in menu.findChildren(w.QAbstractButton)
                     if x.metaObject().className()=="Alg::ColorPaletteButton"]
            if (len(buttons)==8 and a._ids(l.get_selected_nodes(stack))==[str(n.uid())]):
                choices=[x for x in buttons if x.property("color")==index and x.isEnabled()]
                if len(choices)==1:
                    choices[0].click()
                    ok.append(value)
        finally:
            menu.close()
    timer=QtCore.QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(select)
    timer.start(100)
    try:
        w.QApplication.sendEvent(row,QtGui.QContextMenuEvent(
            QtGui.QContextMenuEvent.Mouse,pt,row.mapToGlobal(pt)))
        if not ok:
            select()
    finally:
        timer.stop()
    if not ok:
        raise RuntimeError("Color palette not available on this Painter build")
    return dict(uid=str(n.uid()),label=value)
