"""v0.6 operations. No imports of Painter or Qt at module load."""
import json
import re
import random
import tempfile
from pathlib import Path
from . import effects as fx, inspection as audit, viewport as view, authoring as a
from . import advanced, capabilities as caps, transactions as tx
from .commands import EXTENDED, SAFE, TOOLS

BATCH = ("set_layer_parameters","set_blending_mode","set_channel_opacity","set_active_channels",
         "edit_mask","edit_effect","set_projection","set_geometry_mask","add_effect",
         "add_filter","add_generator","add_anchor_point","set_channel_source","link_anchor_point",
         "build_procedural_mask","build_effect_chain","switch_material_variant")
_busy=False


def capabilities(server):
    l = server._sp().layerstack
    base = dict(version=server.VERSION, painter=server._app_version(),
                tools=sorted(server.COMMANDS),readonly=server._readonly(),
                safe_extended=sorted(SAFE),batch_tools=BATCH,
                actions={k:spec[1]["action"]["enum"] for k,spec in EXTENDED.items() if "action" in spec[1]},
                projection_modes=list(l.ProjectionMode.__members__) if l is not None and hasattr(l, "ProjectionMode") else [],
                wrapping=list(l.UVWrapMode.__members__) if l is not None and hasattr(l, "UVWrapMode") else [],
                viewport=view.state() if server._project_is_open() else None,
                limits=["English Painter UI for display and effect order",
                        "Checkpoints restore matching settings only, no pixel or structure rollback",
                        "Previews use the Assets list. Labels require native palette and a visible row."])
    return caps.build(server, base)


def library(p):
    data=json.loads(Path(__file__).with_name("recipes.json").read_text(encoding="utf-8-sig"))
    if not isinstance(data,dict):
        raise ValueError("Invalid recipe collection")
    collection=data.get("recipes") if isinstance(data.get("recipes"),dict) else data
    if "recipe" in p:
        if p["recipe"] in collection:
            return collection[p["recipe"]]
        return data[p["recipe"]]
    return {"recipes":sorted(collection)}


def recipe(stack,p):
    import substance_painter.layerstack as l
    config=library(p)
    mask=fx.resource(dict(resource=config["mask"]),"SMART_MASK")
    grunge=fx.resource(dict(resource=config["grunge"]),"SUBSTANCE")
    name=p.get("name",p["recipe"])
    scale=p.get("scale",config["scale"])
    seed=p.get("seed",0)
    if not 0.01<=scale<=1000 or type(seed)!=int or not 0<=seed<=2147483647:
        raise ValueError("Invalid scale or random seed")
    opacity=a._number(p.get("intensity",config["intensity"]))
    channels={c.name:c for c in stack.all_channels()}
    base=channels["BaseColor"]
    mode=l.BlendingMode.__members__[config["blend"]]
    values={"BaseColor":p.get("color",config["color"])}
    for k,key in (("SpecularRoughness","roughness"),("BaseMetalness","metalness")):
        if k in channels:
            values[k]=config[key]
    colors=a._values(stack,values)
    nodes=fx.layers(stack)
    if "parent_uid" in p:
        parent=a._lookup(nodes,p["parent_uid"])
        if not isinstance(parent,l.GroupLayerNode):
            raise ValueError("Expected group parent")
        pos=l.InsertPosition.inside_node(parent,l.NodeStack.Substack)
    else:
        pos=l.InsertPosition.from_textureset_stack(stack)
    extras=dict(generators=[],filters=[],warnings=[])
    plan=dict(name=name,channels=values,mask=config["mask"],grunge=config["grunge"],
              intensity=opacity,scale=scale,seed=seed,mode=mode.name,
              generators=list(config.get("generators") or []),
              filters=list(config.get("filters") or []),secondary=config.get("secondary"))
    if p.get("execute") is not True:
        return dict(plan,status="preview")
    if any(n.get_name()==name for n in nodes):
        raise ValueError("Choose a unique group name")
    with l.ScopedModification("MCP recipe: "+name):
        group=l.insert_group(pos)
        group.set_name(name)
        group.set_visible(False)
        try:
            group.set_blending_mode(l.BlendingMode.Passthrough,base)
            secondary=config.get("secondary")
            if isinstance(secondary,dict):
                try:
                    under=l.insert_fill(l.InsertPosition.inside_node(group,l.NodeStack.Substack))
                    under.set_name(str(secondary.get("name") or "Undercoat"))
                    under_ch={"BaseColor":secondary.get("color",[0.5,0.5,0.5]),
                              "SpecularRoughness":secondary.get("roughness",0.6),
                              "BaseMetalness":secondary.get("metalness",0.0)}
                    sec_colors=a._values(stack,{k:v for k,v in under_ch.items() if k in channels})
                    under.active_channels=set(sec_colors)
                    for ch,color in sec_colors.items():
                        under.set_source(ch,color)
                    extras["secondary_uid"]=str(under.uid())
                except Exception as exc:
                    extras["warnings"].append({"secondary":str(exc)})
            fill=l.insert_fill(l.InsertPosition.inside_node(group,l.NodeStack.Substack))
            fill.set_name(name+" finish")
            fill.active_channels=set(colors)
            for ch,color in colors.items():
                fill.set_source(ch,color)
                fill.set_opacity(opacity,ch)
            fill.set_blending_mode(mode,base)
            fill.add_mask(l.MaskBackground.Black)
            def slot():
                return l.InsertPosition.inside_node(fill,l.NodeStack.Mask)
            l.insert_smart_mask(slot(),mask)
            for gen_res in (config.get("generators") or []):
                try:
                    gen=l.insert_generator_effect(slot(),fx.resource({"resource":gen_res},"SUBSTANCE"))
                    extras["generators"].append({"resource":gen_res,"uid":str(gen.uid())})
                except Exception as exc:
                    extras["warnings"].append({"generator":gen_res,"reason":str(exc)})
            for filt in (config.get("filters") or []):
                try:
                    res_name=filt.get("resource") if isinstance(filt,dict) else str(filt)
                    eff=l.insert_filter_effect(slot(),fx.resource({"resource":res_name},"SUBSTANCE"))
                    wanted=(filt.get("parameters") or {}) if isinstance(filt,dict) else {}
                    if wanted:
                        src=eff.get_source()
                        current=src.get_parameters() if hasattr(src,"get_parameters") else {}
                        allowed={k:v for k,v in wanted.items() if k in current}
                        if allowed:
                            src.set_parameters(allowed)
                    extras["filters"].append({"resource":res_name,"uid":str(eff.uid())})
                except Exception as exc:
                    extras["warnings"].append({"filter":filt,"reason":str(exc)})
            detail=l.insert_fill(slot())
            detail.set_name("Surface variation")
            src=detail.set_source(None,grunge)
            offset=[0.,0.]
            method="randomseed"
            if "$randomseed" in src.get_parameters():
                src.set_parameters({"$randomseed":seed})
            else:
                method="uv_offset"
                rng=random.Random(seed)
                if seed:
                    offset=[rng.random(),rng.random()]
            fx.projection(detail,dict(mode="UV",scale=[scale,scale],offset=offset),True)
            detail.set_blending_mode(l.BlendingMode.Multiply,None)
            detail.set_opacity(.55,None)
            group.set_visible(p.get("visible",True))
        except Exception as exc:
            raise RuntimeError("Recipe incomplete in group %s. Inspect or Undo: %s" % (group.uid(),exc)) from exc
    return dict(plan,status="created",uid=str(group.uid()),layer_uid=str(fill.uid()),
                detail_uid=str(detail.uid()),seed_method=method,visible=group.is_visible(),**extras)


def resource_io(p):
    import substance_painter.resource as r
    import substance_painter.layerstack as l
    path=Path(p["path"])
    if not path.is_absolute():
        raise ValueError("Absolute path required")
    op=p["action"]
    if op in ("import_session","import_project"):
        if not path.is_file() or path.suffix.lower() not in (".sbsar",".spsm",".spmsk",".png",".jpg",".jpeg",".tif",".tiff",".tga",".exr",".hdr",".bmp",".psd"):
            raise ValueError("Choose a supported local resource file")
        usage=r.Usage.__members__[p["usage"]]
        if p.get("execute") is not True:
            return dict(status="preview",path=str(path),usage=usage.name)
        method=r.import_session_resource if op=="import_session" else r.import_project_resource
        item=method(str(path),usage,name=p.get("name"))
        return dict(name=item.identifier().name,url=item.identifier().url(),type=item.type().name)
    if op not in ("export_material","export_mask"):
        raise ValueError("Unknown resource operation")
    node=fx.find(a._stack(p),p)
    name=p.get("name",node.get_name())
    if not re.fullmatch(r"[\w -]{1,100}",name) or path.exists():
        raise ValueError("Use a new folder and a plain file name")
    material=op=="export_material"
    if (material and not isinstance(node,l.GroupLayerNode)) or (not material and not node.has_mask()):
        raise ValueError("Export requires a group for material or a layer with mask")
    if p.get("execute") is not True:
        return dict(status="preview",path=str(path),name=name)
    path.mkdir(parents=True,exist_ok=False)
    method=l.export_as_smart_material if material else l.export_as_smart_mask
    method(node,name,str(path))
    return dict(files=[str(f) for f in path.iterdir()])


def transfer(p):
    import substance_painter.resource as r
    import substance_painter.layerstack as l
    src=a._stack(p)
    node=fx.find(src,p)
    target=dict(texture_set=p["destination"])
    if "destination_stack" in p:
        target["stack"]=p["destination_stack"]
    dst=a._stack(target)
    if dst==src:
        raise ValueError("Choose a different destination stack")
    if p["action"] not in ("instance","copy_group"):
        raise ValueError("Unknown transfer mode")
    if p["action"]=="copy_group" and not isinstance(node,l.GroupLayerNode):
        raise ValueError("Only groups can be copied independently")
    if p.get("execute") is not True:
        return dict(status="preview",source=node.get_name(),destination=target)
    pos=l.InsertPosition.from_textureset_stack(dst)
    if p["action"]=="instance":
        with l.ScopedModification("MCP: Instance"):
            return fx.describe(l.instantiate(pos,node))
    with tempfile.TemporaryDirectory() as td:
        l.export_as_smart_material(node,"Transfer",td)
        file=next(Path(td).glob("*.spsm"))
        item=r.import_session_resource(str(file),r.Usage.SMART_MATERIAL)
        with l.ScopedModification("MCP: Transfer"):
            copy=l.insert_smart_material(pos,item.identifier())
            copy.set_name(node.get_name())
            return fx.describe(copy)


def plan_batch(p):
    steps=[]
    if not p["steps"] or not p.get("uids",[None]) or len(p["steps"])*len(p.get("uids",[None]))>50:
        raise ValueError("Provide 1 to 50 operations")
    for idx,uid in enumerate(p.get("uids",[None]),1):
        for row in p["steps"]:
            tool=row["tool"]
            if tool not in BATCH:
                raise ValueError("Tool not allowed in batch: "+tool)
            args={k:p[k] for k in ("texture_set","stack") if k in p}
            args.update(row.get("arguments",{}))
            if uid is not None:
                args["uid"]=uid
                if "name" in args:
                    args["name"]=args["name"].replace("{index}",str(idx)).replace("{uid}",str(uid))
            _,fields,required=TOOLS[tool]
            if set(args)-fields.keys() or not set(required).issubset(args):
                raise ValueError("Invalid fields for "+tool)
            steps.append({"tool":tool,"arguments":args})
    return steps


def batch(p,server):
    return tx.run_batch(p, server, server._author)


def dispatch(action,p,server):
    global _busy
    if action=="bridge_capabilities":
        return capabilities(server)
    if action in advanced.NEW_ACTIONS:
        _busy=True
        try:
            return advanced.dispatch(action, p, server)
        finally:
            _busy=False
    if action=="list_recipes":
        return library(p)
    if action=="get_view_state":
        return view.state()
    if action=="preview_resources":
        return view.previews(p)
    if action=="set_camera":
        return view.camera(p)
    if action=="set_lighting":
        return view.lighting(p)
    if action=="set_view_mode":
        return view.display(p)
    if action in ("capture_views","compare_variants"):
        _busy=True
        try:
            return view.capture(action,p,server)
        finally:
            _busy=False
    if action=="resource_io":
        return resource_io(p)
    if action=="transfer_layer":
        return transfer(p)
    if action=="batch_edit":
        return batch(p,server)
    if action=="audit_project":
        return audit.audit(p,server)
    stack=a._stack(p)
    if action=="apply_recipe":
        return recipe(stack,p)
    if action=="query_layers":
        return audit.query(stack,p)
    if action=="anchor_dependencies":
        refs,_=audit.references(stack)
        return {k:v[:audit.limit(p)] for k,v in refs.items()}
    if action in ("checkpoint","diff_checkpoint"):
        return audit.checkpoint(stack,p,action=="diff_checkpoint")
    if action=="edit_session":
        return audit.session(stack,p)
    return fx.handle(action,p)
