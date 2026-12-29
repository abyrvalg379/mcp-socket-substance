"""Release regressions for Painter 12.1 and the pure Python generator library."""
import math
import unittest
from mcp_socket_substance import noise, regions, stencil, material_graph, server, channel_packing, masks


class Regression(unittest.TestCase):
    def test_tile_only(self):
        r=regions.resolve({"udims":[1002]},dict(meshes=["A"],udims=[1001,1002]))
        self.assertEqual((r["matched_meshes"],r["matched_udims"]),([],[1002]))

    def test_missing_tile_does_not_select_everything(self):
        self.assertTrue(regions.resolve({"udims":[1002]},dict(meshes=["A"],udims=[]))["empty"])

    def test_unknown_region(self):
        with self.assertRaises(ValueError):
            regions.check_target({"id_color":[1,0,0]},"A")

    def test_wrong_set(self):
        with self.assertRaises(ValueError):
            regions.check_target({"texture_set":"X","include_meshes":["*"]},"A")

    def test_clear_history_is_write(self):
        self.assertTrue(server._writing(dict(type="list_operations",params=dict(cleanup_completed=True))))

    def test_coverage_black_stencil(self):
        r=stencil.render(dict(text="217",font_size=83,width=256,height=128,color=[0,0,0]))
        self.assertEqual(r["mask"],r["rgba"][3::4])
        self.assertGreater(sum(r["mask"]),0)
        self.assertLessEqual(r["params"]["font_size"],12)

    def test_gray16(self):
        packed=channel_packing.pack_channels({"R":{"constant":0.5}},{},2,1,"GRAY",16)
        self.assertEqual(packed["pixels"],bytes([128,0,128,0]))

    def test_armor_links(self):
        links=material_graph.inspect_dependencies({"template":"wwii_us_olive_drab_steel"},None)["mask_links"]
        self.assertIn({"source":"exposed_metal","target":"rust"},links)

    def test_mask_resource_types(self):
        for name in masks.list_presets():
            for step in masks.preset_chain(name):
                if str(step.get("resource")).startswith("grunge_"):
                    self.assertEqual(step["type"],"fill",name)


def generator_test(name):
    def check(self):
        def sample(seed):
            return noise.generate_values(name,48,32,dict(seed=seed))
        a=sample(352)
        self.assertEqual(len(a),48*32)
        self.assertTrue(all(math.isfinite(x) and 0<=x<=1 for x in a))
        self.assertGreater(max(a)-min(a),0)
        self.assertEqual(a,sample(352))
        self.assertNotEqual(a,sample(356))
    return check


for name in noise.GENERATORS:
    setattr(Regression,"test_generator_"+name,generator_test(name))

