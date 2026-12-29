# -*- coding: utf-8 -*-
"""v0.8.0 MCP tool router. No Painter/Qt imports at module load."""
from __future__ import annotations

from . import (regions, material_graph, decals, stencil, procedural, texture_processing, damage,
               sbsar, resource_catalog, review, image_metrics, channel_packing, export_batch,
               operation_queue, cache, diagnostics)

NEW_ACTIONS = {
    "inspect_geometry_regions", "resolve_region", "apply_region_mask", "manage_regions",
    "inspect_material_dependencies", "update_material_components", "compare_material_state",
    "create_decal", "inspect_decal", "update_decal", "generate_stencil",
    "generate_procedural_texture", "list_texture_generators", "process_height_normal",
    "generate_damage", "inspect_sbsar", "set_sbsar_parameters", "manage_sbsar_presets",
    "build_resource_catalog", "capture_view_series", "manage_camera_presets", "evaluate_viewpoints",
    "compare_reference", "analyze_texture_maps", "review_material_variants", "pack_texture_channels",
    "export_texture_sets", "export_isolated_layer", "validate_texture_package",
    "start_operation", "get_operation_status", "cancel_operation", "list_operations",
    "inspect_cache", "refresh_cache",
}


def dispatch(action, p, server):
    from pathlib import Path
    for key in ("report_path", "diff_path", "heatmap_path", "manifest_path", "output_path"):
        if p.get(key) and not Path(p[key]).is_absolute():
            raise ValueError("%s must be an absolute path" % key)
    for key in ("report_path","manifest_path","heatmap_path","diff_path"):
        if p.get(key) and Path(p[key]).suffix.lower()!=(".json" if key in ("report_path","manifest_path") else ".png"):
            raise ValueError("Wrong output extension for "+key)
    if p.get("report_path") and Path(p["report_path"]).exists() and p.get("overwrite") is not True:
        raise FileExistsError("Report already exists")
    if p.get("diff_path") and p.get("heatmap_path"):
        raise ValueError("Choose a diff or a heatmap")
    if p.get("action")=="export" and Path(p.get("path","")).suffix.lower()!=".json":
        raise ValueError("Choose a JSON file")
    if p.get("file_name") and ":" in p["file_name"]: raise ValueError("Plain file name required")
    if action in ("inspect_geometry_regions", "resolve_region", "manage_regions", "apply_region_mask"):
        return regions.handle(action, p, server)
    if action in ("inspect_material_dependencies", "update_material_components", "compare_material_state"):
        return material_graph.handle(action, p, server)
    if action in ("create_decal", "inspect_decal", "update_decal"):
        return decals.handle(action, p, server)
    if action == "generate_stencil":
        return stencil.handle(action, p, server)
    if action in ("list_texture_generators", "generate_procedural_texture"):
        return procedural.handle(action, p, server)
    if action == "process_height_normal":
        return texture_processing.handle(action, p, server)
    if action == "generate_damage":
        return damage.handle(action, p, server)
    if action in ("inspect_sbsar", "set_sbsar_parameters", "manage_sbsar_presets"):
        return sbsar.handle(action, p, server)
    if action == "build_resource_catalog":
        return resource_catalog.handle(action, p, server)
    if action in ("capture_view_series", "manage_camera_presets", "evaluate_viewpoints", "review_material_variants"):
        return review.handle(action, p, server)
    if action == "compare_reference":
        return image_metrics.handle(action, p, server)
    if action == "analyze_texture_maps":
        return image_metrics.handle(action, p, server)
    if action == "pack_texture_channels":
        return channel_packing.handle(action, p, server)
    if action in ("export_texture_sets", "export_isolated_layer", "validate_texture_package"):
        return export_batch.handle(action, p, server)
    if action in ("start_operation", "get_operation_status", "cancel_operation", "list_operations"):
        return operation_queue.handle(action, p, server)
    if action in ("inspect_cache", "refresh_cache"):
        return cache.handle(action, p, server)
    raise ValueError("Unknown v0.8 action: " + action)
