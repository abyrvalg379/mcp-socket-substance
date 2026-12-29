"""Contract tests for operations that require multiple texture sets or UDIMs."""
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch
from mcp_socket_substance import studio


class TestStudio(unittest.TestCase):
    def setUp(self):
        api = ModuleType("substance_painter")
        self.layers = api.layerstack = MagicMock()
        api.resource = MagicMock()
        modules = patch.dict(sys.modules, {"substance_painter": api,
            "substance_painter.layerstack": api.layerstack,
            "substance_painter.resource": api.resource})
        modules.start()
        self.addCleanup(modules.stop)

    def test_tiles(self):
        stack, node = MagicMock(), MagicMock()
        tile = SimpleNamespace(u=2, v=1)
        stack.material().all_uv_tiles.return_value = [tile]
        node.get_geometry_mask_enabled_uv_tiles.return_value = [tile]
        with self.assertRaises(ValueError):
            studio.fx.geometry(stack, node, {"tiles": [1001]}, True)
        node.set_geometry_mask.assert_not_called()
        result = studio.fx.geometry(stack, node, {"tiles": [1013]}, True)
        self.layers.GeometryMaskUVTilesParams.assert_called_once_with(True, [tile])
        self.assertEqual(result["enabled"], [1013])

    def test_transfer(self):
        layers = self.layers
        layers.GroupLayerNode = MagicMock
        node = MagicMock()
        layers.export_as_smart_material.side_effect = lambda n, name, td: (Path(td)/"test.spsm").touch()
        with patch.object(studio.a, "_stack", lambda p: p.get("texture_set", "src")), patch.object(studio.fx, "find", return_value=node):
            p = dict(action="instance", destination="dst")
            self.assertEqual(studio.transfer(p)["status"], "preview")
            layers.instantiate.assert_not_called()
            studio.transfer(dict(p, execute=True))
            layers.instantiate.assert_called_once_with(layers.InsertPosition.from_textureset_stack.return_value, node)
            studio.transfer(dict(p, action="copy_group", execute=True))
            layers.insert_smart_material.return_value.set_name.assert_called_once_with(node.get_name())
            with self.assertRaises(ValueError):
                studio.transfer(dict(p, destination="src", execute=True))

    def test_recipes(self):
        names = studio.library({})["recipes"]
        self.assertGreaterEqual(len(names), 40)
        legacy = {"edge_wear", "cavity_dirt", "surface_dust", "rust", "paint_chipping", "oil_leaks",
                  "rain_streaks", "metal_polish", "micro_scratches", "weld_discoloration", "rubber_aging",
                  "mud_splatter"}
        self.assertTrue(legacy.issubset(set(names)))
        for name in names:
            config = studio.library({"recipe": name})
            self.assertTrue(config["mask"] and config["grunge"])
            self.assertTrue(0 <= config["intensity"] <= 1)


if __name__ == "__main__":
    unittest.main()
