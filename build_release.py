# -*- coding: utf-8 -*-
"""Build the distribution zip of MCP Socket for Substance 3D Painter.

    python build_release.py        ->  out/mcp_socket_substance_v<VERSION>.zip

The release holds what a user needs and nothing else: the installer pair
(install.cmd + install_substance_mcp.py), the plugin package (bridge + stdio
server) and the docs. Developer material (tests, architecture notes, this
script) stays in the repository.
"""

import os
import re
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.normpath(os.path.join(HERE, os.pardir, "out"))
NAME = "mcp_socket_substance"
TOP_FILES = ("install.cmd", "diagnose.cmd", "uninstall.cmd", "install_substance_mcp.py", "README.md",
             "README.ru.md", "LICENSE", "NOTICE.md")
PACKAGE_FILES = (
    "__init__.py", "server.py", "ui.py", "substance_mcp.py", "commands.py", "effects.py",
    "inspection.py", "viewport.py", "studio.py", "recipes.json", "authoring.py",
    "common.py", "masks.py", "materials.py", "material_library.json", "variants.py",
    "presets.py", "visual_review.py", "image_analysis.py", "pbr_validation.py",
    "optimization.py", "export_pipeline.py", "export_profiles.json", "transactions.py",
    "capabilities.py", "advanced.py",
    "cache.py", "regions.py", "region_presets.json", "material_graph.py", "decals.py",
    "stencil.py", "noise.py", "procedural.py", "generator_presets.json", "texture_processing.py",
    "normal_processing.py", "image_metrics.py", "channel_packing.py", "damage.py", "sbsar.py",
    "resource_catalog.py", "review.py", "export_batch.py", "operations.py", "operation_queue.py",
    "diagnostics.py", "ui_models.py", "ui_panels.py", "png_utils.py", "mask_presets.json", "v080.py",
)


def version():
    path = os.path.join(HERE, NAME, "server.py")
    with open(path, encoding="utf-8") as fh:
        return re.search(r'^VERSION = "([^"]+)"', fh.read(), re.M).group(1)


def release_files():
    return TOP_FILES + tuple(NAME + "/" + name for name in PACKAGE_FILES)


def main():
    top = "%s_v%s" % (NAME, version())
    os.makedirs(OUT, exist_ok=True)
    target = os.path.join(OUT, top + ".zip")
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as archive:
        for rel in release_files():
            archive.write(os.path.join(HERE, rel), top + "/" + rel)
    print("%s  %d bytes, %d files" % (target, os.path.getsize(target),
                                      len(release_files())))


if __name__ == "__main__":
    main()
