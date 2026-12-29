# -*- coding: utf-8 -*-
"""Texture export planning, profiles, native export adapter and manifest validation."""
from __future__ import annotations

import json
import math
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import common as c

_LIB = None
FORMATS = {"PNG": ("png", [8, 16]), "TGA": ("tga", [8]), "TIFF": ("tif", [8, 16]), "EXR": ("exr", [16, 32])}
SIZES = (128, 256, 512, 1024, 2048, 4096, 8192)
SAFE_NAME = re.compile(r"^[A-Za-z0-9 _.\-{}]+$")


def profiles() -> dict:
    global _LIB
    if _LIB is None:
        data = c.load_json_file("export_profiles.json")
        _LIB = data.get("profiles", data)
    return _LIB


def get_profile(profile_id: str) -> dict:
    lib = profiles()
    if profile_id in lib:
        return lib[profile_id]
    for key, val in lib.items():
        if val.get("name", "").casefold() == str(profile_id).casefold():
            return val
    raise ValueError("Unknown export profile: %s. Available: %s" % (profile_id, ", ".join(sorted(lib))))


def list_profiles(p: dict) -> dict:
    lib = profiles()
    rows = [{"id": k, "name": v["name"], "engine": v.get("engine"), "normal_convention": v.get("normal_convention"),
             "formats": v.get("formats"), "packing": sorted((v.get("packing") or {}).keys()),
             "maps": list((v.get("maps") or {}).keys())} for k, v in lib.items()]
    page = c.page(rows, p, default_limit=20)
    if c.detail_level(p) == "full":
        page["items"] = [dict(r, profile=lib[r["id"]]) for r in page["items"]]
    return page


def _sanitize(text: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_.\-]+", "_", str(text)).strip("_")
    return text or "TextureSet"


def plan_export(p: dict) -> dict:
    profile_id = p.get("profile")
    if not profile_id:
        raise ValueError("profile is required")
    profile = get_profile(profile_id)
    directory = p.get("directory")
    if not directory or not Path(directory).is_absolute():
        raise ValueError("directory must be an absolute path")
    root = Path(directory)
    fmt = str(p.get("format", "PNG")).upper()
    if fmt not in profile.get("formats", []):
        raise ValueError("Profile %s does not support format %s (supported: %s)" % (profile_id, fmt, ", ".join(profile.get("formats", []))))
    if fmt not in FORMATS:
        raise ValueError("Unsupported format: " + fmt)
    ext, depths = FORMATS[fmt]
    bit_depth = int(p.get("bit_depth", 8))
    if bit_depth not in depths or bit_depth not in profile.get("bit_depths", {}).get(fmt, depths):
        raise ValueError("Unsupported bit depth %s for %s/%s" % (bit_depth, fmt, profile_id))
    size = int(p.get("resolution", 2048))
    if size not in SIZES:
        raise ValueError("resolution must be one of " + ", ".join(map(str, SIZES)))
    normal = p.get("normal_convention", profile.get("normal_convention", "OpenGL"))
    if normal not in ("OpenGL", "DirectX"):
        raise ValueError("normal_convention must be OpenGL or DirectX")
    texture_sets = p.get("texture_sets") or ([p["texture_set"]] if p.get("texture_set") else ["<texture_set>"])
    if not isinstance(texture_sets, list) or not texture_sets:
        raise ValueError("texture_sets must be a nonempty array")
    template = p.get("template", "{texture_set}_{map}")
    if not SAFE_NAME.match(template) or ".." in template:
        raise ValueError("template contains unsafe characters")
    packing_choice = p.get("packing")
    maps = profile.get("maps", {})
    packing = profile.get("packing") or {}
    if packing_choice in (None, "auto"):
        packing_choice = "native" if packing else "none"
    if packing_choice not in ("native", "none"):
        if packing_choice not in packing:
            raise ValueError("Packing %s is not defined by profile %s" % (packing_choice, profile_id))
    if p.get("channels"):
        requested = set(p["channels"])
        maps = {k: v for k, v in maps.items() if k in requested or (set(v.get("packed", [])) & requested)}
    files, warnings = [], []
    udim = bool(p.get("udim", False))
    for ts in texture_sets:
        for map_key, spec in maps.items():
            if spec.get("packed") and packing_choice == "none":
                continue
            suffix = spec.get("suffix", map_key)
            name_base = template.format(texture_set=_sanitize(ts), map=suffix, channel=map_key)
            if udim:
                name = name_base + ".{udim}"
            else:
                name = name_base
            file_name = name + "." + ext
            file_path = root / file_name
            source = spec.get("source") or "+".join(spec.get("packed") or [])
            row = {"texture_set": ts, "map": map_key, "sources": spec.get("packed") or [spec.get("source")],
                   "suffix": suffix, "file": str(file_path), "format": fmt, "bit_depth": bit_depth,
                   "srgb": bool(spec.get("srgb", False)), "packed": bool(spec.get("packed")),
                   "normal_convention": spec.get("normal", normal) if map_key == "normal" or "Normal" in source else None}
            if row["normal_convention"] and row["normal_convention"] != normal:
                warnings.append("Map %s uses profile/canonical %s; requested %s must be enforced by the export preset."
                                % (map_key, row["normal_convention"], normal))
            files.append(row)
    existing = [f["file"] for f in files if Path(f["file"]).exists() and "{udim}" not in f["file"]]
    if existing and p.get("overwrite") is not True:
        raise FileExistsError("Destination files exist; pass overwrite=true to allow replacing: " + ", ".join(existing[:5]))
    if not files or len({f["file"].casefold() for f in files})!=len(files):
        raise ValueError("No matching maps or duplicate output paths")
    manifest = {"schema": "mcp-socket-substance/export-manifest", "format_version": "1.0",
                "profile": profile_id, "profile_name": profile["name"], "directory": str(root),
                "resolution": size, "format": fmt, "bit_depth": bit_depth,
                "normal_convention": normal, "packing": packing_choice, "udim": udim,
                "texture_sets": texture_sets, "files": files, "overwrite": p.get("overwrite") is True,
                "expected_count": len(files)}
    return {"status": "preview", "manifest": manifest, "files": files, "conflicts": existing,
            "warnings": warnings, "directory_exists": root.exists(), "requires_live_test": True,
            "native_preset_candidates": profile.get("native_preset_candidates", []),
            "notes": profile.get("notes", "")}


def _native_preset(exp, profile: dict) -> Optional[str]:
    candidates = {x.casefold() for x in profile.get("native_preset_candidates", [])}
    for item in exp.list_resource_export_presets():
        rid = item.resource_id
        if rid.name.casefold() in candidates:
            return rid.url()
    for item in exp.list_predefined_export_presets():
        if item.name.casefold() in candidates:
            return item.url
    return None


def export_profile(server, p: dict) -> dict:
    from . import export_batch
    if p.get("profile") in export_batch.INLINE and p.get("execute") is True:
        from . import authoring
        stack=authoring._stack(p)
        return export_batch.export_texture_sets(server,dict(p,texture_set=stack.material().name(),stack=stack.name()))
    plan = plan_export(p)
    if p.get("execute") is not True:
        return plan
    import substance_painter.export as exp
    from . import authoring as a
    profile = get_profile(p["profile"])
    stack = a._stack(p)
    preset = _native_preset(exp, profile)
    if preset is None:
        raise RuntimeError("No matching native Painter export preset found for profile %s. Candidates: %s. Create or select a compatible export preset in Painter; no files were written."
                           % (p["profile"], ", ".join(profile.get("native_preset_candidates", []))))
    if any(k in p for k in ("channels","template","udim")) or p.get("packing") not in (None,"auto","native") or p.get("normal_convention",profile.get("normal_convention"))!=profile.get("normal_convention"):
        raise ValueError("Custom channels, names, UDIM, packing and normal overrides are planning options only. Execution follows the native preset.")
    root = Path(p["directory"])
    name = stack.material().name() + (("/" + stack.name()) if stack.name() else "")
    fmt = plan["manifest"]["format"].lower()
    fmt = "tif" if fmt == "tiff" else fmt
    cfg = dict(exportShaderParams=False, exportPath=root.as_posix(), defaultExportPreset=preset,
               exportList=[{"rootPath": name}],
               exportParameters=[{"parameters": dict(sizeLog2=int(math.log2(plan["manifest"]["resolution"])),
                                                        fileFormat=fmt, paddingAlgorithm="infinite",
                                                        bitDepth=str(plan["manifest"]["bit_depth"]))}])
    try:
        expected = [Path(f) for group in exp.list_project_textures(cfg).values() for f in group]
    except Exception as exc:
        raise RuntimeError("Native export preset cannot be planned for this project: %s" % exc) from exc
    if not expected:
        raise RuntimeError("Native export preset produced no planned textures")
    expected = [f.resolve() for f in expected]
    if any(root.resolve() not in f.parents for f in expected) or len(set(expected))!=len(expected):
        raise ValueError("Unexpected native destination or duplicate file")
    if p.get("manifest_path"):
        mp=Path(p["manifest_path"])
        if not mp.is_absolute() or mp.suffix.lower()!=".json" or mp.resolve() in expected:
            raise ValueError("Choose an absolute JSON manifest path")
        if mp.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Manifest exists")
    conflicts = [str(f) for f in expected if f.exists()]
    if conflicts and p.get("overwrite") is not True:
        raise FileExistsError("Actual native export would overwrite existing files; pass overwrite=true: " + ", ".join(conflicts[:5]))
    root.mkdir(parents=True, exist_ok=True)
    outcome = exp.export_project_textures(cfg)
    written = [str(f) for f in expected if f.is_file() and f.stat().st_size]
    active={ch.name for ch in stack.all_channels()}
    optional={"emission":"Emissive","emissive":"Emissive","alpha":"Opacity","opacity":"Opacity","displacement":"Height","height":"Height"}
    skipped=[f for f in expected if str(f) not in written and optional.get(f.stem.split("_")[-1].lower(),"*") not in active and f.stem.split("_")[-1].lower() in optional]
    expected=[f for f in expected if f not in skipped]
    missing = [str(f) for f in expected if str(f) not in written]
    if skipped:
        plan["warnings"].append("Channels absent: "+", ".join(f.stem for f in skipped))
    manifest = dict(plan["manifest"], files=list(map(str,expected)),expected_count=len(expected),texture_sets=[stack.material().name()], actual_files=written, missing_after_export=missing,
                    native_preset=preset, outcome_status=outcome.status.name,
                    message=getattr(outcome, "message", ""),
                    actual_file_count=len(written))
    manifest_path = p.get("manifest_path")
    if manifest_path:
        mp = Path(manifest_path)
        if mp.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Manifest exists; pass overwrite=true")
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        manifest["manifest_path"] = str(mp)
    return {"status": "success" if outcome.status==exp.ExportStatus.Success and written and not missing else ("partial" if written else "failed"),
            "manifest": manifest, "files": written, "missing": missing, "outcome": outcome.status.name,
            "created": written, "modified": conflicts if p.get("overwrite") is True else [],
            "skipped": [], "warnings": plan["warnings"], "errors": [], "rollback_available": False, "checkpoint": None}


def export_layer_mask(server, p: dict) -> dict:
    from . import authoring as a
    from . import effects as fx
    import substance_painter.layerstack as ls
    stack = a._stack(p)
    node = a._lookup(fx.layers(stack), p["uid"])
    if not node.has_mask():
        raise ValueError("Layer has no mask")
    directory = p.get("directory")
    if not directory or not Path(directory).is_absolute():
        raise ValueError("directory must be an absolute path")
    root = Path(directory)
    mode = p.get("mode", "spmsk")
    if mode not in ("spmsk", "viewport_capture"):
        raise ValueError("mode must be spmsk or viewport_capture")
    name = p.get("name") or (node.get_name() + "_mask")
    if not re.fullmatch(r"[\w -]{1,100}", name):
        raise ValueError("Use a plain file name")
    if mode == "spmsk":
        target = root / (name + ".spmsk")
        if target.exists() and p.get("overwrite") is not True:
            raise FileExistsError("Mask file exists; pass overwrite=true: " + str(target))
        plan = {"status": "preview", "mode": mode, "path": str(target), "exact_mask_data": True,
                "note": "Exports native Smart Mask package (.spmsk), not a rendered bitmap."}
        if p.get("execute") is not True:
            return plan
        root.mkdir(parents=True, exist_ok=True)
        ls.export_as_smart_mask(node, name, str(root))
        files = [str(target)] if target.is_file() else []
        return dict(plan, status="success" if files else "failed", files=files, created=files,
                    modified=[], skipped=[], warnings=[], errors=[], rollback_available=False, checkpoint=None)
    # viewport capture of mask display mode: screenshot, not raw linear mask data
    out = root / (name + ".png")
    if out.exists() and p.get("overwrite") is not True:
        raise FileExistsError("Mask image exists; pass overwrite=true: " + str(out))
    plan = {"status": "preview", "mode": mode, "path": str(out), "exact_mask_data": False,
            "note": "Captures the Painter Mask display mode; this is a lit viewport screenshot, not raw mask data."}
    if p.get("execute") is not True:
        return plan
    from . import visual_review as vr
    from . import viewport as view
    before = view.state()
    selected = ls.get_selected_nodes(stack)
    part = ls.get_selection_type(selected[0]) if len(selected) == 1 and isinstance(selected[0], ls.LayerNode) else None
    errors = []
    try:
        ls.set_selected_nodes([node])
        ls.set_selection_type(node,ls.SelectionType.Mask)
        vr._wait(120)
        res = view.display(dict(p,mode="Mask"))
        vr._wait(400)
        shot = server._h_get_screenshot({"mode": "viewport", "max_size": 2048})["filepath"]
        root.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.copyfile(shot,out)
    finally:
        errors = vr._restore(server, before, selected, part, {"view": True})
    return dict(plan, status="success" if out.exists() else "failed", filepath=str(out), created=[str(out)],
                modified=[], skipped=[], warnings=["Viewport screenshot; not raw linear mask data"],
                errors=errors, rollback_available=False, checkpoint=None)


def validate_export(p: dict) -> dict:
    manifest = p.get("manifest")
    if manifest is None and p.get("manifest_path"):
        manifest = c.read_json_text(Path(p["manifest_path"]).read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("manifest object or manifest_path is required")
    directory = Path(p.get("directory") or manifest.get("directory") or "")
    errors, warnings, files = [], [], []
    entries = manifest.get("files") or manifest.get("actual_files") or []
    if not entries:
        errors.append("Manifest has no files")
    if manifest.get("schema",manifest.get("format")) not in ("mcp-socket-substance/export-manifest","mcp-socket-substance/pack-manifest"):
        warnings.append("Unknown manifest format")
    if directory and not directory.is_absolute():
        errors.append("Manifest directory is not absolute")
    for entry in entries:
        path = Path(entry["file"] if isinstance(entry, dict) else entry)
        row = {"file": str(path), "exists": path.is_file(), "size": path.stat().st_size if path.is_file() else 0}
        if not row["exists"]:
            errors.append("Missing file: " + str(path))
        elif row["size"] == 0:
            errors.append("Empty file: " + str(path))
        files.append(row)
    actual = set()
    if directory and directory.is_dir():
        actual = {str(f) for f in directory.iterdir() if f.is_file()}
    expected_set = {str(Path(e["file"] if isinstance(e, dict) else e)) for e in entries}
    extras = sorted(actual - expected_set)
    if extras:
        warnings.append("Directory contains files not in manifest: %d" % len(extras))
    complete = not errors
    visible_files=files[:20] if p.get("detail")=="summary" else files
    return {"status": "valid" if complete else "invalid", "complete": complete, "errors": errors,
            "warnings": warnings, "expected_count": len(entries), "present_count": sum(1 for f in files if f["exists"]),
            "missing_count": sum(1 for f in files if not f["exists"]), "files": visible_files, "extra_files": extras[:50]}


def handle(action: str, p: dict, server) -> dict:
    if action == "list_export_profiles":
        return list_profiles(p)
    if action == "plan_texture_export":
        return plan_export(p)
    if action == "export_texture_profile":
        return export_profile(server, p)
    if action == "export_layer_mask":
        return export_layer_mask(server, p)
    if action == "validate_export":
        return validate_export(p)
    raise ValueError("Unknown export action: " + action)
