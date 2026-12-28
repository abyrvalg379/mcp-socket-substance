# -*- coding: utf-8 -*-
r"""Auto-installer for MCP Socket for Substance 3D Painter (mcp-socket family).

Easiest: drag the release zip (or the unpacked folder) onto install.cmd, or just
double-click install.cmd inside the unpacked release. The script finds everything
else by itself: Painter's user plugin folder, the Python shipped with Painter and
the agent harnesses installed on this machine.

    install.cmd                                   double-click: source = own folder
    install.cmd  <release.zip | release folder>   drag & drop

Manual / fine control (any Python 3.8+, Painter itself not needed to run it):

    python install_substance_mcp.py [source] [--dry-run] [--no-register]
                                    [--skip zcode,codex] [--only zcode]

What it does:
  1. resolves the source: a zip (unpacked to a temp folder), a folder, or the
     folder the script lives in
  2. finds Painter's user plugins folder
     (<Documents>\Adobe\Adobe Substance 3D Painter\python; older folder names
     and the SUBSTANCE_PAINTER_PLUGINS_PATH variable are honoured too)
  3. copies the mcp_socket_substance/ package there - the bridge plugin and
     substance_mcp.py, the stdio MCP server, travel together
  4. switches the plugin on for autostart - the same flag a click in the
     Painter "Python" menu sets
  5. registers the stdio server in every known agent harness found on this
     machine (config backed up first, an identical entry is never rewritten);
     for the rest it prints a ready-to-paste config entry

The MCP command uses the Python shipped with Painter, so users need no Python of
their own. Uninstall: Painter menu Python -> untick "mcp_socket_substance" and
delete the plugin folder; remove the "substance" entry from your harness config.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

PLUGIN_NAME = "mcp_socket_substance"
SERVER_KEY = "substance"
PAINTER_IMAGES = ("Adobe Substance 3D Painter.exe", "painter.exe")
REG_PYTHON_PLUGINS = r"Software\Adobe\Adobe Substance 3D Painter\python_plugins"
UNINSTALL_HIVES = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
)
DEFAULT_PAINTER_DIRS = (
    r"C:\Program Files\Adobe\Adobe Substance 3D Painter",
    r"C:\Program Files (x86)\Adobe\Adobe Substance 3D Painter",
    r"C:\Program Files\Steam\steamapps\common\Substance 3D Painter",
    r"C:\Program Files (x86)\Steam\steamapps\common\Substance 3D Painter",
)
# <Documents>\<vendor>\<app>\python — the current name first
USER_PYTHON_DIRS = (
    ("Adobe", "Adobe Substance 3D Painter"),
    ("Adobe", "Substance Painter"),
    ("Allegorithmic", "Substance Painter"),
)
BACKUP_SUFFIX = ".bak-mcp-socket-substance"


# ── where things live ─────────────────────────────────────────────────────

def _documents_dir():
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


def painter_user_python_dir(documents):
    """Painter's per-user python folder (plugins/, startup/, modules/ live in it)."""
    for vendor, app in USER_PYTHON_DIRS:
        candidate = os.path.join(documents, vendor, app, "python")
        if os.path.isdir(candidate):
            return candidate
    for item in os.environ.get("SUBSTANCE_PAINTER_PLUGINS_PATH", "").split(os.pathsep):
        if item and os.path.isdir(item):
            return os.path.expandvars(os.path.expanduser(item))
    vendor, app = USER_PYTHON_DIRS[0]
    return os.path.join(documents, vendor, app, "python")


def _reg_value(winreg, key, name):
    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def find_painter_install():
    """Install folder of Substance 3D Painter: the registry first (Adobe and
    Steam builds both register an uninstall entry), default folders after."""
    defaults = list(DEFAULT_PAINTER_DIRS)
    if os.name != "nt":
        return next((c for c in defaults if painter_python(c)), None)
    try:
        import winreg
    except ImportError:  # pragma: no cover — unusual Python build
        return None
    found = []
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for path in UNINSTALL_HIVES:
            try:
                key = winreg.OpenKey(hive, path)
            except OSError:
                continue                # no such hive path on this Windows
            with key:
                for index in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        with winreg.OpenKey(key, winreg.EnumKey(key, index)) as sub:
                            display = str(_reg_value(winreg, sub, "DisplayName") or "")
                            location = _reg_value(winreg, sub, "InstallLocation")
                    except OSError:
                        continue
                    if "substance" in display.lower() and "painter" in display.lower() \
                            and location:
                        found.append(location)
    for candidate in found + defaults:
        if painter_python(candidate):
            return candidate
    return None


def painter_python(install):
    """python.exe shipped with Painter, or None."""
    if not install:
        return None
    python = os.path.join(install, "resources", "pythonsdk", "python.exe")
    return python if os.path.isfile(python) else None


def _painter_running():
    try:
        for image in PAINTER_IMAGES:
            probe = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq %s" % image],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace")
            # tasklist truncates the image name column to 25 characters.
            if image[:25] in (probe.stdout or ""):
                return True
    except Exception:  # noqa: BLE001 — best-effort check only
        pass
    return False


# ── source ────────────────────────────────────────────────────────────────

def _has_release(folder):
    package = os.path.join(folder, PLUGIN_NAME)
    return (os.path.isfile(os.path.join(package, "__init__.py"))
            and os.path.isfile(os.path.join(package, "substance_mcp.py")))


def resolve_source(arg, unpack_dir):
    """Folder holding the release: the argument (zip or folder), the script's
    own folder, or a single sub-folder of it."""
    if not arg:
        return os.path.dirname(os.path.abspath(__file__))
    arg = os.path.abspath(arg)
    if os.path.isdir(arg):
        folders = [arg] + [os.path.join(arg, name)
                           for name in sorted(os.listdir(arg))]
        for folder in folders:
            if os.path.isdir(folder) and _has_release(folder):
                return folder
        raise SystemExit("ERROR: no %s release found inside %s" % (PLUGIN_NAME, arg))
    if os.path.isfile(arg) and arg.lower().endswith(".zip"):
        with zipfile.ZipFile(arg) as archive:
            tops = {name.replace("\\", "/").split("/")[0]
                    for name in archive.namelist() if name}
            archive.extractall(unpack_dir)
        for folder in [unpack_dir] + [os.path.join(unpack_dir, name)
                                      for name in sorted(tops)]:
            if _has_release(folder):
                return folder
        raise SystemExit("ERROR: no %s release found inside %s" % (PLUGIN_NAME, arg))
    raise SystemExit("ERROR: %s is neither a folder nor a zip" % arg)


def install_plugin(source, user_python, dry_run):
    """Copy the plugin package (bridge + stdio server) into <user python>/plugins/."""
    dst_plugins = os.path.join(user_python, "plugins")
    dst_pkg = os.path.join(dst_plugins, PLUGIN_NAME)
    src_pkg = os.path.join(source, PLUGIN_NAME)
    if os.path.normcase(os.path.abspath(src_pkg)) == \
            os.path.normcase(os.path.abspath(dst_pkg)):
        raise SystemExit("ERROR: source is already the installed plugin folder - "
                         "nothing to install")
    if dry_run:
        return dst_pkg
    os.makedirs(dst_plugins, exist_ok=True)
    if os.path.isdir(dst_pkg):
        shutil.rmtree(dst_pkg)
    shutil.copytree(src_pkg, dst_pkg, ignore=shutil.ignore_patterns("__pycache__"))
    return dst_pkg


def _enable_autostart(dry_run):
    """Pre-set the "launch at start" flag the Python menu would set on a click.
    Only when Painter's settings hive is already there (QSettings -> registry);
    otherwise the user ticks the plugin once by hand."""
    hint = "tick %r once in the Painter Python menu" % PLUGIN_NAME
    if os.name != "nt":
        return "skipped (non-Windows) - " + hint
    try:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PYTHON_PLUGINS,
                                0, winreg.KEY_READ):
                pass
        except OSError:
            return "skipped (Painter settings hive not found) - " + hint
        if dry_run:
            return "autostart flag would be set (python_plugins/%s/launch_at_start)" % PLUGIN_NAME
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              REG_PYTHON_PLUGINS + "\\" + PLUGIN_NAME) as key:
            winreg.SetValueEx(key, "launch_at_start", 0, winreg.REG_SZ, "on")
    except OSError as exc:
        return "failed (%s) - %s" % (exc, hint)
    return "autostart on (python_plugins/%s/launch_at_start = on)" % PLUGIN_NAME


# ── harness configs ───────────────────────────────────────────────────────

def _read_text(path):
    raw = open(path, "rb").read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    return raw.decode("utf-8-sig").replace("\r\n", "\n"), (b"\r\n" in raw), bom


def _write_text(path, text, crlf, bom, dry_run):
    if dry_run:
        return
    shutil.copy2(path, path + BACKUP_SUFFIX)
    data = text.replace("\n", "\r\n") if crlf else text
    with open(path, "wb") as fh:
        fh.write((b"\xef\xbb\xbf" if bom else b"") + data.encode("utf-8"))


def _detect_indent(text):
    match = re.search(r"\n([ \t]+)\S", text)
    return match.group(1) if match else "  "


def update_json_config(path, entry, dry_run=False):
    """Add or replace mcp.servers.<key> in a JSON harness config (ZCode shape),
    keeping the file's indentation, BOM and key order."""
    text, crlf, bom = _read_text(path)
    data = json.loads(text)
    servers = data.setdefault("mcp", {}).setdefault("servers", {})
    if servers.get(SERVER_KEY) == entry:
        return "already registered"
    servers[SERVER_KEY] = entry
    dumped = json.dumps(data, indent=_detect_indent(text), ensure_ascii=False)
    if not text.endswith("\n"):
        dumped += "\n"
    if dumped == text:
        return "already registered"
    _write_text(path, dumped, crlf, bom, dry_run)
    if dry_run:
        return "would register or update (backup: %s)" % (path + BACKUP_SUFFIX)
    return "registered (backup: %s)" % (path + BACKUP_SUFFIX)


def toml_block(python, script):
    """[mcp_servers.substance] table in the shape Codex writes its own entries."""
    return "[mcp_servers.%s]\ncommand = %s\nargs = [\"-X\", \"utf8\", %s]" % (
        SERVER_KEY, json.dumps(python), json.dumps(script))


def update_toml_config(path, python, script, dry_run=False):
    """Add or replace the [mcp_servers.substance] table of a TOML harness config."""
    text, crlf, bom = _read_text(path)
    header = "mcp_servers." + SERVER_KEY
    lines = text.split("\n")
    block = toml_block(python, script)
    start = next((i for i, line in enumerate(lines)
                  if line.strip().strip("[]") == header), None)
    if start is not None:
        end = start + 1
        while end < len(lines) and not lines[end].lstrip().startswith("["):
            end += 1
        if "\n".join(lines[start:end]).strip() == block:
            return "already registered"
        while end > start + 1 and not lines[end - 1].strip():
            end -= 1                      # blank lines stay outside the table
        new_lines = lines[:start] + block.split("\n") + lines[end:]
    else:
        new_lines = list(lines)
        while new_lines and not new_lines[-1].strip():
            new_lines.pop()
        new_lines += ["", block, ""]
    new_text = "\n".join(new_lines)
    if new_text == text:
        return "already registered"
    _write_text(path, new_text, crlf, bom, dry_run)
    if dry_run:
        return "would register or update (backup: %s)" % (path + BACKUP_SUFFIX)
    return "registered (backup: %s)" % (path + BACKUP_SUFFIX)


def _wanted(name, only, skip):
    if only:
        return name in only
    return name not in skip


def register_harnesses(python, script, only=(), skip=(), dry_run=False):
    """Register the stdio server in every known harness whose config exists."""
    home = os.path.expanduser("~")
    results = []
    if _wanted("zcode", only, skip):
        path = os.path.join(home, ".zcode", "cli", "config.json")
        if os.path.isfile(path):
            entry = {"type": "stdio", "command": python, "args": [script]}
            results.append(("ZCode", path, update_json_config(path, entry, dry_run)))
    if _wanted("codex", only, skip):
        path = os.path.join(home, ".codex", "config.toml")
        if os.path.isfile(path):
            results.append(("Codex", path, update_toml_config(path, python, script, dry_run)))
    return results


def print_generic_config(python, script):
    print("Any other MCP client - paste this (the shape most of them use):")
    print(json.dumps({"mcpServers": {SERVER_KEY: {"command": python, "args": [script]}}},
                     indent=2))
    print("TOML-based clients:")
    print(toml_block(python, script))


# ── main ──────────────────────────────────────────────────────────────────

def _parse_list(value):
    return tuple(item.strip().lower() for item in value.split(",") if item.strip())


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Install MCP Socket for Substance 3D Painter.")
    parser.add_argument("source", nargs="?",
                        help="release zip or folder (default: this script's folder)")
    parser.add_argument("--dry-run", action="store_true",
                        help="show the plan, change nothing")
    parser.add_argument("--no-register", action="store_true",
                        help="install the plugin only, print the config entry")
    parser.add_argument("--skip", default="", metavar="LIST",
                        help="harnesses to leave alone (comma-separated: zcode, codex)")
    parser.add_argument("--only", default="", metavar="LIST",
                        help="register only in these harnesses")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    only, skip = _parse_list(args.only), _parse_list(args.skip)

    unpack_dir = tempfile.mkdtemp(prefix="mcp_socket_substance_setup_")
    try:
        source = resolve_source(args.source, unpack_dir)
        documents = _documents_dir()
        user_python = painter_user_python_dir(documents)
        install = find_painter_install()
        python = painter_python(install) or sys.executable
        pkg_dir = install_plugin(source, user_python, args.dry_run)
        script = os.path.join(pkg_dir, "substance_mcp.py")

        print("MCP Socket for Substance 3D Painter%s" % (" - DRY RUN" if args.dry_run else ""))
        print("source   : %s" % source)
        print("Painter  : %s" % (install or "not found (default folders checked)"))
        print("plugins  : %s%s" % (pkg_dir, " (created)" if not os.path.isdir(user_python) else ""))
        print("python   : %s%s" % (python, "  <- shipped with Painter"
                                   if install and python != sys.executable else ""))
        if _painter_running():
            print("WARNING  : Substance 3D Painter is running - restart it to load "
                  "the plugin.")
        print("autostart: %s" % _enable_autostart(args.dry_run))

        results = []
        if not args.no_register:
            results = register_harnesses(python, script, only, skip, args.dry_run)
        for name, path, state in results:
            print("%-9s: %s  (%s)" % (name, state, path))
        print_generic_config(python, script)

        print("\nDone. Start Substance 3D Painter - the bridge listens on "
              "127.0.0.1:9890 (auto-offsets +1..+10 when busy); the \"MCP Socket\" "
              "menu opens the status window.")
        if any(state.startswith("registered") for _, _, state in results):
            print("Start a new session in your agent harness to pick up the server.")
        return 0
    finally:
        shutil.rmtree(unpack_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
