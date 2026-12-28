"""Bounded project inspection and same-session checkpoints."""
import json
import uuid
import tempfile
from pathlib import Path
from collections import defaultdict
from . import effects as fx
from . import authoring as a

_saved={}
_sessions={}


def identity(stack):
    import substance_painter.project as project
    return (str(project.get_uuid()),str(project.file_path()),stack.material().name(),stack.name())


def limit(p):
    return min(200,max(1,int(p.get("limit",40))))


def attempt(f,default=None):
    try:
        return f()
    except Exception:
        return default


def query(stack,p):
    rows=[]
    for n in fx.layers(stack):
        row=fx.describe(n)
        row["masked"]=n.has_mask()
        if p.get("query","").casefold() not in row["name"].casefold():
            continue
        if any(k in p and row[f]!=p[k] for k,f in (("visible","visible"),("node_type","type"),("masked","masked"))):
            continue
        par=n.get_parent()
        row["parent_uid"]=str(par.uid()) if par else None
        row["effect_count"]=len(fx.effects(n))
        rows.append({k:v for k,v in row.items() if not p.get("fields") or k in p["fields"]})
    start=max(0,p.get("offset",0))
    return dict(total=len(rows),items=rows[start:start+limit(p)])


def controls(n,stack):
    out={}
    if n.has_blending():
        for ch in ([None] if n.is_in_mask_stack() else stack.all_channels()):
            mode=attempt(lambda:n.get_blending_mode(ch).name)
            opacity=attempt(lambda:n.get_opacity(ch))
            if mode and opacity is not None:
                out[ch.name if ch is not None else "mask"]=[mode,opacity]
    return out


def sources(n,stack):
    if not hasattr(n,"get_source"):
        return
    if hasattr(n,"get_projection_mode") and not n.is_in_mask_stack():
        for ch in getattr(n,"active_channels",[]):
            yield ch.name,attempt(lambda:n.get_source(ch))
        main=attempt(n.get_material_source)
        if main is not None:
            yield "material",main
    else:
        yield "source",attempt(n.get_source)


def references(stack):
    import substance_painter.layerstack as l
    anchors=[]
    links=[]
    missing=[]
    resources={}
    for node in fx.layers(stack):
        for n in [node]+fx.effects(node):
            uid=str(n.uid())
            if isinstance(n,l.AnchorPointEffectNode):
                anchors.append(fx.describe(n))
            for key,src in sources(n,stack):
                entries=[(key,src)]
                if hasattr(src,"image_inputs"):
                    entries.extend((key+"."+k,attempt(lambda:src.get_source(k))) for k in src.image_inputs)
                for slot,val in entries:
                    if val is None:
                        continue
                    if type(val).__name__=="SourceReference":
                        target=attempt(lambda:str(val.anchor.uid()))
                        links.append(dict(uid=uid,slot=slot,anchor_uid=target))
                        if not target:
                            missing.append(uid)
                    if hasattr(type(val),"resource_id"):
                        rid=attempt(lambda:val.resource_id)
                        if rid:
                            resources.setdefault(rid.url(),[]).append(uid)
                        else:
                            missing.append(uid)
    return dict(anchors=anchors,links=links,unresolved=missing),resources


def audit(p,server):
    import substance_painter.resource as r
    import substance_painter.layerstack as l
    reports=[]
    threshold=max(1,p.get("threshold",6))
    for ts in server._sets(p):
        for stack in ts.all_stacks():
            nodes=fx.layers(stack)
            refs,resources=references(stack)
            issues=defaultdict(list)
            active=set()
            repeats=defaultdict(list)
            for n in nodes:
                uid=str(n.uid())
                if isinstance(n,l.GroupLayerNode) and not n.sub_layers():
                    issues["empty_group"].append(uid)
                if isinstance(n,l.FillLayerNode):
                    if not n.active_channels:
                        issues["no_active_channels"].append(uid)
                    active.update(c.name for c in n.active_channels)
                    signature=sorted((k,attempt(lambda:v.resource_id.url()) or str(attempt(lambda:list(v.get_color().value))))
                                     for k,v in sources(n,stack) if v is not None)
                    if signature:
                        repeats[str(signature)].append(uid)
                for ch,values in controls(n,stack).items():
                    if values[1]==0:
                        issues["zero_opacity"].append([uid,ch])
                effects=fx.effects(n)
                if len(effects)>=threshold:
                    issues["many_effects"].append([uid,len(effects)])
            for url in resources:
                if not attempt(lambda:r.Resource.retrieve(r.ResourceID.from_url(url))):
                    issues["unverified_shelf_version"].append(url)
            for ids in repeats.values():
                if len(ids)>1:
                    issues["matching_fill_sources"].append(ids)
            issues["unresolved_anchor"]=refs["unresolved"]
            issues["no_active_fill"]=[c.name for c in stack.all_channels() if c.name not in active]
            issues["unassigned_maps"]=[k for k,v in server._maps({"texture_set":ts.name()})[ts.name()].items() if v is None]
            res=ts.get_resolution()
            reports.append(dict(texture_set=ts.name(),stack=stack.name(),layers=len(nodes),
                                resolution=[res.width,res.height],tiles=len(ts.all_uv_tiles()),
                                issues={k:dict(count=len(v),items=v[:limit(p)]) for k,v in issues.items() if v}))
    return dict(stacks=reports,heuristic=True)


def snapshot(stack,uids=None):
    data={}
    for n in fx.layers(stack):
        if uids and str(n.uid()) not in uids:
            continue
        for item in [n]+fx.effects(n):
            info=fx.describe(item)
            info["controls"]=controls(item,stack)
            info["parent"]=str(n.uid()) if item!=n else None
            if item==n and n.has_mask():
                info["mask_enabled"]=n.is_mask_enabled()
            if not item.is_in_mask_stack() and hasattr(type(item),"active_channels"):
                info["active"]=sorted(c.name for c in item.active_channels)
            for key,src in sources(item,stack):
                if hasattr(src,"get_color"):
                    info.setdefault("colors",{})[key]=list(src.get_color().value)
                if hasattr(src,"get_parameters"):
                    info.setdefault("procedural",{})[key]=dict(resource=src.resource_id.url(),
                        values={k:v for k,v in src.get_parameters().items() if type(v) in (str,int,float,bool)})
            if hasattr(item,"get_parameters"):
                info["parameters"]=fx.props(item.get_parameters())
            info["container"]=str(item.get_parent().uid()) if item.get_parent() else None
            data[info["uid"]]=info
    if uids and not set(uids).issubset(data):
        raise ValueError("Check layer uids before saving")
    return data


def differences(old,new):
    return {k:[key for key in sorted(row.keys() | new[k].keys()) if row.get(key)!=new[k].get(key)] for k,row in old.items()
            if k in new and row!=new[k]}


def restore_one(n,stack,old,now):
    import substance_painter.layerstack as l
    if old["type"]!=now["type"] or old["container"]!=now["container"]:
        raise ValueError("Node identity changed")
    if old["name"]!=now["name"]:
        n.set_name(old["name"])
    if old["visible"]!=now["visible"]:
        n.set_visible(old["visible"])
    if "mask_enabled" in old and old["mask_enabled"]!=now.get("mask_enabled") and n.has_mask():
        n.enable_mask(old["mask_enabled"])
    channels={c.name:c for c in stack.all_channels()}
    for key,(mode,opacity) in old["controls"].items():
        if now["controls"].get(key)==[mode,opacity]:
            continue
        ch=None if key=="mask" else channels[key]
        n.set_blending_mode(l.BlendingMode.__members__[mode],ch)
        n.set_opacity(opacity,ch)
    for k,color in old.get("colors",{}).items():
        if k in now.get("colors",{}) and color!=now["colors"][k]:
            n.set_source(None if k=="source" else channels[k],l.Color(*color))
    if "parameters" in old and old["parameters"]!=now.get("parameters"):
        n.set_parameters(fx.patch_settings(n.get_parameters(),old["parameters"]))
    for key,src in sources(n,stack):
        rec=old.get("procedural",{}).get(key)
        if rec and hasattr(src,"get_parameters") and rec["resource"]==src.resource_id.url():
            values=src.get_parameters()
            delta={k:v for k,v in rec["values"].items() if k in values and v!=values[k]}
            if delta:
                src.set_parameters(delta)


def checkpoint(stack,p,diff=False):
    import substance_painter.layerstack as l
    key=identity(stack)
    op="diff" if diff else p["action"]
    if op=="list":
        return dict(names=[name for project,name in _saved if project==key])
    name=p["name"]
    token=(key,name)
    if op=="create":
        if token in _saved or len(_saved)>=64:
            raise ValueError("Choose a new checkpoint name. Maximum 64 per Painter process")
        data=snapshot(stack,p.get("uids"))
        _saved[token]=(data,p.get("uids"))
        return dict(name=name,nodes=len(data))
    old,uids=_saved[token]
    if op=="export":
        path=Path(tempfile.gettempdir())/("checkpoint_"+uuid.uuid4().hex+".json")
        path.write_text(json.dumps(dict(name=name,stack=key,nodes=old),ensure_ascii=False,indent=2),encoding="utf8")
        return {"filepath":str(path)}
    current=snapshot(stack)
    changed=differences(old,current)
    result=dict(changed=dict(list(changed.items())[:limit(p)]),count=len(changed),
                missing=sorted(old.keys()-current.keys())[:limit(p)],
                added=[] if uids else sorted(current.keys()-old.keys())[:limit(p)])
    if op=="restore" and p.get("execute") is True:
        targets={str(x.uid()):x for n in fx.layers(stack) for x in [n]+fx.effects(n)}
        errors={}
        with l.ScopedModification("MCP: Restore settings"):
            for uid in changed:
                try:
                    restore_one(targets[uid],stack,old[uid],current[uid])
                except Exception as exc:
                    errors[uid]=str(exc)
        result.update(errors=errors,remaining=differences(old,snapshot(stack)))
    return result


def session(stack,p):
    import substance_painter.layerstack as l
    key=identity(stack)
    op=p["action"]
    if op=="list":
        return {name:uid for (project,name),uid in _sessions.items() if project==key}
    token=(key,p["name"])
    with l.ScopedModification("MCP: edit session"):
        if op=="start":
            name="MCP Edits - "+p["name"]
            if token in _sessions or any(n.get_name()==name for n in fx.layers(stack)):
                raise ValueError("Use a new session name")
            node=l.insert_group(l.InsertPosition.from_textureset_stack(stack))
            node.set_name(name)
            _sessions[token]=str(node.uid())
        elif op in ("hide","show"):
            node=a._lookup(fx.layers(stack),_sessions[token])
            if not isinstance(node,l.GroupLayerNode) or node.get_name()!="MCP Edits - "+p["name"]:
                raise ValueError("Session group changed")
            node.set_visible(op=="show")
        else:
            raise ValueError("Unknown session action")
    return dict(parent_uid=str(node.uid()),visible=node.is_visible(),name=node.get_name())

