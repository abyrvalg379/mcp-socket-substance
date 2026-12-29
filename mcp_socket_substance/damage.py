# -*- coding: utf-8 -*-
"""Procedural damage presets. Builds editable mask effect-chain plans; no geometry is altered."""
from __future__ import annotations

from . import common as c

DAMAGE_TYPES = {
    "fine_scratches": {"preset": "high_frequency_wear", "mesh_maps": ["Curvature"], "params": ["intensity", "size", "density", "scale", "seed", "direction"]},
    "directional_scratches": {"preset": "directional_abrasion", "mesh_maps": ["Curvature", "WorldSpaceNormal"], "params": ["intensity", "density", "scale", "seed", "direction"]},
    "deep_scratches": {"preset": "exposed_convex_edges", "mesh_maps": ["Curvature", "Height"], "params": ["intensity", "size", "density", "scale", "seed", "direction"]},
    "abrasion": {"preset": "high_frequency_wear", "mesh_maps": ["AmbientOcclusion", "Curvature"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "paint_chips_small": {"preset": "paint_breakthrough", "mesh_maps": ["Curvature", "AmbientOcclusion"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "paint_chips_large": {"preset": "paint_breakthrough", "mesh_maps": ["Curvature", "AmbientOcclusion"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "multilevel_paint_chips": {"preset": "primer_exposure", "mesh_maps": ["Curvature", "AmbientOcclusion", "Thickness"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "exposed_primer": {"preset": "primer_exposure", "mesh_maps": ["Curvature", "AmbientOcclusion"], "params": ["intensity", "density", "scale", "seed"]},
    "exposed_steel": {"preset": "bare_metal", "mesh_maps": ["Curvature", "AmbientOcclusion"], "params": ["intensity", "density", "scale", "seed"]},
    "oxidation_under_paint": {"preset": "rust_allowed_area", "mesh_maps": ["AmbientOcclusion", "Thickness", "Curvature"], "params": ["intensity", "density", "scale", "seed"]},
    "fresh_impact": {"preset": "paint_breakthrough", "mesh_maps": ["Curvature", "Height"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "old_impact": {"preset": "primer_exposure", "mesh_maps": ["Curvature", "AmbientOcclusion"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "shallow_dents": {"preset": "local_contact", "mesh_maps": ["Curvature", "Height"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "rust_pitting": {"preset": "rust_allowed_area", "mesh_maps": ["AmbientOcclusion", "Thickness"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "edge_deformation": {"preset": "exposed_convex_edges", "mesh_maps": ["Curvature"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "welding_heat_tint": {"preset": "low_frequency_variation", "mesh_maps": ["Curvature", "Position"], "params": ["intensity", "scale", "seed"], "note": "Procedural tint band; does not detect real weld location."},
    "weld_grinding": {"preset": "directional_abrasion", "mesh_maps": ["Curvature", "WorldSpaceNormal"], "params": ["intensity", "density", "scale", "seed", "direction"]},
    "manufacturing_marks": {"preset": "directional_abrasion", "mesh_maps": ["Curvature", "WorldSpaceNormal"], "params": ["intensity", "density", "scale", "seed", "direction"]},
    "fastener_wear": {"preset": "fastener_surround", "mesh_maps": ["AmbientOcclusion", "Curvature"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "lubricant_accumulation": {"preset": "oil_collection", "mesh_maps": ["AmbientOcclusion", "Thickness"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "track_contact_polish": {"preset": "exposed_convex_edges", "mesh_maps": ["Curvature", "AmbientOcclusion"], "params": ["intensity", "density", "scale", "seed"]},
    "exhaust_soot": {"preset": "gravity_dust", "mesh_maps": ["WorldSpaceNormal", "Position"], "params": ["intensity", "size", "density", "scale", "seed"]},
    "dried_water_marks": {"preset": "waterline", "mesh_maps": ["Position", "WorldSpaceNormal"], "params": ["intensity", "density", "scale", "seed"]},
    "salt_corrosion": {"preset": "deep_cavities", "mesh_maps": ["AmbientOcclusion", "Thickness"], "params": ["intensity", "density", "scale", "seed"]},
    "layered_mud": {"preset": "lower_body_dirt", "mesh_maps": ["Position", "WorldSpaceNormal", "AmbientOcclusion"], "params": ["intensity", "size", "density", "scale", "seed"]},
}


def plan_damage(kind, params=None, area=None, mask=None, anchor=None):
    if kind not in DAMAGE_TYPES:
        raise ValueError("Unknown damage type: %s. Available: %s" % (kind, ", ".join(sorted(DAMAGE_TYPES))))
    spec = DAMAGE_TYPES[kind]
    p = {}
    for key, val in (params or {}).items():
        if key not in ("intensity", "size", "density", "scale", "seed", "direction"):
            raise ValueError("Unknown damage parameter: " + key)
        if key == "seed":
            p[key] = c.as_int(val, key, 0, 2147483647)
        elif key == "scale":
            p[key] = c.as_float(val, key, 0.01, 1000.0)
        elif key == "direction":
            p[key] = c.as_float(val, key, 0.0, 1.0)
        else:
            p[key] = c.unit(val, key)
    if "intensity" in p and "opacity" not in p:
        p["opacity"] = p["intensity"]
    from . import masks
    base = masks.preset_chain(spec["preset"], {k: v for k, v in p.items() if k in masks.PARAM_SPECS})
    if "density" in p:
        base = masks.validate_chain(base)
        for step in base:
            if step.get("type") in ("generator", "filter", "thin_fill"):
                step.setdefault("parameters", {})["density"] = p["density"]
                if step.get("type") == "generator":
                    step["blend"] = "Multiply" if p["density"] < 0.5 else "Normal"
    if "size" in p:
        for step in base:
            if step.get("type") in ("generator", "filter"):
                step.setdefault("parameters", {})["scale"] = round(1.0 + 4.0 * p["size"], 3)
    if "direction" in p:
        for step in base:
            if step.get("type") in ("generator", "filter"):
                step.setdefault("parameters", {})["direction"] = p["direction"]
    if mask or anchor:
        base.insert(0, {"id": "area_input", "type": "anchor_point", "name": anchor or "damage_area",
                        "opacity": 1.0, "blend": "Multiply"})
    return {"status": "preview", "damage_type": kind, "preset": spec["preset"],
            "parameters": p, "mesh_maps": spec["mesh_maps"], "steps": base,
            "region": area, "mask": mask, "anchor": anchor,
            "requires_live_test": True, "geometry_modified": False,
            "note": spec.get("note", "Height/Normal layer effect only; the mesh geometry is never modified. Local effects require a target layer mask or region.")}


def handle(action, p, server):
    if action != "generate_damage":
        raise ValueError("Unknown damage action: " + action)
    kind = p.get("damage_type") or p.get("type") or p.get("kind")
    if not kind:
        raise ValueError("damage_type is required")
    plan = plan_damage(kind, p.get("parameters"), p.get("region"), p.get("mask"), p.get("anchor"))
    if p.get("execute") is not True:
        return plan
    if not p.get("uid"):
        raise ValueError("uid of target layer is required for execute")
    if any(p.get(key) for key in ("region","mask","anchor")):
        raise ValueError("Apply the region separately first. External mask/anchor inputs are unsupported.")
    from . import masks
    return masks.apply_chain_to_node(__import__(__package__ + ".authoring", fromlist=["_lookup"])._lookup(
        __import__(__package__ + ".effects", fromlist=["layers"]).layers(
            __import__(__package__ + ".authoring", fromlist=["_stack"])._stack(p)), p["uid"]),
        plan["steps"], "mask")
