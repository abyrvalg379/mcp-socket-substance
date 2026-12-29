# -*- coding: utf-8 -*-
"""Painter panel v0.8.0 (Qt imports are lazy inside show_window only)."""
from __future__ import annotations

import json
import os

from . import diagnostics, operations, ui_models


def show_window(server_module, current=None):
    _QtCore, QtGui, QtWidgets = server_module._qt()
    if QtWidgets.QApplication.instance() is None:
        raise RuntimeError("QApplication is not available")
    if current is not None:
        try:
            current.close(); current.deleteLater()
        except RuntimeError:
            pass
    win = QtWidgets.QWidget(server_module._main_window(QtWidgets), _QtCore.Qt.WindowType.Window)
    win.setWindowTitle("MCP Socket %s" % server_module.VERSION)
    win.resize(620, 520)
    root = QtWidgets.QVBoxLayout(win)
    title = QtWidgets.QLabel("MCP Socket  v%s" % server_module.VERSION)
    title.setStyleSheet("font-weight: 600;")
    root.addWidget(title)
    status = QtWidgets.QLabel()
    status.setWordWrap(True)
    root.addWidget(status)
    tabs = QtWidgets.QTabWidget()
    root.addWidget(tabs, 1)
    bridge_model = ui_models.BridgeModel(server_module)
    materials_model = ui_models.MaterialsModel()
    operations_model = ui_models.OperationsModel()
    review_model = ui_models.ReviewModel()
    checkpoint_model = ui_models.CheckpointModel(server_module)

    def exec_cmd(kind, params=None):
        try:
            cmd={"type":kind,"params":params or {},"token":server_module._token(),"client_id":"painter-panel"}
            server_module._guard(cmd)
            return server_module._execute_command(cmd)
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "message": str(exc)}

    # Bridge tab
    bridge_tab = QtWidgets.QWidget()
    bl = QtWidgets.QVBoxLayout(bridge_tab)
    bridge_status = QtWidgets.QLabel()
    bridge_status.setWordWrap(True)
    bl.addWidget(bridge_status)
    brow = QtWidgets.QHBoxLayout()
    for label, kind in (("Start", "start"), ("Stop", "stop")):
        btn = QtWidgets.QPushButton(label)
        if kind == "start":
            btn.clicked.connect(lambda: (server_module.start(), refresh_bridge()))
        else:
            btn.clicked.connect(lambda: (server_module.stop(), refresh_bridge()))
        brow.addWidget(btn)
    bl.addLayout(brow)
    diag_box = QtWidgets.QPlainTextEdit()
    diag_box.setReadOnly(True)
    diag_box.setMaximumBlockCount(200)
    bl.addWidget(diag_box, 1)
    tabs.addTab(bridge_tab, "Bridge")

    # Materials tab (lazy populated on first open)
    materials_tab = QtWidgets.QWidget()
    ml = QtWidgets.QVBoxLayout(materials_tab)
    mrow = QtWidgets.QHBoxLayout()
    m_search = QtWidgets.QLineEdit()
    m_search.setPlaceholderText("Search materials...")
    m_cat = QtWidgets.QComboBox()
    m_cat.addItems(["All", "METALS", "PAINT", "WEAR", "CORROSION", "DIRT", "ENVIRONMENT", "MANUFACTURING", "HISTORICAL", "AIRCRAFT", "NAVAL", "MECHANICAL", "ORGANIC"])
    mrow.addWidget(m_search, 1); mrow.addWidget(m_cat)
    ml.addLayout(mrow)
    m_list = QtWidgets.QListWidget()
    m_desc = QtWidgets.QPlainTextEdit()
    m_desc.setReadOnly(True)
    m_desc.setMaximumHeight(110)
    ml.addWidget(m_list, 1); ml.addWidget(m_desc)
    materials_loaded = {"done": False}

    def refresh_materials():
        materials_model.query = m_search.text()
        materials_model.category = "" if m_cat.currentText() == "All" else m_cat.currentText()
        rows = materials_model.refresh()
        m_list.clear()
        for r in rows:
            m_list.addItem("%s  [%d layers]" % (r["name"], r["layers"]))
        if rows: m_list.setCurrentRow(0)
        materials_loaded["done"] = True

    def material_selected():
        idx = m_list.currentRow()
        m_desc.setPlainText(materials_model.selected_description(idx))
    m_list.currentRowChanged.connect(lambda _: material_selected())
    m_search.textChanged.connect(lambda _: refresh_materials())
    m_cat.currentTextChanged.connect(lambda _: refresh_materials())
    tabs.addTab(materials_tab, "Materials")

    # Review tab
    review_tab = QtWidgets.QWidget()
    rl = QtWidgets.QVBoxLayout(review_tab)
    r_text = QtWidgets.QPlainTextEdit()
    r_text.setReadOnly(True)
    r_text.setPlainText("\n".join(review_model.summary_lines()))
    rl.addWidget(r_text, 1)
    rr = QtWidgets.QHBoxLayout()
    for label, fn in (
        ("Capture Turntable", lambda: capture_review("capture_turntable", {"count": 6, "wait_ms": 350})),
        ("Capture Channels", lambda: capture_review("capture_channels", {"channels": ["Base Color", "Roughness", "Metallic", "Normal"]})),
        ("Before", lambda: capture_review("compare_before_after", {"action": "before"})),
        ("After", lambda: capture_review("compare_before_after", {"action":"after"})),
    ):
        b = QtWidgets.QPushButton(label)
        b.clicked.connect(fn)
        rr.addWidget(b)
    rl.addLayout(rr)
    tabs.addTab(review_tab, "Review")

    def capture_review(kind, params):
        res = exec_cmd(kind, params)
        if res.get("status") == "success" and isinstance(res.get("result"), dict):
            review_model.last_sheet = res["result"].get("filepath") or res["result"].get("comparison")
            review_model.last_report = json.dumps({k: res["result"].get(k) for k in ("restored", "restore_errors", "skipped") if k in res["result"]}, ensure_ascii=False)
        else:
            review_model.last_report = res.get("message", "error")
        r_text.setPlainText("\n".join(review_model.summary_lines()))

    # Operations tab
    ops_tab = QtWidgets.QWidget()
    ol = QtWidgets.QVBoxLayout(ops_tab)
    op_box = QtWidgets.QPlainTextEdit()
    op_box.setReadOnly(True)
    op_box.setMaximumBlockCount(300)
    ol.addWidget(op_box, 1)
    orow = QtWidgets.QHBoxLayout()
    op_refresh = QtWidgets.QPushButton("Refresh")
    op_refresh.clicked.connect(lambda: refresh_ops())
    op_cancel = QtWidgets.QPushButton("Cancel current")
    def cancel_current():
        rows = operations_model.rows(True)
        active = [r for r in rows if r["status"] in ("QUEUED", "RUNNING", "CANCELLING")]
        if active:
            from .operations import QUEUE
            if not server_module._readonly(): QUEUE.cancel(active[0]["operation_id"],admin=True)
            refresh_ops()
    op_cancel.clicked.connect(cancel_current)
    orow.addWidget(op_refresh); orow.addWidget(op_cancel)
    ol.addLayout(orow)
    tabs.addTab(ops_tab, "Operations")

    # Checkpoints tab
    cp_tab = QtWidgets.QWidget()
    cl = QtWidgets.QVBoxLayout(cp_tab)
    cp_list = QtWidgets.QListWidget()
    cl.addWidget(cp_list, 1)
    cpr = QtWidgets.QHBoxLayout()
    cp_refresh = QtWidgets.QPushButton("Refresh")
    cp_refresh.clicked.connect(lambda: refresh_checkpoints())
    def checkpoint_action(action):
        item=cp_list.currentItem()
        if action=="create":
            name,ok=QtWidgets.QInputDialog.getText(win,"Checkpoint","Name")
            if not ok or not name.strip(): return
        elif item:
            name=item.text()
        else:
            status.setText("Select a checkpoint")
            return
        cmd="diff_checkpoint" if action=="diff" else "checkpoint"
        args={"name":name}
        if action!="diff": args["action"]=action
        reply=exec_cmd(cmd,args)
        message=json.dumps(reply.get("result",reply.get("message")),ensure_ascii=False)[:600]
        if action=="restore" and reply.get("status")=="success":
            if QtWidgets.QMessageBox.question(win,"Restore supported settings?",message)==QtWidgets.QMessageBox.Yes:
                reply=exec_cmd(cmd,dict(args,execute=True))
                message=json.dumps(reply.get("result",reply.get("message")),ensure_ascii=False)[:600]
        status.setText(message[:175])
        refresh_checkpoints()
    for op in ("create","diff","restore"):
        button=QtWidgets.QPushButton(op.title())
        button.clicked.connect(lambda checked=False,key=op:checkpoint_action(key))
        cpr.addWidget(button)
    cpr.addWidget(cp_refresh)
    cl.addLayout(cpr)
    tabs.addTab(cp_tab, "Checkpoints")

    def refresh_bridge():
        snap = diagnostics.diagnostic_snapshot(server_module)
        bridge_status.setText("\n".join(bridge_model.lines()))
        diag_box.setPlainText(json.dumps(snap, ensure_ascii=False, indent=2)[:12000])

    def refresh_ops():
        op_box.setPlainText("\n".join(operations_model.lines()))

    def refresh_checkpoints():
        cp_list.clear()
        for n in checkpoint_model.list_names():
            cp_list.addItem(n)

    def tab_changed(idx):
        name = tabs.tabText(idx)
        if name == "Materials" and not materials_loaded["done"]:
            refresh_materials()
        elif name == "Review":
            r_text.setPlainText("\n".join(review_model.summary_lines()))
        elif name == "Operations":
            refresh_ops()
        elif name == "Checkpoints":
            refresh_checkpoints()
    tabs.currentChanged.connect(tab_changed)

    timer = _QtCore.QTimer(win)
    timer.timeout.connect(lambda: (refresh_bridge(),refresh_ops()) if win.isVisible() else None)
    timer.start(1500)
    win._mcp_timer = timer
    refresh_bridge()
    refresh_ops()
    refresh_checkpoints()
    win.show()
    print("%s window opened" % server_module._TAG)
    return win
