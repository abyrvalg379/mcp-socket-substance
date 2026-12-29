# -*- coding: utf-8 -*-
"""Extended bridge capabilities. All Painter access is lazy inside the function."""
from __future__ import annotations

NEW_TOOLS = [
    "build_procedural_mask", "inspect_mask_stack", "copy_mask_stack", "combine_masks",
    "build_effect_chain", "validate_dependencies", "list_materials", "inspect_material_template",
    "build_material", "update_material", "create_material_variants", "switch_material_variant",
    "export_material_json", "import_material_json", "validate_material_json", "capture_turntable",
    "capture_channels", "capture_detail", "analyze_image", "compare_images", "generate_visual_report",
    "validate_pbr", "analyze_project_cost", "inspect_resource_usage", "list_export_profiles",
    "plan_texture_export", "export_texture_profile", "export_layer_mask", "validate_export",
    "operation_preflight",
]
UI_DEPENDENT = [
    "capture_turntable", "capture_channels", "capture_detail", "generate_visual_report",
    "export_layer_mask(mode=viewport_capture)", "move_layer(allow_mouse=true)", "duplicate_layer",
    "create_group(layer_uids)", "set_layer_parameters(color_label)", "preview_resources",
    "set_view_mode", "capture_views", "compare_variants", "display_look_sliders",
]
LIVE_ONLY = [
    "Any effect chain insertion (generator/filter/smart mask/levels/compare/anchor) into a live stack",
    "SBSAR parameter name matching uses only keys present in the live source; missing names are reported",
    "Material build/update and recipe apply on real layers", "Turntable/channel/detail captures and state restore",
    "Native export preset mapping and packing (ORM/RMA/MaskMap)",
]


def build(server, base: dict) -> dict:
    sp = server._sp()
    modules = {}
    for name in ("application", "project", "textureset", "layerstack", "export", "resource", "ui", "display", "logging", "baking", "event", "source", "levels"):
        try:
            import importlib
            importlib.import_module("substance_painter." + name)
            modules[name] = True
        except Exception:
            modules[name] = False
    ls = sp.layerstack
    blending = sorted(getattr(getattr(ls, "BlendingMode", None), "__members__", {}).keys())
    effect_types = [n for n in ("GeneratorEffectNode", "FilterEffectNode", "LevelsEffectNode", "FillEffectNode",
                                "CompareMaskEffectNode", "AnchorPointEffectNode", "SmartMaskEffectNode",
                                "ColorSelectionEffectNode", "PaintEffectNode") if hasattr(ls, n)]
    insert_ops = [n for n in ("insert_paint", "insert_fill", "insert_generator_effect", "insert_filter_effect",
                              "insert_levels_effect", "insert_compare_mask_effect", "insert_color_selection_effect",
                              "insert_group", "instantiate", "insert_anchor_point_effect", "insert_smart_mask",
                              "insert_smart_material", "export_as_smart_material", "export_as_smart_mask")
                  if hasattr(ls, n)]
    viewport = None
    try:
        from . import viewport as view
        viewport = view.state() if server._project_is_open() else None
    except Exception:
        pass
    base.update({
        "version": server.VERSION, "bridge_version": server.VERSION, "painter_version": server._app_version() or None,
        "api_available": modules, "supported_operations": {"layerstack_insert": sorted(insert_ops),
                                                              "new_tools": NEW_TOOLS},
        "blending_modes": blending, "effect_types": sorted(effect_types),
        "ui_dependent": sorted(UI_DEPENDENT), "ui_dependent_available": bool(server._project_is_open()),
        "viewport_available": viewport is not None,
        "live_only_features": [x for x in LIVE_ONLY if isinstance(x, str)] + [
            "Native export preset matching and packed channel output",
            "Restoration of camera, HDRI, exposure, environment rotation, display mode and selection"],
        "environment": {"python": __import__("sys").version.split()[0], "readonly": server._readonly(),
                        "project_open": server._project_is_open(), "main_thread_pump": server._MAIN_TIMER is not None,
                        "max_json_bytes": 256 * 1024, "max_batch_steps": 50},
        "detail_levels": ["summary", "normal", "full"], "pagination": ["limit", "offset", "total", "has_more"],
        "limitations": base.get("limits", []) + [
            "SBSAR parameter names are never invented; only parameters reported by the live source are set",
            "Painted pixels and arbitrary painted masks cannot be serialized or transferred via Python API",
            "Checkpoints restore supported parameters, not pixel content or full structure",
            "No atomic rollback: Painter has no undo-stack API",
            "Viewport image analysis is display-referred, not linear PBR channel data",
        ],
    })
    return base
