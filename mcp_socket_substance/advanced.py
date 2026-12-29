# -*- coding: utf-8 -*-
"""Dispatch for v0.7 advanced tools. No Painter/Qt imports at module load."""
from __future__ import annotations

from . import masks, materials, variants, visual_review, image_analysis, pbr_validation, optimization, export_pipeline, transactions
from . import v080

_MASK_ACTIONS = {"build_procedural_mask", "inspect_mask_stack", "copy_mask_stack", "combine_masks",
                 "build_effect_chain", "validate_dependencies"}
_MATERIAL_ACTIONS = {"list_materials", "inspect_material_template", "build_material", "update_material"}
_VARIANT_ACTIONS = {"create_material_variants", "switch_material_variant", "export_material_json",
                    "import_material_json", "validate_material_json"}
_EXPORT_ACTIONS = {"list_export_profiles", "plan_texture_export", "export_texture_profile",
                   "export_layer_mask", "validate_export"}
_VISUAL_ACTIONS = {"capture_turntable", "capture_channels", "capture_detail", "generate_visual_report"}
_IMAGE_ACTIONS = {"analyze_image", "compare_images"}
_PBR_ACTIONS = {"validate_pbr"}
_OPT_ACTIONS = {"analyze_project_cost", "inspect_resource_usage"}
NEW_ACTIONS = (_MASK_ACTIONS | _MATERIAL_ACTIONS | _VARIANT_ACTIONS | _EXPORT_ACTIONS |
               _VISUAL_ACTIONS | _IMAGE_ACTIONS | _PBR_ACTIONS | _OPT_ACTIONS | {"operation_preflight"} | v080.NEW_ACTIONS)


def dispatch(action: str, p: dict, server) -> dict:
    from pathlib import Path
    if action in v080.NEW_ACTIONS:
        return v080.dispatch(action, p, server)
    for key,suffix in (("report_path",".json"),("diff_path",".png")):
        if p.get(key) and (not Path(p[key]).is_absolute() or Path(p[key]).suffix.lower()!=suffix):
            raise ValueError("Use an absolute "+suffix+" output path")
    if action in _MASK_ACTIONS:
        return masks.handle(action, p, server)
    if action in _MATERIAL_ACTIONS:
        return materials.handle(action, p, server)
    if action in _VARIANT_ACTIONS:
        return variants.handle(action, p, server)
    if action == "capture_turntable":
        return visual_review.capture_turntable(server, p)
    if action == "capture_channels":
        return visual_review.capture_channels(server, p)
    if action == "capture_detail":
        return visual_review.capture_detail(server, p)
    if action == "generate_visual_report":
        return visual_review.visual_report(p)
    if action in _IMAGE_ACTIONS:
        return image_analysis.handle(action, p)
    if action in _PBR_ACTIONS:
        return pbr_validation.handle(action, p, server)
    if action in _OPT_ACTIONS:
        return optimization.handle(action, p, server)
    if action in _EXPORT_ACTIONS:
        return export_pipeline.handle(action, p, server)
    if action == "operation_preflight":
        return transactions.operation_preflight(server, p)
    raise ValueError("Unknown advanced action: " + action)
