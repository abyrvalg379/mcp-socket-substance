"""Isolated Windows setup, transport and access tests for the Painter bridge."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch, MagicMock

import install_substance_mcp as setup
from mcp_socket_substance import server


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="MCP тест ")
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name)
        self.root = home / "python/plugins" / setup.PLUGIN_NAME
        self.codex = home / ".codex/config.toml"
        self.zcode = home / ".zcode/cli/config.json"
        for path, data in [(self.codex, 'title = "тест"\n'), (self.zcode, '{"other": 1}')]:
            path.parent.mkdir(parents=True)
            path.write_text(data, encoding="utf8")
        for ctx in (patch.dict(os.environ, USERPROFILE=str(home), HOME=str(home)),
                    patch.dict(sys.modules, winreg=MagicMock()),
                    patch.object(setup, "_documents_dir", return_value=str(home)),
                    patch.object(setup, "painter_user_python_dir", return_value=str(home/"python")),
                    patch.object(setup, "_enable_autostart", return_value="stub"),
                    patch.object(setup, "_painter_running", return_value=False),
                    patch.object(setup, "find_painter_install", return_value=None),
                    patch.object(server, "__file__", str(self.root/"server.py")),
                    patch.object(server, "_installed_token", None),
                    patch.object(server, "_lease", {"owner": None, "until": 0}),
                    contextlib.redirect_stdout(io.StringIO())):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        self.assertEqual(Path.home(), home)
        self.assertEqual(Path(os.path.expanduser("~")), home)

    def test_setup(self):
        setup.main(["--dry-run"])
        self.assertFalse(self.root.exists())
        setup.main([])
        args = tomllib.loads(self.codex.read_text(encoding="utf8"))["mcp_servers"]["substance"]["args"]
        self.assertEqual(args[:2], ["-X", "utf8"])
        self.assertEqual(json.loads(self.zcode.read_text())["mcp"]["servers"]["substance"]["args"], args[2:])
        setup.main(["--uninstall", "--dry-run"])
        self.assertTrue(self.root.exists())
        setup.main(["--uninstall"])
        self.assertFalse(self.root.exists())
        self.assertEqual(tomllib.loads(self.codex.read_text(encoding="utf8")), {"title":"тест"})
        self.assertNotIn("substance", json.loads(self.zcode.read_text())["mcp"]["servers"])
        self.assertTrue(list((self.home/"python").glob("backup-*")))

    def test_custom(self):
        setup.main([])
        with self.codex.open("a", encoding="utf8") as fh:
            fh.write("enabled = false\n")
        before = self.codex.read_bytes()
        setup.main(["--uninstall"])
        self.assertEqual(self.codex.read_bytes(), before)

    def test_new_tools(self):
        from mcp_socket_substance import substance_mcp as rpc
        tools = {item["name"]: item for item in rpc._tool_definitions()}
        self.assertEqual(len(tools), 30)
        for key in server._AUTHORING:
            self.assertIn(key, tools)
            self.assertIn(key, server._REPLAY_READONLY)
            self.assertFalse(tools[key]["inputSchema"]["additionalProperties"])
            self.assertEqual(tools[key]["annotations"]["readOnlyHint"], key == "compare_before_after")

    def test_validation(self):
        from mcp_socket_substance import authoring as a
        for bad in (True, -0.01, 1.01, "0.5", float("nan")):
            with self.assertRaises(ValueError):
                a._number(bad)
        for tool in ("create_fill_layer", "add_generator", "export_textures"):
            with self.assertRaises(ValueError):
                server._author(tool, {})
        source = MagicMock()
        source.get_parameters.return_value = {"dirt_level": 0.6}
        with self.assertRaises(ValueError):
            a._parameters(source, {"invalid": 0.5})
        source.set_parameters.assert_not_called()

    def test_preview_access(self):
        for action in ("preview", "status"):
            self.assertFalse(server._writing(dict(type="bake_mesh_maps", params={"action": action})))
        self.assertTrue(server._writing(dict(type="bake_mesh_maps", params={"action": "start"})))
        self.assertTrue(server._writing(dict(type="export_textures", params={"execute": True})))
        self.assertFalse(server._writing(dict(type="export_textures", params={"execute": False})))

    def test_channel_blending(self):
        from types import SimpleNamespace
        import enum
        ls = SimpleNamespace(BlendingMode=enum.Enum("Mode", ["Normal", "Multiply"]),
                             FillLayerNode=type("Fill", (), {}))
        node, stack = MagicMock(), MagicMock()
        channel = enum.Enum("Channel", ["BaseColor"]).BaseColor
        stack.all_channels.return_value = [channel]
        node.is_in_mask_stack.return_value = False
        node.get_blending_mode.side_effect = [ls.BlendingMode.Normal, ls.BlendingMode.Multiply]
        result = server.authoring._blend(ls, node, stack, "set_blending_mode",
                                         dict(channel="BaseColor", mode="Multiply"))
        node.set_blending_mode.assert_called_once_with(ls.BlendingMode.Multiply, channel)
        self.assertEqual(result["mode"], "Multiply")
        with self.assertRaises(ValueError):
            server.authoring._blend(ls, node, stack, "set_channel_opacity",
                                    dict(channel="Unknown", opacity=0.4))
        node.set_opacity.assert_not_called()

    def test_effect_opacity(self):
        layer, effect = MagicMock(), MagicMock()
        layer.content_effects.return_value = []
        layer.mask_effects.return_value = [effect]
        effect.uid.return_value = 10
        effect.is_in_mask_stack.return_value = True
        effect.get_opacity.side_effect = [1.0, 0.4]
        p = dict(effect_uid="10", opacity=0.4)
        args = (None, layer, None, "set_channel_opacity")
        result = server.authoring._blend(*args, p)
        self.assertEqual(result["previous"]["opacity"], 1.0)
        effect.set_opacity.assert_called_once_with(0.4, None)
        with self.assertRaises(ValueError):
            server.authoring._blend(*args, dict(p, channel="BaseColor"))
        with self.assertRaises(ValueError):
            server.authoring._blend(*args, dict(p, effect_uid="9"))

    def test_drag_permission(self):
        a = server.authoring
        with patch.object(a, "_drag_rows") as drag:
            for value in (False, None, 1, "true"):
                with self.assertRaises(PermissionError):
                    a._move(None, None, None, {"allow_mouse": value}, [])
            drag.assert_not_called()

    def test_sibling_order(self):
        a = server.authoring
        rows = [MagicMock(), MagicMock()]
        for i, row in enumerate(rows):
            row.uid.return_value = i
            row.get_name.return_value = str(i)
        p = dict(uid="0", target_uid="1", allow_mouse=True, side="below")
        with patch("os.name", "nt"), patch.object(a, "_panel"), patch.object(a, "_drag_rows") as drag:
            with patch.object(a, "_siblings", side_effect=[rows, rows[::-1]]):
                self.assertEqual(a._move(None, *rows, p, rows)["index"], 1)
            drag.assert_called_once()
            with patch.object(a, "_siblings", return_value=rows):
                with self.assertRaises(RuntimeError):
                    a._move(None, *rows, p, rows)

    def test_auth(self):
        setup.main([])
        server.require_token()
        with self.assertRaises(PermissionError):
            server._guard(dict(type="ping", token="wrong"))
        server._guard(dict(type="ping", token=server._token()))

    def test_lock(self):
        setup.main([])
        cmd = dict(type="execute_substance_code", token=server._token(), client_id="a")
        server._guard(cmd)
        server._guard(cmd)
        with self.assertRaises(PermissionError):
            server._guard(dict(cmd, client_id="b"))
        server._guard(dict(cmd, client_id="b", type="get_layer_info"))
        server._lease["until"] = 0
        server._guard(dict(cmd, client_id="b"))

    def test_read_only(self):
        setup.main(["--read-only"])
        for action in server._WRITES:
            with self.assertRaises(PermissionError):
                server._guard(dict(type=action, token=server._token(), client_id="a",
                                   params={"action": "start", "execute": True}))
        for action in ("bake_mesh_maps", "export_textures", "compare_before_after"):
            server._guard(dict(type=action, token=server._token(), client_id="a"))
        server._guard(dict(type="get_mesh_maps", token=server._token()))


if __name__ == "__main__":
    unittest.main()

