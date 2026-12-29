# -*- coding: utf-8 -*-
"""MCP Socket for Substance 3D Painter — plugin entry (mcp-socket family).

Painter loads this package like any python/plugins module: start_plugin() and
close_plugin() are called by the application, reload_plugin() — by the Python
menu when the plugin is switched on again (picks up edited server.py/ui.py).

Nothing from substance_painter or PySide is imported at module level on
purpose: such imports killed the interpreter silently before start_plugin()
ran (Painter 12.1, observed with the antifreeze probe).
"""

import traceback


def _report(text: str) -> None:
    """Last-resort diagnostics: stderr is not ours yet, the Painter log is."""
    try:
        print(text)
    except Exception:  # noqa: BLE001
        pass
    try:
        import substance_painter.logging
        substance_painter.logging.error(text)
    except Exception:  # noqa: BLE001
        pass


def start_plugin() -> None:
    try:
        from mcp_socket_substance import server
        server.require_token()
        server.start()
    except Exception:  # noqa: BLE001 — a broken bridge must not break Painter
        _report("[MCP_Socket_Substance] start_plugin failed:\n"
                + traceback.format_exc())


def close_plugin() -> None:
    try:
        from mcp_socket_substance import server
        server.stop()
    except Exception:  # noqa: BLE001
        _report("[MCP_Socket_Substance] close_plugin failed:\n"
                + traceback.format_exc())


def reload_plugin() -> None:
    """substance_painter_plugins.reload_plugin() calls this between close and
    start, so a toggle in the Python menu re-reads server.py / ui.py."""
    import importlib
    for name in ("mcp_socket_substance.ui", "mcp_socket_substance.commands",
                 "mcp_socket_substance.authoring", "mcp_socket_substance.effects",
                 "mcp_socket_substance.inspection", "mcp_socket_substance.viewport",
                 "mcp_socket_substance.common",
                 "mcp_socket_substance.presets",
                 "mcp_socket_substance.masks",
                 "mcp_socket_substance.materials",
                 "mcp_socket_substance.variants",
                 "mcp_socket_substance.image_analysis",
                 "mcp_socket_substance.visual_review",
                 "mcp_socket_substance.pbr_validation",
                 "mcp_socket_substance.optimization",
                 "mcp_socket_substance.export_pipeline",
                 "mcp_socket_substance.transactions",
                 "mcp_socket_substance.capabilities",
                 "mcp_socket_substance.advanced",
                 "mcp_socket_substance.cache", "mcp_socket_substance.regions",
                 "mcp_socket_substance.material_graph", "mcp_socket_substance.decals",
                 "mcp_socket_substance.stencil", "mcp_socket_substance.noise",
                 "mcp_socket_substance.procedural", "mcp_socket_substance.texture_processing",
                 "mcp_socket_substance.normal_processing", "mcp_socket_substance.image_metrics",
                 "mcp_socket_substance.channel_packing", "mcp_socket_substance.damage",
                 "mcp_socket_substance.sbsar", "mcp_socket_substance.resource_catalog",
                 "mcp_socket_substance.review", "mcp_socket_substance.export_batch",
                 "mcp_socket_substance.operations", "mcp_socket_substance.operation_queue",
                 "mcp_socket_substance.diagnostics", "mcp_socket_substance.ui_models",
                 "mcp_socket_substance.ui_panels", "mcp_socket_substance.png_utils",
                 "mcp_socket_substance.v080",
                 "mcp_socket_substance.studio", "mcp_socket_substance.server"):
        try:
            importlib.reload(importlib.import_module(name))
        except Exception:  # noqa: BLE001
            _report("[MCP_Socket_Substance] reload %s failed:\n%s"
                    % (name, traceback.format_exc()))
