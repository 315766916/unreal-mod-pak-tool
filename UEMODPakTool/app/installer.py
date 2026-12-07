#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
一键安装面板

把打包出来的 .pak 装进游戏目录。

两件事值得注意：
  1. 覆盖策略：默认直接覆盖同名文件（用户定的）。所以安装前会列出"将被覆盖"的文件数，
     让你确认一次，避免手滑把旧 MOD 冲掉。
  2. 剪切模式是真的把源文件移走（PakTool2 里的 pak 会消失），不是复制完再留一份。
     默认复制，更安全。

pak 列表里会显示 pak 格式版本号 —— 版本不是 3 的包会标红警告，
因为游戏只认 version 3（用引擎自带的 UE5 版 UnrealPak 打出来的就是 version 11，装了也没用）。
"""

import os
import shutil

from settings import settings
from texts import get as _t

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QListWidget, QListWidgetItem, QRadioButton, QFileDialog, QMessageBox,
    QTextEdit, QGroupBox,
)

from packer import read_pak_version, format_size, EXPECTED_PAK_VERSION, EMPTY_PAK_BYTES
from pathutil import clean_path
import boundary
from pipeline import backup_before_overwrite


class InstallDialog(QDialog):
    """安装面板"""

    def __init__(self, parent, pak_dir: str, install_dir: str, on_log=None):
        super().__init__(parent)
        self.on_log = on_log
        self.setWindowTitle(_t("install.title"))
        self.resize(680, 560)

        root = QVBoxLayout(self)

        # ---------------- 来源目录 ----------------
        box_src = QGroupBox(_t("install.group_src"))
        lay_src = QVBoxLayout(box_src)

        row_src = QHBoxLayout()
        row_src.addWidget(QLabel(_t("install.src_label")))
        self.edit_src = QLineEdit(pak_dir)
        self.edit_src.setToolTip(_t("install.src_tip"))
        row_src.addWidget(self.edit_src, 1)
        btn_src = QPushButton("浏览")
        btn_src.clicked.connect(self.browse_source)
        row_src.addWidget(btn_src)
        btn_refresh = QPushButton(_t("btn.reload"))
        btn_refresh.clicked.connect(self.refresh_list)
        row_src.addWidget(btn_refresh)
        lay_src.addLayout(row_src)

        self.list_pak = QListWidget()
        self.list_pak.setToolTip(_t("install.list_tip"))
        self.list_pak.itemChanged.connect(self._on_item_changed)
        lay_src.addWidget(self.list_pak)

        row_sel = QHBoxLayout()
        btn_all = QPushButton(_t("btn.select_all"))
        btn_all.clicked.connect(lambda: self._set_all(True))
        btn_inv = QPushButton(_t("btn.invert"))
        btn_inv.clicked.connect(self._invert)
        self.label_count = QLabel("")
        row_sel.addWidget(btn_all)
        row_sel.addWidget(btn_inv)
        row_sel.addStretch(1)
        row_sel.addWidget(self.label_count)
        lay_src.addLayout(row_sel)

        root.addWidget(box_src, 1)

        # ---------------- 安装目录 + 方式 ----------------
        row_dst = QHBoxLayout()
        row_dst.addWidget(QLabel(_t("install.dst_label")))
        self.edit_dst = QLineEdit(install_dir)
        self.edit_dst.setToolTip(_t("install.dst_tip"))
        row_dst.addWidget(self.edit_dst, 1)
        btn_dst = QPushButton("浏览")
        btn_dst.clicked.connect(self.browse_target)
        row_dst.addWidget(btn_dst)
        root.addLayout(row_dst)

        box_mode = QGroupBox(_t("install.group_mode"))
        lay_mode = QHBoxLayout(box_mode)
        self.radio_copy = QRadioButton(_t("install.mode_copy"))
        self.radio_move = QRadioButton(_t("install.mode_move"))
        self.radio_copy.setChecked(True)   # 默认复制
        self.radio_copy.setToolTip(_t("install.copy_tip"))
        self.radio_move.setToolTip(_t("install.move_tip"))
        lay_mode.addWidget(self.radio_copy)
        lay_mode.addWidget(self.radio_move)
        lay_mode.addStretch(1)
        root.addWidget(box_mode)

        # ---------------- 日志 ----------------
        self.text_log = QTextEdit()
        self.text_log.setReadOnly(True)
        self.text_log.setFixedHeight(110)
        root.addWidget(QLabel(_t("install.log_label")))
        root.addWidget(self.text_log)

        # ---------------- 按钮 ----------------
        row_btn = QHBoxLayout()
        row_btn.addStretch(1)
        self.btn_install = QPushButton(_t("install.btn_install"))
        self.btn_install.setFixedWidth(110)
        self.btn_install.clicked.connect(self.do_install)
        btn_close = QPushButton(_t("install.btn_close"))
        btn_close.setFixedWidth(90)
        btn_close.clicked.connect(self.close)
        row_btn.addWidget(self.btn_install)
        row_btn.addWidget(btn_close)
        root.addLayout(row_btn)

        self.refresh_list()

    # ---------------- 辅助 ----------------

    def log(self, msg: str):
        self.text_log.append(msg)
        if self.on_log:
            try:
                self.on_log(msg)
            except Exception:
                pass

    def _on_item_changed(self, item):
        """勾选状态变化时刷新计数（安装时才有意义，刷新列表时要先断开避免递归）"""
        self._update_count()

    def _update_count(self):
        n = self._checked_items().__len__()
        total = self.list_pak.count()
        self.label_count.setText(f"已选 {n} / {total}")

    def _checked_items(self) -> list:
        out = []
        for i in range(self.list_pak.count()):
            it = self.list_pak.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(it)
        return out

    def _set_all(self, checked: bool):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.list_pak.count()):
            self.list_pak.item(i).setCheckState(state)

    def _invert(self):
        for i in range(self.list_pak.count()):
            it = self.list_pak.item(i)
            it.setCheckState(
                Qt.CheckState.Unchecked
                if it.checkState() == Qt.CheckState.Checked
                else Qt.CheckState.Checked
            )

    # ---------------- 目录选择 ----------------

    def browse_source(self):
        folder = QFileDialog.getExistingDirectory(
            self, _t("install.browse_src"), self.edit_src.text() or "",
            QFileDialog.Option.ShowDirsOnly)
        if folder:
            self.edit_src.setText(folder)
            self.refresh_list()

    def browse_target(self):
        folder = QFileDialog.getExistingDirectory(
            self, _t("install.browse_dst"), self.edit_dst.text() or "",
            QFileDialog.Option.ShowDirsOnly)
        if folder:
            self.edit_dst.setText(folder)
            self.log(_t("install.dst_set", path=folder))

    # ---------------- 列表 ----------------

    def refresh_list(self):
        """列出来源目录里的所有 .pak，并显示大小与格式版本"""
        self.list_pak.blockSignals(True)
        self.list_pak.clear()

        src = clean_path(self.edit_src.text())
        if not src or not os.path.isdir(src):
            self.list_pak.blockSignals(False)
            self._update_count()
            self.log(_t("install.invalid_src", path=self.edit_src.text()))
            return

        try:
            names = sorted(
                n for n in os.listdir(src)
                if n.lower().endswith(".pak") and os.path.isfile(os.path.join(src, n))
            )
        except Exception as e:
            self.list_pak.blockSignals(False)
            self.log(_t("install.read_fail", error=e))
            return

        for n in names:
            full = os.path.join(src, n)
            try:
                size = os.path.getsize(full)
            except Exception:
                size = 0
            # R09：空包 / 损坏的半成品不列出，避免被误装进游戏目录。
            if size < EMPTY_PAK_BYTES:
                self.log(f"已隐藏损坏/空包: {n}（{size} 字节）")
                continue
            ver = read_pak_version(full)
            ok_ver = (ver == EXPECTED_PAK_VERSION)
            if ver is None:
                mark = _t("install.unknown_version")
            elif not ok_ver:
                mark = _t("install.bad_version", ver=ver)
            else:
                mark = f"  v{ver}"

            item = QListWidgetItem(f"{n}    {format_size(size)}{mark}")
            item.setData(Qt.ItemDataRole.UserRole, full)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            if not ok_ver:
                # 版本不对或读不出来 —— 标红提醒，但不阻止安装（万一你有别的用途）
                item.setForeground(Qt.GlobalColor.red)
            self.list_pak.addItem(item)

        self.list_pak.blockSignals(False)
        self._update_count()
        self.log(_t("install.found", path=src, count=len(names)))

    # ---------------- 安装 ----------------

    def do_install(self):
        items = self._checked_items()
        if not items:
            QMessageBox.warning(self, _t("msg.tip"), _t("install.none_selected"))
            return

        dst_dir = clean_path(self.edit_dst.text())
        if not dst_dir:
            QMessageBox.warning(self, _t("msg.tip"), _t("install.no_dst"))
            return

        # ★ 安装面板也必须过 boundary 单一网关（R04/R23），不再裸写目录。
        try:
            boundary.register_game_install_root(dst_dir)
            boundary.assert_write_allowed(
                os.path.join(dst_dir, "_probe.pak"), "安装面板：安装 pak")
        except Exception as e:
            QMessageBox.critical(self, _t("msg.error"),
                                 _t("install.boundary_deny", error=e))
            self.log(str(e))
            return

        if not os.path.isdir(dst_dir):
            reply = QMessageBox.question(
                self, _t("install.dir_missing_title"),
                _t("install.dir_missing", path=dst_dir),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes)
            if reply != QMessageBox.StandardButton.Yes:
                return
            try:
                boundary.safe_makedirs(dst_dir, purpose="安装面板创建目录")
                self.log(_t("install.created", path=dst_dir))
            except Exception as e:
                QMessageBox.critical(self, _t("msg.error"),
                                     _t("install.create_fail", error=e))
                return

        move = self.radio_move.isChecked()
        action = (_t("install.action_move") if move
                  else _t("install.action_copy"))

        # 覆盖确认（默认策略是覆盖，但得让你知道会冲掉什么）
        will_overwrite = []
        for it in items:
            src = it.data(Qt.ItemDataRole.UserRole)
            dst = os.path.join(dst_dir, os.path.basename(src))
            if os.path.exists(dst):
                will_overwrite.append(os.path.basename(dst))

        msg = _t("install.overwrite_ask", action=action,
                 count=len(items), path=dst_dir)
        if will_overwrite:
            shown = "\n".join(f"  · {n}" for n in will_overwrite[:10])
            msg += "\n\n" + _t("install.overwrite_warn",
                               count=len(will_overwrite), list=shown)
            if len(will_overwrite) > 10:
                msg += "\n" + _t("install.overwrite_more",
                                 count=len(will_overwrite) - 10)
        msg += "\n\n" + _t("install.overwrite_continue")

        if QMessageBox.question(
                self, _t("install.overwrite_title"), msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            self.log(_t("install.cancelled"))
            return

        # ---- 执行 ----
        ok, fail, skipped = 0, 0, 0
        for it in items:
            src = it.data(Qt.ItemDataRole.UserRole)
            name = os.path.basename(src)
            dst = os.path.join(dst_dir, name)
            backup = None
            had_old = os.path.exists(dst)
            try:
                if had_old:
                    # R13：统一走 boundary.is_writable_target（r+b 试开，贴合 ACL）
                    if not boundary.is_writable_target(dst):
                        # 只读目标 = 用户有意保护，跳过并提示（不改属性、不覆盖）
                        self.log(_t("install.readonly_skip", path=dst))
                        skipped += 1
                        continue
                    backup = backup_before_overwrite(dst, log=self.log)
                    if not backup:
                        # ★ R04 补丁：备份失败就不删旧文件——删了就没法补偿。
                        self.log(_t("install.backup_fail_skip", name=name))
                        fail += 1
                        continue
                    boundary.safe_remove(dst, purpose="安装面板覆盖旧 pak")
                if move:
                    boundary.safe_move(src, dst, purpose="安装面板移动 pak")
                else:
                    boundary.safe_copy2(src, dst, purpose="安装面板复制 pak")
                ok += 1
                self.log(_t("install.ok", action=action, name=name))
            except Exception as e:
                # R04：先删后写中途失败 → 从备份补偿恢复旧 pak，避免留下空洞。
                if had_old and backup and os.path.isfile(backup):
                    try:
                        boundary.safe_copy2(backup, dst,
                                            purpose="安装失败补偿：恢复旧 pak")
                        self.log(_t("install.compensate_ok", name=name))
                    except Exception as e2:
                        self.log(_t("install.compensate_fail", name=name, error=e2))
                fail += 1
                self.log(_t("install.fail", name=name, error=e))

        skip_note = ("\n" + _t("install.readonly_summary", count=skipped)) if skipped else ""
        self.log(_t("install.done", ok=ok, fail=fail) + skip_note)
        QMessageBox.information(
            self, _t("install.done_title"),
            _t("install.done_msg", action=action, ok=ok, fail=fail, path=dst_dir)
            + skip_note)

        if move:
            self.refresh_list()   # 剪切后源目录里的文件没了，刷新一下
