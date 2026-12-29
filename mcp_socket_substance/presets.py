# -*- coding: utf-8 -*-
"""Named material parameter presets (pure data + merging)."""
from __future__ import annotations

PRESETS = {
    "field_used": {"age": 0.72, "wear": 0.68, "dirt": 0.62, "dust": 0.45, "rust": 0.45, "humidity": 0.42, "oil": 0.38},
    "factory_fresh": {"age": 0.12, "wear": 0.12, "dirt": 0.08, "dust": 0.06, "rust": 0.0, "humidity": 0.05, "oil": 0.05},
    "scrap_yard": {"age": 0.95, "wear": 0.85, "dirt": 0.85, "dust": 0.65, "rust": 0.9, "humidity": 0.65, "oil": 0.55},
    "arctic": {"age": 0.35, "wear": 0.35, "dirt": 0.2, "dust": 0.75, "rust": 0.15, "humidity": 0.7, "oil": 0.1},
    "desert_dust": {"age": 0.6, "wear": 0.5, "dirt": 0.55, "dust": 0.9, "rust": 0.2, "humidity": 0.05, "oil": 0.15},
    "oil_soaked": {"age": 0.55, "wear": 0.55, "dirt": 0.65, "dust": 0.2, "rust": 0.25, "humidity": 0.25, "oil": 0.9},
    "museum_clean": {"age": 0.25, "wear": 0.2, "dirt": 0.08, "dust": 0.05, "rust": 0.05, "humidity": 0.02, "oil": 0.05},
    "winter_camo": {"paint_color": [0.72, 0.74, 0.72], "primer_color": [0.42, 0.36, 0.28]},
    "olive_drab": {"paint_color": [0.24, 0.29, 0.18]},
    "red_oxide": {"paint_color": [0.42, 0.24, 0.16]},
    "gunmetal_dark": {"paint_color": [0.12, 0.13, 0.15], "metal_color": [0.16, 0.17, 0.18]},
}


def preset_names():
    return sorted(PRESETS)


def get_preset(name):
    if name not in PRESETS:
        raise ValueError("Unknown preset: %s. Available: %s" % (name, ", ".join(preset_names())))
    return dict(PRESETS[name])


def apply_preset(template_id, preset, base_params=None):
    from . import materials as mat
    template = mat.get_template(template_id)
    params = dict(base_params or {})
    params.update(get_preset(preset))
    params = {k: v for k, v in params.items() if k in template.get("parameters", {})}
    return mat.resolve_params(template, params)
