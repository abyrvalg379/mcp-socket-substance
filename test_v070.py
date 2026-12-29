# -*- coding: utf-8 -*-
"""Offline/mock tests for v0.7.0 additions. Live Painter behavior is not exercised here."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp_socket_substance import (commands, substance_mcp, common, masks, materials, presets,
                                  variants, image_analysis, visual_review, pbr_validation,
                                  optimization, export_pipeline, transactions, capabilities, server)

NEW_30 = [
    "build_procedural_mask", "inspect_mask_stack", "copy_mask_stack", "combine_masks",
    "build_effect_chain", "validate_dependencies", "list_materials", "inspect_material_template",
    "build_material", "update_material", "create_material_variants", "switch_material_variant",
    "export_material_json", "import_material_json", "validate_material_json", "capture_turntable",
    "capture_channels", "capture_detail", "analyze_image", "compare_images", "generate_visual_report",
    "validate_pbr", "analyze_project_cost", "inspect_resource_usage", "list_export_profiles",
    "plan_texture_export", "export_texture_profile", "export_layer_mask", "validate_export",
    "operation_preflight",
]
OLD_60 = ["ping_substance", "execute_substance_code", "get_scene_info", "get_hierarchy", "get_screenshot",
          "get_console_log", "clear_console_log", "list_instances", "replay_last_session", "get_session_log_path",
          "get_layer_info", "get_mesh_maps", "search_resources", "get_api_help", "diagnose_substance",
          "create_fill_layer", "add_generator", "set_layer_parameters", "apply_smart_material",
          "compare_before_after", "export_textures", "bake_mesh_maps", "set_blending_mode",
          "set_channel_opacity", "set_active_channels", "move_layer", "duplicate_layer", "create_group",
          "add_filter", "add_anchor_point", "bridge_capabilities", "query_layers", "inspect_effect",
          "audit_project", "anchor_dependencies", "get_view_state", "preview_resources", "list_recipes",
          "diff_checkpoint", "inspect_projection", "get_geometry", "edit_mask", "add_effect", "edit_effect",
          "move_effect", "link_anchor_point", "set_projection", "set_geometry_mask", "set_channel_source",
          "resource_io", "transfer_layer", "batch_edit", "checkpoint", "edit_session", "apply_recipe",
          "set_camera", "set_lighting", "set_view_mode", "capture_views", "compare_variants"]


class RegistrationTests(unittest.TestCase):
    def test_tools_and_schemas(self):
        tools = {t["name"]: t for t in substance_mcp._tool_definitions()}
        self.assertEqual(len(tools), 125)
        for name in OLD_60 + NEW_30:
            self.assertIn(name, tools)
        for name, t in tools.items():
            schema = t["inputSchema"]
            self.assertEqual(schema["type"], "object", name)
            self.assertIsInstance(schema.get("properties"), dict, name)
            for req in schema.get("required", []):
                self.assertIn(req, schema["properties"], name)
            if name in commands.EXTENDED:
                self.assertFalse(schema.get("additionalProperties", True), name)
            json.dumps(schema)

    def test_old_required_unchanged(self):
        tools = {t["name"]: t for t in substance_mcp._tool_definitions()}
        for name, reqs in (("execute_substance_code", ["code"]), ("create_fill_layer", ["name", "channels"]),
                           ("move_layer", ["uid", "target_uid", "side", "allow_mouse"]),
                           ("batch_edit", ["steps"]), ("capture_views", ["views"])):
            self.assertEqual(tools[name]["inputSchema"]["required"], reqs, name)

    def test_capabilities_offline_stub(self):
        class L:
            class BlendingMode:  # noqa: N801
                __members__ = {"Normal": 1, "Multiply": 2}
            class ProjectionMode:
                __members__ = {"UV": 1}
            class UVWrapMode:
                __members__ = {"Repeat": 1}
            insert_fill = staticmethod(lambda *a: None)
        class S:
            VERSION = "0.7.0"
            _MAIN_TIMER = object()
            def _sp(self):
                return type("SP", (), {"layerstack": L, "export": None})()
            def _app_version(self): return "12.1.0"
            def _project_is_open(self): return False
            def _readonly(self): return False
        res = capabilities.build(S(), {"limits": []})
        self.assertEqual(res["bridge_version"], "0.7.0")
        self.assertIn("Normal", res["blending_modes"])
        self.assertIn("build_material", res["supported_operations"]["new_tools"])
        self.assertIn("limitations", res)


class LibraryTests(unittest.TestCase):
    def test_recipes(self):
        data = json.loads((common.PACKAGE_DIR / "recipes.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(data["recipes"]), 40)
        required = ["raw_steel", "cast_iron", "brushed_aluminum", "polished_aluminum", "brass", "copper",
                    "blackened_steel", "galvanized_steel", "military_paint", "industrial_enamel", "primer",
                    "faded_paint", "chipped_paint", "layered_paint", "clear_coat", "edge_wear", "micro_scratches",
                    "deep_scratches", "metal_polish", "abrasion", "impact_marks", "paint_chipping", "contact_wear",
                    "surface_rust", "deep_rust", "rust_streaks", "oxidized_copper", "white_oxidation",
                    "rust_under_paint", "cavity_dirt", "surface_dust", "mud_splatter", "dried_mud", "oil_leaks",
                    "grease", "fingerprints", "rain_streaks", "soot", "exhaust_stains", "snow", "frost",
                    "salt_deposits", "moss", "wet_surface", "weld_discoloration", "grinding_marks",
                    "casting_texture", "rolled_steel", "machining_marks"]
        for rid in required:
            self.assertIn(rid, data["recipes"])
            r = data["recipes"][rid]
            for key in ("name", "description", "category", "parameters", "channels", "mesh_maps", "resources",
                        "constraints", "schema_version"):
                self.assertIn(key, r, rid)
        for legacy in ("rust", "rubber_aging"):
            self.assertIn(legacy, data)
        self.assertEqual(data["edge_wear"]["color"], [0.6784, 0.6078, 0.4941])

    def test_materials(self):
        lib = materials.library()
        self.assertGreaterEqual(len(lib), 25)
        names = {"WWII Painted Armor Steel", "Painted Industrial Steel", "Bare Weathered Steel", "Cast Iron",
                 "Brushed Aluminum", "Oxidized Brass", "Blackened Gunmetal", "Worn Rubber", "Weathered Wood",
                 "Industrial Painted Plastic"}
        self.assertTrue(names.issubset({m["name"] for m in lib.values()}))
        for tid in lib:
            plan = materials.material_plan(tid, "Test")
            self.assertGreaterEqual(len(plan["layers"]), 5, tid)
            self.assertIn("age", plan["parameters"])
            self.assertIn("seed", plan["parameters"])
        self.assertGreaterEqual(len(presets.preset_names()), 8)


class MaterialTests(unittest.TestCase):
    def test_determinism_and_parameters(self):
        a = materials.material_plan("wwii_painted_armor_steel", "M", {"seed": 1944}, ["paint", "fresh_chips"])
        b = materials.material_plan("wwii_painted_armor_steel", "M", {"seed": 1944}, ["paint", "fresh_chips"])
        self.assertEqual(a, b)
        c = materials.material_plan("wwii_painted_armor_steel", "M", {"seed": 1945}, ["paint", "fresh_chips"])
        self.assertNotEqual(a["layers"], c["layers"])
        low = materials.material_plan("wwii_painted_armor_steel", "M", {"wear": 0.1, "dirt": 0.1, "paint_color": [0.1, 0.2, 0.3]})
        high = materials.material_plan("wwii_painted_armor_steel", "M", {"wear": 0.9, "dirt": 0.9, "paint_color": [0.9, 0.2, 0.3]})
        la = {l["name"]: l for l in low["layers"]}
        ha = {l["name"]: l for l in high["layers"]}
        self.assertNotEqual(la["Base Paint"]["color"], ha["Base Paint"]["color"])
        self.assertGreater(ha["Fresh Paint Chips"]["opacity"], la["Fresh Paint Chips"]["opacity"])
        self.assertGreater(ha["Accumulated Dirt"]["opacity"], la["Accumulated Dirt"]["opacity"])
        qlow = materials.material_plan("wwii_painted_armor_steel", "M", {"quality": 0.0})
        qhigh = materials.material_plan("wwii_painted_armor_steel", "M", {"quality": 1.0})
        self.assertLess(len(qlow["layers"]), len(qhigh["layers"]))
        for bad in ({"unknown": 1}, {"wear": 2}, {"seed": -1}, {"paint_color": [0, 0]}):
            with self.assertRaises(ValueError):
                materials.material_plan("wwii_painted_armor_steel", "M", bad)

    def test_missing_resources_preflight(self):
        class Stack:
            def material(self):
                return type("TS", (), {"name": lambda self: "body"})()
            def all_channels(self):
                return [type("C", (), {"name": "BaseColor"})()]
        class Srv:
            def _maps(self, p):
                return {"body": {"AmbientOcclusion": None, "Curvature": None}}
        plan = materials.material_plan("wwii_painted_armor_steel", "M")
        with patch.object(materials, "_check_resource", return_value=False):
            pre = materials.preflight_live(Srv(), Stack(), plan)
        self.assertFalse(pre["ok"])
        self.assertTrue(pre["missing_resources"])
        self.assertIn("BaseMetalness", pre["missing_channels"])


class MaskTests(unittest.TestCase):
    def test_presets_and_params(self):
        for preset in masks.PRESET_ALIASES:
            chain = masks.preset_chain(preset, {"intensity": 0.5, "invert": True})
            report = masks.dependency_report(chain)
            self.assertTrue(report["valid"], preset)
            self.assertTrue(any(s["type"] in ("generator", "smart_mask") or s.get("mesh_map")=="Thickness" for s in chain))
        for bad in ({"unknown": 1}, {"intensity": 2}, {"seed": True}, {"invert": "yes"}):
            with self.assertRaises(ValueError):
                masks.validate_params(bad)

    def test_cycles_and_types(self):
        with self.assertRaises(ValueError):
            masks.validate_chain([{"id": "a", "type": "levels", "inputs": ["b"]},
                                  {"id": "b", "type": "blur", "inputs": ["a"]}])
        with self.assertRaises(ValueError):
            masks.validate_chain([{"id": "a", "type": "eval"}])
        with self.assertRaises(ValueError):
            masks.validate_chain([{"id": "a", "type": "blur", "blend": "Bogus"}])
        report = masks.dependency_report([{"id": "a", "type": "anchor_point", "name": "A"},
                                          {"id": "b", "type": "levels", "inputs": ["a", "missing"]}])
        self.assertFalse(report["valid"])
        self.assertEqual(report["anchors"], ["a"])


class VariantTests(unittest.TestCase):
    def test_json_validate_and_export(self):
        with tempfile.TemporaryDirectory(prefix="тест v070 ") as td:
            path = Path(td) / "материал.json"
            doc = variants.export_material_json(None, {"template": "cast_iron", "name": "Чугун", "path": str(path)})
            self.assertTrue(path.is_file())
            self.assertEqual(doc["format_version"], "1.0")
            self.assertTrue(doc["uid_independent"])
            loaded = variants.handle("validate_material_json", {"path": str(path)}, None)
            self.assertTrue(loaded["valid"])
            with self.assertRaises(FileExistsError):
                variants.export_material_json(None, {"template": "cast_iron", "path": str(path)})
            plan = variants.import_material_json(None, {"path": str(path), "execute": False})
            self.assertEqual(plan["status"], "preview")
            self.assertTrue(plan["reconstruction"])
            bad = Path(td) / "bad.json"
            bad.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                variants.handle("validate_material_json", {"path": str(bad)}, None)
            unsafe = dict(json.loads(path.read_text(encoding="utf-8")), python="print(1)")
            res = variants.handle("validate_material_json", {"document": unsafe}, None)
            self.assertFalse(res["valid"])

    def test_variants_preview(self):
        res = variants.create_variants(None, {"template": "blackened_gunmetal"})
        self.assertEqual(res["status"], "preview")
        self.assertEqual([v["key"] for v in res["variants"]], ["A", "B", "C"])
        series = variants.create_variants(None, {"template": "blackened_gunmetal", "parameter": "wear",
                                                 "start": 0.2, "end": 0.8, "count": 4})
        self.assertEqual([v["plan"]["parameters"]["wear"] for v in series["variants"]], [0.2, 0.4, 0.6, 0.8])


class ImageTests(unittest.TestCase):
    def test_analysis_compare_and_protection(self):
        with tempfile.TemporaryDirectory(prefix="тест изображений ") as td:
            d = Path(td)
            g = image_analysis.make_test_png(str(d / "gradient.png"), 32, 16, "gradient")
            c = image_analysis.make_test_png(str(d / "checker.png"), 32, 16, "checker")
            w = image_analysis.make_test_png(str(d / "white.png"), 16, 16, "white")
            b = image_analysis.make_test_png(str(d / "black.png"), 16, 16, "black")
            a = image_analysis.analyze_image(g)
            self.assertEqual(a["dimensions"], [32, 16])
            self.assertEqual(a["analyzed_dimensions"], [32, 16])
            self.assertGreater(a["contrast_std"], 1)
            self.assertEqual(image_analysis.analyze_image(w)["overexposed_percent"], 100.0)
            self.assertEqual(image_analysis.analyze_image(b)["crushed_shadows_percent"], 100.0)
            crop = image_analysis.analyze_image(g, {"region": {"x": 0, "y": 0, "width": 0.5, "height": 0.5}, "max_dim": 10})
            self.assertEqual(crop["region"]["width"], 16)
            self.assertLessEqual(max(crop["analyzed_dimensions"]), 10)
            cmp = image_analysis.compare_images(g, c, {"diff_path": str(d / "diff.png"), "threshold": 10})
            self.assertGreater(cmp["changed_percent"], 50)
            self.assertTrue(Path(cmp["diff_map"]).is_file())
            with self.assertRaises(FileExistsError):
                image_analysis.compare_images(g, c, {"diff_path": str(d / "diff.png")})
            same = image_analysis.compare_images(g, g)
            self.assertTrue(same["identical"])
            rep = visual_review.visual_report({"images": [g, c], "report_path": str(d / "report.json")})
            self.assertTrue(Path(rep["report_path"]).is_file())
            self.assertEqual(len(rep["images"]), 2)


class ValidationOptimizationTests(unittest.TestCase):
    def snapshot(self):
        return {"project_open": True, "texture_sets": [{
            "name": "body", "resolution": [1000, 1000],
            "mesh_maps": {"AmbientOcclusion": None, "Curvature": "res"},
            "stacks": [{"name": "Stack", "channels": [{"name": "BaseColor"}, {"name": "Roughness"}, {"name": "Metallic"}],
                        "references": {"anchors": [{"name": "A"}, {"name": "A"}], "unresolved": ["u1"], "links": []},
                        "nodes": [
                            {"uid": "1", "name": "Empty", "type": "GroupLayer", "children": []},
                            {"uid": "2", "name": "Paint", "type": "FillLayer", "visible": True,
                             "active_channels": ["BaseColor"], "has_mask": True,
                             "colors": {"BaseColor": [1.2, 0.5, 0.2], "SpecularRoughness": 0.99, "BaseMetalness": 0.99},
                             "controls": {"BaseColor": ["Normal", 0]},
                             "procedural": {"BaseColor": {"resource": "res://rust"}},
                             "mask_effects": [{"uid": "9", "name": "Dirt Generator", "type": "Generator", "visible": False}],
                             "effects": [], "children": []}]}]}]}

    def test_pbr_findings_shape(self):
        res = pbr_validation.validate_snapshot(self.snapshot(), {"limit": 100})
        self.assertGreater(res["counts"]["ERROR"], 0)
        codes = {f["code"] for f in res["findings"]}
        for expected in ("EMPTY_GROUP", "CHANNEL_VALUE_RANGE", "EXTREME_ROUGHNESS", "SUSPICIOUS_METALLIC",
                         "ZERO_OPACITY", "UNRESOLVED_ANCHOR", "DUPLICATE_ANCHOR_NAME", "UNUSED_CHANNEL"):
            self.assertIn(expected, codes)
        for f in res["findings"]:
            for key in ("code", "severity", "message", "uid", "layer_path", "channel", "evidence", "recommendation"):
                self.assertIn(key, f)
            self.assertIn(f["severity"], ("ERROR", "WARNING", "INFO"))
            self.assertIn(f["certainty"], ("confirmed", "heuristic"))

    def test_optimization(self):
        res = optimization.analyze_snapshot(self.snapshot())
        self.assertTrue(res["heuristic"])
        self.assertEqual(res["totals"]["layers"], 2)
        self.assertEqual(res["totals"]["empty_groups"], 1)
        self.assertTrue(res["stacks"][0]["recommendations"])
        usage = optimization.resource_usage(self.snapshot())
        self.assertEqual(usage["total_resources"], 1)


class ExportTests(unittest.TestCase):
    def test_profiles_plan_validate(self):
        rows = export_pipeline.list_profiles({"detail": "normal"})
        self.assertEqual(rows["total"], 14)
        with tempfile.TemporaryDirectory(prefix="экспорт ") as td:
            p = {"profile": "blender_principled", "directory": td, "resolution": 512, "format": "PNG",
                 "bit_depth": 8, "texture_sets": ["body"]}
            plan = export_pipeline.plan_export(p)
            self.assertEqual(plan["status"], "preview")
            self.assertTrue(plan["files"])
            with self.assertRaises(ValueError):
                export_pipeline.plan_export(dict(p, profile="unreal_engine", normal_convention="Bogus"))
            with self.assertRaises(ValueError):
                export_pipeline.plan_export(dict(p, format="TGA", bit_depth=16))
            with self.assertRaises(ValueError):
                export_pipeline.plan_export(dict(p, directory="relative"))
            f = Path(plan["files"][0]["file"])
            f.write_bytes(b"abc")
            with self.assertRaises(FileExistsError):
                export_pipeline.plan_export(p)
            plan2 = export_pipeline.plan_export(dict(p, overwrite=True))
            man = plan2["manifest"]
            man["files"] = [{"file": str(f)}]
            val = export_pipeline.validate_export({"manifest": man, "directory": td})
            self.assertTrue(val["complete"])
            missing = copy.deepcopy(man); missing["files"].append({"file": str(Path(td) / "missing.png")})
            self.assertFalse(export_pipeline.validate_export({"manifest": missing})["complete"])


class TransactionTests(unittest.TestCase):
    def test_preflight_and_batch_partial(self):
        pre = transactions.preflight(None, {"tool": "set_camera", "arguments": {"fov": 60}})
        self.assertTrue(pre["valid"])
        bad = transactions.preflight(None, {"tool": "create_fill_layer", "arguments": {}})
        self.assertFalse(bad["valid"])
        pre2 = transactions.preflight(None, {"steps": [{"tool": "set_camera", "arguments": {"zoom": 1.2}},
                                                       {"tool": "no_such_tool", "arguments": {}}]})
        self.assertFalse(pre2["valid"])
        p = {"steps": [{"tool": "set_layer_parameters", "arguments": {"uid": "1", "opacity": 0.5}},
                       {"tool": "set_layer_parameters", "arguments": {"uid": "2", "opacity": 0.5}}], "execute": True}
        calls = {"n": 0}
        def author(tool, args):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("boom")
            return {"uid": args["uid"]}
        res = transactions.run_batch(p, None, author)
        self.assertEqual(res["status"], "partial")
        self.assertEqual(res["failed_index"], 1)
        self.assertFalse(res["rollback_available"])
        for key in ("created", "modified", "skipped", "warnings", "errors", "checkpoint"):
            self.assertIn(key, res)

    def test_readonly_policy(self):
        saved = server._readonly
        server._readonly = lambda: True
        try:
            with self.assertRaises(PermissionError):
                server._guard(dict(type="build_material", token="", client_id="x", params={"execute": True}))
            server._guard(dict(type="build_material", token="", client_id="x", params={"execute": False}))
            server._guard(dict(type="list_materials", token=""))
        finally:
            server._readonly = saved


class ReleaseCompletenessTests(unittest.TestCase):
    def test_release_files_exist_and_cover_modules(self):
        import build_release
        files = build_release.release_files()
        for rel in files:
            self.assertTrue((Path(build_release.HERE) / rel).is_file(), rel)
        for mod in ("common.py", "masks.py", "materials.py", "material_library.json", "variants.py",
                    "presets.py", "visual_review.py", "image_analysis.py", "pbr_validation.py",
                    "optimization.py", "export_pipeline.py", "export_profiles.json", "transactions.py",
                    "capabilities.py", "advanced.py"):
            self.assertIn("mcp_socket_substance/" + mod, files)
        self.assertEqual(build_release.version(), "0.8.0")


if __name__ == "__main__":
    unittest.main()
