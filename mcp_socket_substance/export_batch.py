# -*- coding: utf-8 -*-
"""Batch texture-set export, package validation and isolated group export."""
from __future__ import annotations

import json
import math
from pathlib import Path

from . import common as c, export_pipeline as ep


def validate_package(p):
    manifest = p.get("manifest")
    if manifest is None and p.get("manifest_path"):
        manifest = c.read_json_text(Path(p["manifest_path"]).read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("manifest or manifest_path is required")
    base = ep.validate_export(p)
    errors = list(base["errors"]); warnings = list(base["warnings"])
    entries = manifest.get("files") or manifest.get("actual_files") or []
    details = []
    for e in entries:
        path = Path(e["file"] if isinstance(e, dict) else e)
        row = {"file": str(path), "exists": path.is_file()}
        if path.is_file():
            row["size"] = path.stat().st_size
            if path.suffix.lower() == ".png":
                try:
                    head = path.read_bytes()[:33]
                    if head[:8] != b"\x89PNG\r\n\x1a\n":
                        errors.append("Not a PNG file: " + str(path))
                    else:
                        import struct
                        w, h, depth, ctype = struct.unpack(">IIBB", head[16:26])
                        row.update(width=w, height=h, bit_depth=depth, png_color_type=ctype)
                        if manifest.get("resolution") and w != manifest["resolution"]:
                            warnings.append("PNG width %s differs from manifest resolution %s: %s" % (w, manifest["resolution"], path.name))
                except Exception as exc:
                    errors.append("PNG header check failed for %s: %s" % (path, exc))
        details.append(row)
    formats = {Path(e["file"] if isinstance(e, dict) else e).suffix.lower() for e in entries}
    complete = not errors
    return {"status": "valid" if complete else "invalid", "complete": complete, "errors": errors,
            "warnings": warnings, "expected_count": len(entries), "present_count": sum(1 for d in details if d["exists"]),
            "missing_count": sum(1 for d in details if not d["exists"]), "files": details[: (20 if p.get("detail") == "summary" else 200)],
            "formats": sorted(formats), "manifest_format": manifest.get("format")}


# Inline Painter presets use mesh, virtual and document sources without shelf dependencies.
INLINE = {"houdini_karma_materialx","openpbr","usd_preview_surface","redshift_standard_material",
          "vray_metallic_roughness","gltf_2","materialx_standard_surface"}


def inline_maps(profile, p):
    def channel(dst, source, kind, component):
        return dict(destChannel=dst,srcChannel=component,srcMapType=kind,srcMapName=source)
    specs = {"base_color":("basecolor","documentMap","RGB"), "metallic":("metallic","documentMap","L"),
             "roughness":("roughness","documentMap","L"),"normal":("Normal_"+p.get("normal_convention","OpenGL"),"virtualMap","RGB"),
             "height":("height","documentMap","L"),"ao":("ambient_occlusion","meshMap","L"),
             "emissive":("emissive","documentMap","RGB"),"emission":("emissive","documentMap","RGB"),
             "opacity":("opacity","documentMap","L")}
    maps=[]
    for key,spec in profile["maps"].items():
        if p.get("channels") and key not in p["channels"]: continue
        if key=="orm":
            channels=[channel("R","ambient_occlusion","meshMap","L"),channel("G","roughness","documentMap","L"),channel("B","metallic","documentMap","L")]
        else:
            src,kind,dest=specs[key]
            channels=[channel(k,src,kind,k) for k in dest]
        name=p.get("template","{texture_set}_{map}").format(texture_set="$textureSet",map=spec["suffix"],channel=key)
        if p.get("udim"): name+=".$udim"
        maps.append(dict(fileName=name,channels=channels))
    if not maps: raise ValueError("No matching channels")
    return maps


def export_texture_sets(server, p):
    profile_id = p.get("profile")
    if not profile_id:
        raise ValueError("profile is required")
    profile = ep.get_profile(profile_id)
    directory = p.get("directory")
    if not directory or not Path(directory).is_absolute():
        raise ValueError("directory must be absolute")
    root = Path(directory)
    # Determine target texture sets / stacks from live project when available.
    targets = []
    if server is not None and server._project_is_open():
        sets = server._sets({"texture_set": p["texture_set"]} if p.get("texture_set") else {})
        wanted = p.get("texture_sets")
        if isinstance(wanted, list) and wanted:
            if "all" in wanted or "*" in wanted:
                pass
            else:
                if set(wanted)-{t.name() for t in sets}: raise ValueError("Unknown Texture Set")
                sets = [t for t in sets if t.name() in set(wanted)]
        elif p.get("texture_set"):
            sets = [t for t in sets if t.name() == p["texture_set"]]
        for ts in sets:
            for stack in ts.all_stacks():
                if p.get("stack") and stack.name() != p["stack"]:
                    continue
                root_name = ts.name() + (("/" + stack.name()) if stack.name() else "")
                targets.append({"texture_set": ts.name(), "stack": stack.name(), "rootPath": root_name})
    else:
        ts_list = p.get("texture_sets") or ([p["texture_set"]] if p.get("texture_set") else [])
        for ts in ts_list:
            targets.append({"texture_set": ts, "stack": p.get("stack"), "rootPath": ts})
    if not targets:
        raise ValueError("No matching Texture Sets/stacks")
    plan = ep.plan_export(dict(p, texture_sets=[t["texture_set"] for t in targets]))
    fmt = plan["manifest"]["format"].lower()
    native_fmt = "tif" if fmt == "tiff" else fmt
    manifest = dict(plan["manifest"], targets=targets, requested_texture_sets=[t["texture_set"] for t in targets],
                    status="preview", actual_files=[], missing_after_export=[])
    result = {"status": "preview", "operation_id": None, "manifest": manifest, "files": [], "missing": [],
              "created": [], "modified": [], "skipped": [], "warnings": list(plan["warnings"]),
              "errors": [], "checkpoint": None, "rollback_available": False, "restore_errors": [], "elapsed_ms": 0}
    if p.get("execute") is not True:
        return result
    import substance_painter.export as exp
    preset = "MCP PBR" if profile_id in INLINE else ep._native_preset(exp, profile)
    if preset is None:
        raise RuntimeError("No matching native Painter export preset found for profile %s. Create a compatible export preset; no files were written." % profile_id)
    cfg = dict(exportShaderParams=False, exportPath=root.as_posix(), defaultExportPreset=preset,
               exportList=[{"rootPath": t["rootPath"]} for t in targets],
               exportParameters=[{"parameters": dict(sizeLog2=int(math.log2(manifest["resolution"])),
                                                        fileFormat=native_fmt,paddingAlgorithm="infinite",
                                                        bitDepth=str(manifest["bit_depth"]))}])
    if profile_id in INLINE:
        cfg["exportPresets"]=[dict(name=preset,maps=inline_maps(profile,p))]
        cfg["exportParameters"][0]["parameters"]["dithering"]=False
    try:
        expected = [Path(f) for group in exp.list_project_textures(cfg).values() for f in group]
    except Exception as exc:
        raise RuntimeError("Native export preset cannot plan multi-set export: %s" % exc) from exc
    if not expected:
        raise RuntimeError("Native export preset produced no planned files")
    # UDIM filter in plan/manifest: keep native results, report mismatch if filtering requested.
    expected=[f.resolve() for f in expected]
    if len(set(expected))!=len(expected) or any(root.resolve() not in f.parents for f in expected):
        raise ValueError("Invalid native path or duplicate output")
    if p.get("manifest_path"):
        mp=Path(p["manifest_path"])
        if not mp.is_absolute() or mp.suffix.lower()!=".json" or (mp.exists() and p.get("overwrite") is not True):
            raise ValueError("Choose a free absolute JSON path")
    if p.get("pack_sources") or p.get("packing") not in (None,"auto","native") or (profile_id not in INLINE and (p.get("channels") or p.get("template") or p.get("udim") or p.get("normal_convention",profile.get("normal_convention"))!=profile.get("normal_convention"))):
        raise ValueError("Execution follows the native preset. Use pack_texture_channels separately.")
    conflicts = [str(f) for f in expected if f.exists()]
    if conflicts and p.get("overwrite") is not True:
        raise FileExistsError("Existing export files would be overwritten; pass overwrite=true: " + ", ".join(conflicts[:5]))
    root.mkdir(parents=True, exist_ok=True)
    outcome = exp.export_project_textures(cfg)
    written = [str(f) for f in expected if f.is_file()]
    optional={"emissioncolor":"Emissive","alpha":"Opacity","opacity":"Opacity","emissive":"Emissive","emission":"Emissive","height":"Height","displacement":"Height"}
    active={ch.name for ts in sets for st in ts.all_stacks() for ch in st.all_channels()}
    absent=[f for f in expected if not f.is_file() and optional.get(f.stem.split("_")[-1].lower()) not in active|{None}]
    expected=[f for f in expected if f not in absent]
    result["skipped"]=list(map(str,absent))
    manifest.update(files=list(map(str,expected)),expected_count=len(expected))
    missing = [str(f) for f in expected if not f.is_file()]
    manifest.update(actual_files=written, missing_after_export=missing, native_preset=preset,
                    outcome_status=outcome.status.name, actual_file_count=len(written),
                    status="success" if outcome.status==exp.ExportStatus.Success and written and not missing else ("partial" if written else "failed"))
    report_path = p.get("manifest_path")
    if report_path:
        mp = Path(report_path)
        if not mp.is_absolute():
            raise ValueError("manifest_path must be absolute")
        if mp.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Manifest exists; pass overwrite=true")
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        manifest["manifest_path"] = str(mp)
    result.update(status=manifest["status"], files=written, missing=missing, created=written,
                  modified=conflicts if p.get("overwrite") is True else [], manifest=manifest)
    return result


def export_isolated_layer(server, p):
    from . import authoring as a
    from . import effects as fx
    import substance_painter.layerstack as ls
    directory = p.get("directory")
    if not directory or not Path(directory).is_absolute():
        raise ValueError("directory must be absolute")
    root = Path(directory)
    if root.exists() and any(root.iterdir()) and p.get("overwrite") is not True:
        raise FileExistsError("Destination directory is not empty; pass overwrite=true")
    stack = a._stack(p)
    node = a._lookup(fx.layers(stack), p["uid"])
    group = isinstance(node, ls.GroupLayerNode)
    plan = {"status": "preview", "uid": str(node.uid()), "name": node.get_name(),
            "group": group, "directory": str(root), "type": "ISOLATED_GROUP_EXPORT" if group else "UNSUPPORTED_INDIVIDUAL_LAYER",
            "file_format": "spsm" if group else None,
            "note": ("Native smart-material package of the group (supported structure, not a rendered bitmap)."
                     if group else "Painter Python API has no verified single-layer isolated texture export; use export_isolated_layer on a group or export_layer_mask/viewport capture. The project is not modified.")}
    if p.get("execute") is not True:
        return plan
    if not group:
        return {**plan, "status": "unsupported", "created": [], "modified": [], "skipped": [{"uid": str(node.uid()), "reason": "individual layer isolation unsupported"}],
                "warnings": [plan["note"]], "errors": [], "checkpoint": None, "rollback_available": False,
                "restore_errors": [], "elapsed_ms": 0}
    root.mkdir(parents=True, exist_ok=True)
    name=p.get("name") or node.get_name()
    if not name or Path(name).name!=name or ":" in name: raise ValueError("Plain material name required")
    ls.export_as_smart_material(node,name,str(root))
    target=root/(name+".spsm")
    files=[str(target)] if target.is_file() else []
    return {**plan, "status": "success" if files else "failed", "files": files, "created": files,
            "modified": [], "skipped": [], "warnings": [], "errors": [], "checkpoint": None,
            "rollback_available": False, "restore_errors": [], "elapsed_ms": 0}


def handle(action, p, server):
    if action == "export_texture_sets":
        return export_texture_sets(server, p)
    if action == "export_isolated_layer":
        return export_isolated_layer(server, p)
    if action == "validate_texture_package":
        return validate_package(p)
    raise ValueError("Unknown export batch action: " + action)
