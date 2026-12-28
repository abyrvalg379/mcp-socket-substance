# -*- coding: utf-8 -*-
r"""Install MCP Socket for Substance 3D Painter into the user plugins folder (mcp-socket family).

Run with the SYSTEM Python (Painter not needed), Painter closed:

    python install_substance_mcp.py

What it does:
  1. copies the `mcp_socket_substance/` package (this directory) to
     <Documents>\Adobe\Adobe Substance 3D Painter\python\plugins\
  2. copies substance_mcp.py (stdio MCP server) into that package folder —
     the path the ZCode config entry (mcp.servers.substance) points at
  3. switches the plugin on for autostart — the same flag a click in the
     Painter "Python" menu sets (QSettings python_plugins/<name>/launch_at_start)

Uninstall: Painter menu Python → untick "mcp_socket_substance", then delete
the plugin folder.
"""

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_NAME = "mcp_socket_substance"
PAINTER_IMAGES = ("Adobe Substance 3D Painter.exe", "painter.exe")
REG_PYTHON_PLUGINS = r"Software\Adobe\Adobe Substance 3D Painter\python_plugins"


def _documents_dir() -> str:
    """The real Documents folder (it may be redirected away from the profile)."""
    if os.name == "nt":
        try:
            import ctypes
            path = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(0, 0x0005, 0, 0, path) == 0:
                return path.value          # CSIDL_PERSONAL
        except Exception:  # noqa: BLE001 — fall back to the profile path
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def plugins_dir() -> str:
    return os.path.join(_documents_dir(), "Adobe",
                        "Adobe Substance 3D Painter", "python", "plugins")


def _painter_running() -> bool:
    try:
        for image in PAINTER_IMAGES:
            probe = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq %s" % image],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace")
            if image in (probe.stdout or ""):
                return True
    except Exception:  # noqa: BLE001 — best-effort check only
        pass
    return False


def _enable_autostart() -> str:
    """Pre-set the "launch at start" flag the Python menu would set on a click.
    Only when Painter's settings hive is already there (QSettings → registry);
    otherwise the user ticks the plugin once by hand."""
    hint = "tick %r once in the Painter Python menu" % PLUGIN_NAME
    if os.name != "nt":
        return "skipped (non-Windows) — " + hint
    try:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PYTHON_PLUGINS,
                                0, winreg.KEY_READ):
                pass
        except OSError:
            return "skipped (Painter settings hive not found) — " + hint
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              REG_PYTHON_PLUGINS + "\\" + PLUGIN_NAME) as key:
            winreg.SetValueEx(key, "launch_at_start", 0, winreg.REG_SZ, "on")
    except OSError as exc:
        return "failed (%s) — %s" % (exc, hint)
    return "autostart on (python_plugins/%s/launch_at_start = on)" % PLUGIN_NAME


def main() -> int:
    if _painter_running():
        print("WARNING: Substance 3D Painter is running. Close it before "
              "installing (the plugin is cached in the live session).")

    src_pkg = os.path.join(HERE, PLUGIN_NAME)
    if not os.path.isdir(src_pkg):
        print("ERROR: %s not found (run from the source checkout)" % src_pkg)
        return 1
    dst = plugins_dir()
    dst_pkg = os.path.join(dst, PLUGIN_NAME)
    if os.path.normcase(os.path.abspath(dst_pkg)) == \
            os.path.normcase(os.path.abspath(src_pkg)):
        print("ERROR: source is already the installed plugin folder — "
              "nothing to install")
        return 1
    os.makedirs(dst, exist_ok=True)
    if os.path.isdir(dst_pkg):
        shutil.rmtree(dst_pkg)
    shutil.copytree(src_pkg, dst_pkg, ignore=shutil.ignore_patterns("__pycache__"))
    print("package  -> %s" % dst_pkg)

    dst_stdio = os.path.join(dst_pkg, "substance_mcp.py")
    shutil.copy2(os.path.join(HERE, "substance_mcp.py"), dst_stdio)
    print("stdio    -> %s" % dst_stdio)

    print("autostart-> %s" % _enable_autostart())

    print("\nDone. Start Substance 3D Painter: the bridge listens on "
          "127.0.0.1:9890 (auto-offsets +1..+10 when busy); the \"MCP Socket\" "
          "menu opens the status window.")
    print("ZCode config (mcp.servers.substance):")
    print('  {"type": "stdio", "command": "<system python>", '
          '"args": ["%s"]}' % dst_stdio)
    return 0


if __name__ == "__main__":
    sys.exit(main())
