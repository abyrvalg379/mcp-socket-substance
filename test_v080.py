# -*- coding: utf-8 -*-
"""Offline/mock tests for v0.8.0 features. No Painter process or GUI is required."""
import json
import os
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp_socket_substance import (commands, substance_mcp as rpc, common, regions, material_graph,
                                  materials, procedural, noise, stencil, texture_processing as tp,
                                  image_metrics as im, channel_packing as cp, damage, sbsar,
                                  resource_catalog, review, export_pipeline as ep, export_batch as eb,
                                  operations, operation_queue as oq, cache, diagnostics, ui_models, server)

V080_TOOLS = [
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
]


class RegistrationV080(unittest.TestCase):
    def test_tools_schemas_versions(self):
        tools = {t["name"]: t for t in rpc._tool_definitions()}
        self.assertEqual(len(tools), 125)
        self.assertEqual(len(tools), len(set(tools)))
        for name in V080_TOOLS:
            self.assertIn(name, tools)
        for name, t in tools.items():
            schema = t["inputSchema"]
            self.assertEqual(schema["type"], "object", name)
            self.assertIsInstance(schema["properties"], dict, name)
            for req in schema.get("required", []):
                self.assertIn(req, schema["properties"], name)
            json.dumps(schema)
        self.assertEqual(server.VERSION, "0.8.0")
        self.assertEqual(build_release_version(), "0.8.0")

    def test_old_contracts_and_replay(self):
        tools = {t["name"]: t for t in rpc._tool_definitions()}
        self.assertEqual(tools["execute_substance_code"]["inputSchema"]["required"], ["code"])
        self.assertEqual(tools["create_fill_layer"]["inputSchema"]["required"], ["name", "channels"])
        self.assertEqual(tools["batch_edit"]["inputSchema"]["required"], ["steps"])
        self.assertIn("build_material", server._REPLAY_READONLY)
        self.assertIn("export_texture_sets", server._REPLAY_READONLY)
        self.assertFalse(server._writing({"type": "generate_stencil", "params": {"execute": False}}))
        self.assertTrue(server._writing({"type": "generate_stencil", "params": {"execute": True}}))

    def test_libraries_and_utf8(self):
        lib = materials.library()
        self.assertGreaterEqual(len(lib), 25)
        self.assertIn("wwii_german_painted_armor", lib)
        data = json.loads((common.PACKAGE_DIR / "recipes.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(data["recipes"]), 80)
        self.assertIn("tank_track_polish", data["recipes"])
        self.assertIn("military_paint", data)
        presets = common.load_json_file("mask_presets.json")["presets"]
        self.assertGreaterEqual(len(presets) + 13, 30)
        self.assertIn("gravity_dust", presets)
        gens = common.load_json_file("generator_presets.json")["generators"]
        self.assertGreaterEqual(len(gens), 10)
        profiles = ep.profiles()
        self.assertGreaterEqual(len(profiles), 12)
        self.assertIn("gltf_2", profiles)
        self.assertIn("openpbr", profiles)
        self.assertTrue(all("description" in v for v in data["recipes"].values()))


def build_release_version():
    import build_release
    return build_release.version()


class RegionsTests(unittest.TestCase):
    def avail(self):
        return {"meshes": ["bolt_1", "bolt_2", "bolt_hidden", "nut_1", "washer_1", "hull_armor"],
                "udims": [1001, 1002]}

    def test_include_exclude_glob(self):
        r = regions.resolve({"name": "Fasteners", "include_meshes": ["bolt_*", "nut_*", "washer_*"],
                             "exclude_meshes": ["bolt_hidden*"], "udims": [1001, 1002],
                             "selection_mode": "intersection"}, self.avail())
        self.assertEqual(r["matched_meshes"], ["bolt_1", "bolt_2", "nut_1", "washer_1"])
        self.assertEqual(r["matched_udims"], [1001, 1002])
        self.assertFalse(r["empty"])
        self.assertTrue(r["combined_constraints"])

    def test_empty_and_udim(self):
        r = regions.resolve({"name": "None", "include_meshes": ["tank_*"]}, self.avail())
        self.assertTrue(r["empty"])
        self.assertEqual(r["unmatched_include_meshes"], ["tank_*"])
        r2 = regions.resolve({"name": "UDIM", "include_meshes": [], "udims": [1002, 9999]}, self.avail())
        self.assertEqual(r2["matched_udims"], [1002])
        self.assertEqual(r2["unmatched_udims"], [9999])

    def test_operations_and_invert(self):
        a = {"include_meshes": ["bolt_*"]}
        b = {"include_meshes": ["*_1"]}
        u = regions.resolve({"name": "u", "regions": [a, b], "operation": "UNION"}, self.avail())
        self.assertEqual(set(u["matched_meshes"]), {"bolt_1", "bolt_2", "bolt_hidden", "nut_1", "washer_1"})
        i = regions.resolve({"name": "i", "regions": [a, b], "operation": "INTERSECTION"}, self.avail())
        self.assertEqual(i["matched_meshes"], ["bolt_1"])
        s = regions.resolve({"name": "s", "regions": [a, b], "operation": "SUBTRACT"}, self.avail())
        self.assertEqual(s["matched_meshes"], ["bolt_2", "bolt_hidden"])
        inv = regions.resolve({"name": "inv", "include_meshes": ["bolt_*"], "invert": True}, self.avail())
        self.assertNotIn("bolt_1", inv["matched_meshes"])
        self.assertIn("hull_armor", inv["matched_meshes"])

    def test_manage_regions_and_empty_apply(self):
        regions.handle("manage_regions", {"action": "save", "region": {"name": "Hull", "include_meshes": ["hull*"]}}, None)
        listed = regions.handle("manage_regions", {"action": "list"}, None)
        self.assertTrue(any(x["name"] == "Hull" for x in listed["items"]))
        self.assertEqual(regions.handle("manage_regions", {"action": "delete", "region_name": "Hull"}, None)["deleted"], True)
        # apply_region_mask uses live available; missing Painter raises, not silently applies
        with self.assertRaises(Exception):
            regions.handle("apply_region_mask", {"region": {"include_meshes": ["none*"]}, "uid": "1", "execute": True}, None)


class MaterialGraphTests(unittest.TestCase):
    def test_all_templates_graph_and_plan(self):
        for tid, tpl in materials.library().items():
            g = material_graph.build_graph(tpl)
            self.assertTrue(g["valid"], tid)
            self.assertEqual(g["cycles"], [], tid)
            plan = materials.material_plan(tid, "Test")
            self.assertGreaterEqual(len(plan["layers"]), 5, tid)
            self.assertTrue(plan["deterministic"])
        # inline cycle detection
        bad = material_graph.build_graph({"id": "bad", "name": "bad", "layers": [
            {"name": "A", "component": "x", "depends_on": ["B"]},
            {"name": "B", "component": "y", "depends_on": ["A"]}]})
        self.assertFalse(bad["valid"])
        self.assertTrue(bad["cycles"])

    def test_new_parameters_and_determinism(self):
        base = {"seed": 1943}
        a = materials.material_plan("wwii_german_painted_armor", "M", base)
        b = materials.material_plan("wwii_german_painted_armor", "M", base)
        self.assertEqual(a, b)
        low = materials.material_plan("wwii_german_painted_armor", "M", {"paint_damage": 0.1, "exposed_metal": 0.1, "rust_color": [0.2,0.1,0.05]})
        high = materials.material_plan("wwii_german_painted_armor", "M", {"paint_damage": 0.9, "exposed_metal": 0.9, "rust_color": [0.8,0.3,0.1]})
        lm = {l["name"]: l for l in low["layers"]}; hm = {l["name"]: l for l in high["layers"]}
        self.assertGreater(hm["Old Chips"]["opacity"], lm["Old Chips"]["opacity"])
        self.assertGreater(hm["Fresh Chips"]["opacity"], lm["Fresh Chips"]["opacity"])
        self.assertNotEqual(hm["Rust"]["color"] if "Rust" in hm else hm["Old Chips"]["color"], lm["Old Chips"]["color"])
        c = materials.material_plan("wwii_german_painted_armor", "M", {"seed": 1944})
        self.assertNotEqual(a["layers"], c["layers"])
        q0 = materials.material_plan("wwii_german_painted_armor", "M", {"quality": 0.0})
        q1 = materials.material_plan("wwii_german_painted_armor", "M", {"quality": 1.0})
        self.assertLess(len(q0["layers"]), len(q1["layers"]))
        with self.assertRaises(ValueError):
            materials.material_plan("wwii_german_painted_armor", "M", {"paint_damage": 1.5})


class ProceduralTests(unittest.TestCase):
    def test_determinism_range_cache(self):
        cache.invalidate("proc:")
        a = procedural.generate("value_noise", {"resolution": 128, "seed": 7})
        b = procedural.generate("value_noise", {"resolution": 128, "seed": 7}, use_cache=False)
        c = procedural.generate("value_noise", {"resolution": 128, "seed": 8}, use_cache=False)
        self.assertEqual(a["values"], b["values"])
        self.assertNotEqual(a["values"], c["values"])
        self.assertTrue(a["stats"]["finite"])
        self.assertGreaterEqual(a["stats"]["min"], 0.0)
        self.assertLessEqual(a["stats"]["max"], 1.0)
        self.assertGreater(a["stats"]["std"], 0.0)
        self.assertEqual(len(a["values"]), 128 * 128)
        # cache hit
        d = procedural.generate("value_noise", {"resolution": 128, "seed": 7})
        self.assertTrue(d["cached"])
        self.assertEqual(len(noise.GENERATORS), 20)
        for name in noise.GENERATORS:
            vals = noise.generate_values(name, 16, 16, {"seed": 3, "frequency": 3})
            self.assertEqual(len(vals), 256, name)
            self.assertTrue(all(0.0 <= v <= 1.0 for v in vals), name)
        with self.assertRaises(ValueError):
            procedural.generate("no_such_generator", {"resolution": 128})
        with self.assertRaises(ValueError):
            procedural.generate("value_noise", {"resolution": 100})

    def test_tileable_boundary(self):
        vals = noise.generate_values("value_noise", 32, 32, {"seed": 11, "frequency": 4})
        # integer periodic grid: left/right edge columns should be close (tiling)
        edge_diff = sum(abs(vals[y * 32] - vals[y * 32 + 31]) for y in range(32)) / 32.0
        self.assertLess(edge_diff, 0.35)

    def test_procedural_file_and_16bit(self):
        with tempfile.TemporaryDirectory(prefix="mcp_proc_") as td:
            res = procedural.handle("generate_procedural_texture", {"generator": "fbm", "resolution": 128, "bit_depth": 16,
                                                                    "seed": 5, "directory": td, "execute": True}, None)
            fp = Path(res["filepath"])
            head = fp.read_bytes()[:33]
            self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
            w, h, depth = struct.unpack(">IIB", head[16:25])
            self.assertEqual((w, h, depth), (128, 128, 16))
            with self.assertRaises(FileExistsError):
                procedural.handle("generate_procedural_texture", {"generator": "fbm", "resolution": 128, "directory": td, "execute": True}, None)


class StencilDamageTests(unittest.TestCase):
    def test_stencil_cyrillic_deterministic(self):
        a = stencil.render({"text": "Т-34\n217", "font_size": 3, "seed": 5, "stencil_bridges": True, "damage": 0.1})
        b = stencil.render({"text": "Т-34\n217", "font_size": 3, "seed": 5, "stencil_bridges": True, "damage": 0.1})
        c = stencil.render({"text": "ABC", "font_size": 3, "seed": 5})
        self.assertEqual(a["rgba"], b["rgba"])
        self.assertNotEqual(a["mask"], c["mask"])
        self.assertGreater(a["glyphs"], 0)
        self.assertTrue(any(a["mask"]))
        with tempfile.TemporaryDirectory(prefix="mcp_stencil_") as td:
            res = stencil.handle("generate_stencil", {"text": "Боец 12", "output_dir": td, "name": "mark", "execute": True}, None)
            self.assertTrue(Path(res["filepath"]).is_file())
            self.assertTrue(Path(res["mask_path"]).is_file())
            with self.assertRaises(FileExistsError):
                stencil.handle("generate_stencil", {"text": "x", "output_dir": td, "name": "mark", "execute": True}, None)

    def test_damage_presets(self):
        self.assertGreaterEqual(len(damage.DAMAGE_TYPES), 25)
        for kind in damage.DAMAGE_TYPES:
            plan = damage.plan_damage(kind, {"intensity": 0.5, "seed": 1})
            self.assertFalse(plan["geometry_modified"])
            self.assertTrue(plan["steps"])
        weak = damage.plan_damage("deep_scratches", {"intensity": 0.2, "density": 0.2})
        strong = damage.plan_damage("deep_scratches", {"intensity": 0.9, "density": 0.9})
        self.assertNotEqual(weak["steps"], strong["steps"])
        with self.assertRaises(ValueError):
            damage.plan_damage("not_a_damage")


class ImageProcessingTests(unittest.TestCase):
    def test_height_normal_properties(self):
        flat = [0.5] * 16
        n = tp.height_to_normal(flat, 4, 4, 2.0)
        for i in range(0, len(n), 3):
            self.assertEqual((n[i], n[i+1]), (128, 128))
            self.assertEqual(n[i+2], 255)
        grad = [x / 7.0 for y in range(4) for x in range(8)]
        n2 = tp.height_to_normal(grad, 8, 4, 1.0, "central", "OpenGL", False)
        # x-increasing height tilts normal toward -X
        self.assertLess(n2[0], 128)
        # vector length near 1
        x = n2[0] / 127.5 - 1.0; y2 = n2[1] / 127.5 - 1.0; z = n2[2] / 127.5 - 1.0
        self.assertAlmostEqual((x*x + y2*y2 + z*z) ** 0.5, 1.0, places=2)
        dx = tp.height_to_normal(grad, 8, 4, 1.0, "central", "DirectX")
        twice = tp.convert_normal_convention(tp.convert_normal_convention(n2, 8, 4, "DirectX"), 8, 4, "OpenGL")
        self.assertEqual(n2, twice)
        self.assertNotEqual(n2, dx)
        norm = tp.normalize_height([0.2, 0.4, 0.8])
        self.assertAlmostEqual(min(norm), 0.0); self.assertAlmostEqual(max(norm), 1.0)
        merged = tp.merge_heights([[0.1, 0.2], [0.3, 0.4]], [1, 1], "add")
        self.assertAlmostEqual(merged[0], 0.2)

    def test_channel_packing(self):
        img = im.ia.ImageData(2, 1, bytes([10, 20, 30, 40, 50, 60]), None, "test")
        with tempfile.TemporaryDirectory(prefix="mcp_pack_") as td:
            for name, data in (("ao.png", bytes([255 // 1, 0, 0] * 2)),):
                pass
            # write source images via png_utils
            from mcp_socket_substance import png_utils as png
            p1 = str(Path(td) / "ao.png"); png.write_png(p1, 2, 1, bytes([100, 100, 100, 200, 200, 200]))
            p2 = str(Path(td) / "r.png"); png.write_png(p2, 2, 1, bytes([50, 50, 50, 150, 150, 150]))
            p3 = str(Path(td) / "m.png"); png.write_png(p3, 2, 1, bytes([0, 0, 0, 255, 255, 255]))
            out = cp.handle("pack_texture_channels", {"profile": "ORM", "maps": {"AO": p1, "Roughness": p2, "Metallic": p3},
                                                      "directory": td, "execute": True}, None)
            data = Path(out["filepath"]).read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            img2 = im.ia.load_image(out["filepath"])
            self.assertEqual(img2.pixels[:6], bytes([100, 50, 0, 200, 150, 255]))
            custom = cp.pack_channels({"R": {"source": "R", "invert": True}, "G": {"constant": 0.5}, "B": {"source": "M"}},
                                      {"R": p3, "M": p2}, 2, 1)
            self.assertEqual(custom["pixels"][:3], bytes([255, 128, 50]))
            with self.assertRaises(FileExistsError):
                cp.handle("pack_texture_channels", {"profile": "ORM", "maps": {"AO": p1, "Roughness": p2, "Metallic": p3},
                                                    "directory": td, "execute": True}, None)

    def test_metrics_ssim_psnr_seam(self):
        from mcp_socket_substance import png_utils as png
        with tempfile.TemporaryDirectory(prefix="mcp_metrics_") as td:
            p1 = str(Path(td) / "a.png")
            p2 = str(Path(td) / "b.png")
            png.write_png(p1, 8, 8, bytes([x * 4 % 256 for x in range(8 * 8 * 3)]))
            png.write_png(p2, 8, 8, bytes([x * 4 % 256 for x in range(8 * 8 * 3)]))
            same = im.compare_paths(p1, p2, {"max_dim": 64})
            self.assertAlmostEqual(same["mae"], 0.0)
            self.assertEqual(same["psnr"], None)
            self.assertAlmostEqual(same["ssim"], 1.0, places=3)
            self.assertEqual(same["palette_similarity"], 1.0)
            p3 = str(Path(td) / "c.png")
            png.write_png(p3, 8, 8, bytes([255 - (x * 4 % 256) for x in range(8 * 8 * 3)]))
            diff = im.compare_paths(p1, p3, {"diff_path": str(Path(td) / "diff.png")})
            self.assertGreater(diff["mae"], 0)
            self.assertGreater(diff["mse"], 0)
            self.assertTrue(Path(diff["diff_path"]).is_file())
            with self.assertRaises(FileExistsError):
                im.compare_paths(p1, p3, {"diff_path": str(Path(td) / "diff.png")})
            tm = im.handle("analyze_texture_maps", {"path": p1}, None)
            self.assertIn("seam_discontinuity", tm)
            self.assertIn("uniformity", tm)


class ExportOperationsTests(unittest.TestCase):
    def test_export_profiles_package_validation(self):
        rows = ep.list_profiles({"limit": 100})
        self.assertEqual(rows["total"], 14)
        with tempfile.TemporaryDirectory(prefix="mcp_exp_") as td:
            plan = ep.plan_export({"profile": "openpbr", "directory": td, "resolution": 512, "format": "PNG", "bit_depth": 8, "texture_sets": ["a", "b"]})
            self.assertEqual(plan["status"], "preview")
            self.assertTrue(len(plan["files"]) > 0)
            from mcp_socket_substance import png_utils as png
            f = Path(td) / "a.png"
            png.write_png(str(f), 512, 512, bytes([0] * (512 * 512 * 3)))
            manifest = {"format": "mcp-socket-substance/export-manifest", "directory": td, "resolution": 512,
                        "files": [{"file": str(f)}]}
            val = eb.validate_package({"manifest": manifest})
            self.assertTrue(val["complete"], val["errors"])
            self.assertEqual(val["files"][0]["width"], 512)
            missing = {"format": "mcp-socket-substance/export-manifest", "directory": td,
                       "files": [{"file": str(Path(td) / "missing.png")}]}
            self.assertFalse(eb.validate_package({"manifest": missing})["complete"])
            # isolated individual layer path is explicit unsupported when execute requested (live stack inaccessible -> raises before)
            with self.assertRaises(Exception):
                eb.export_isolated_layer(None, {"uid": "1", "directory": td, "execute": True})

    def test_operation_queue_lifecycle_and_cancel(self):
        q = operations.OperationQueue()
        op = q.start("procedural_texture", {"generator": "value_noise", "resolution": 128, "seed": 2}, client_id="owner")
        deadline = time.time() + 15
        while op.status in ("QUEUED", "PREPARING", "RUNNING") and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(op.status, "COMPLETED")
        self.assertEqual(op.progress, 100.0)
        self.assertIn("stats", op.result)
        self.assertEqual(op.to_dict("full")["operation_id"], op.operation_id)
        with self.assertRaises(PermissionError):
            q.cancel(op.operation_id, "other")
        self.assertFalse(q.cancel(op.operation_id, "owner")[1])
        with self.assertRaises(ValueError):
            q.start("no_such_type", {})
        self.assertGreaterEqual(q.list()["total"], 1)
        self.assertEqual(q.cleanup(0), 1)
        slow = q.start("procedural_texture", {"generator": "fbm", "resolution": 512, "seed": 1}, client_id="o")
        q.cancel(slow.operation_id, "o")
        deadline = time.time() + 15
        while slow.status in ("QUEUED", "PREPARING", "RUNNING", "CANCELLING") and time.time() < deadline:
            time.sleep(0.05)
        self.assertIn(slow.status, ("CANCELLED", "COMPLETED"))
        q.stop_all()

    def test_cache_and_ui_models_no_gui(self):
        cache.invalidate()
        cache.put("k", {"a": 1}, ttl_seconds=60, size_bytes=10)
        self.assertEqual(cache.get("k"), {"a": 1})
        cache.put("k2", "v", ttl_seconds=0.001, size_bytes=1)
        time.sleep(0.01)
        self.assertIsNone(cache.get("k2"))
        self.assertGreaterEqual(cache.invalidate("k"), 1)
        self.assertEqual(cache.stats()["entries"], 0)
        rows = diagnostics.material_rows("armor")
        self.assertTrue(rows)
        self.assertTrue(ui_models.MaterialsModel().refresh())
        # importing UI modules without Qt does not fail
        import mcp_socket_substance.ui as ui
        self.assertTrue(callable(ui.show_window))

    def test_damage_decal_sbsar_review_catalog(self):
        with tempfile.TemporaryDirectory(prefix="mcp_misc_") as td:
            p = str(Path(td) / "decal.png")
            from mcp_socket_substance import png_utils as png
            png.write_png(p, 4, 4, bytes([255, 255, 255, 255] * 16), "RGBA")
            plan = mcp_decal_plan({"name": "D1", "image": p})
            self.assertEqual(plan["status"], "preview")
            self.assertIn("coordinate_system", plan)
            with self.assertRaises(ValueError):
                mcp_decal_plan({"name": "bad", "image": str(Path(td) / "nope.png")})
            sbsar.manage_presets({"action": "save", "name": "P1", "parameters": {"x": 0.5}})
            self.assertIn("P1", sbsar.manage_presets({"action": "list"})["presets"])
            self.assertTrue(sbsar.manage_presets({"action": "compare", "a": "P1", "b": "P1"})["identical"])
            cat = resource_catalog.build_catalog({"query": "steel", "resources": [
                {"name": "Steel Painted", "url": "resource://x/steel", "shelf": "s", "type": "SUBSTANCE"},
                {"name": "Fabric", "url": "resource://x/fabric", "shelf": "s", "type": "SUBSTANCE"}]}, None)
            self.assertEqual(cat["total"], 1)
            series = review.view_series_plan({"standard_views": ["front", "back", "left", "right"]})
            self.assertEqual(series["count"], 4)
            ev = review.evaluate_images([{"path": p, "label": "one"}])
            self.assertIsNotNone(ev["best"])
            cp_res = review.manage_camera_presets({"action": "save", "name": "C1", "position": [0, 0, 1], "rotation": [0, 0, 0]})
            self.assertEqual(cp_res["saved"], "C1")


def mcp_decal_plan(spec):
    from mcp_socket_substance import decals
    return decals.plan_decal(spec)


class ReleaseTests(unittest.TestCase):
    def test_release_manifest_covers_new_files(self):
        import build_release
        files = build_release.release_files()
        for rel in files:
            self.assertTrue((Path(build_release.HERE) / rel).is_file(), rel)
        for name in ("regions.py", "procedural.py", "noise.py", "stencil.py", "decals.py", "operations.py",
                     "ui_panels.py", "v080.py", "mask_presets.json", "generator_presets.json", "region_presets.json"):
            self.assertIn("mcp_socket_substance/" + name, files)
        self.assertEqual(build_release.version(), "0.8.0")


if __name__ == "__main__":
    unittest.main()
