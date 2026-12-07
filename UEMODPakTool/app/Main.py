#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mod 打包工具 - 主程序
"""

import sys
import os
import re
import time
from PyQt6.QtWidgets import (QApplication, QWidget, QFileDialog, QMessageBox,
                             QListWidget, QListWidgetItem, QVBoxLayout,
                             QInputDialog, QDialog, QCheckBox,
                             QTextEdit, QGroupBox, QLabel, QLineEdit, QComboBox)
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from ui_MainUi import Ui_Form123
from mod_scanner import ModScanner, ScannerWorker  # 导入新的扫描器模块
from progress_dialog import ProgressDialog  #导入打包模块

# 路径容错工具（打包和烘焙共用，原来这些函数写在本文件里，抽出去避免重复）
from pathutil import (clean_path, realcase_path, find_subdir, find_file,
                      is_cooked_path, find_cooked_mods, find_cooked_content_root,
                      guess_project_name)
import paths
from settings import FALLBACKS, settings
from cooker import resolve_engine, find_uproject, CookWorker, CookDialog
from installer import InstallDialog
import boundary
from packer import has_path_separator  # R14：合并包名分隔符校验
from pipeline import (install_paks, launch_game, launch_command,
                      validate_launch_command, rollback_entries, restore_backup,
                      backup_current_target, remove_manifest_entry)
from advanced import (ProfileDialog, list_profiles, load_profile, save_profile,
                      delete_profile, AdvancedWorker, AdvancedDialog,
                      profiles_dir, dedupe_items)
from projects import (list_projects, get_active, set_active, add_project,
                      delete_project, active_project_output_dir,
                      project_ini_path)

# 设置文件路径（惰性创建：只有真的改过设置才会生成）
# ★ 所有具体路径都在这个文件里，源码中不保留任何真实路径。
#   本文件已加入 .gitignore，不会上传到 GitHub。
SETTINGS_PATH = settings.ini_path
# 仓库里带的模板（可安全上传），里面只有键名没有真实路径
EXAMPLE_PATH = paths.example_ini_path()


def t(key: str, **kwargs) -> str:
    """取一条界面文案（settings.ini 的 [Texts] 段可覆盖）"""
    return settings.text(key, **kwargs)


# 按钮禁用态统一外观（彩色按钮在 _apply_button_colors 里追加同款规则）
_DISABLED_SS = (
    "QPushButton:disabled{color:#9aa4b2;background:#eef1f5;"
    "border:1px solid #d7dde6;}"
)


# 游戏原始 pak 的命名规则：pakchunk<数字>-<平台>
# 用户打出来的 pak 如果叫这个名字，安装时会覆盖游戏原文件导致游戏损坏，必须拦一下。
# 正则从设置里读，想改判定规则直接改 ini，不用改代码。
def game_pak_name_re():
    """游戏原始 pak 命名规则（按当前项目配置，惰性编译，支持切换后即时生效）"""
    return re.compile(
        settings.get("game_pak_name_pattern") or r"^pakchunk\d+-",
        re.IGNORECASE)


class RollbackDialog(QDialog):
    """回滚窗口：勾选列表形式选择性回滚，逐条显示详细信息。"""

    def __init__(self, entries, parent=None, log=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QHBoxLayout, QPushButton
        self.entries = entries
        self._log = log
        self.setWindowTitle(t("rollback.title"))
        self.setMinimumSize(760, 420)

        root = QVBoxLayout(self)
        tip = QLabel(t("rollback.hint"))
        tip.setWordWrap(True)
        root.addWidget(tip)

        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        root.addWidget(self.list, 1)

        self._rows = []  # (entry, QCheckBox)
        import datetime as _dt
        for e in entries:
            item = QListWidgetItem(self.list)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)  # 勾选交给行内复选框
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(6, 4, 6, 4)
            h.setSpacing(10)

            chk = QCheckBox()
            chk.setObjectName("rb_chk")
            h.addWidget(chk)

            # 详细信息：文件名 / 备份批次 / 时间 / 原位置 / 备份路径 / 大小
            info = QLabel()
            info.setWordWrap(True)
            backup = e.get("backup", "")
            size = ""
            try:
                if backup and os.path.isfile(backup):
                    n = os.path.getsize(backup)
                    size = f"{n / 1024:.1f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.2f} MB"
            except Exception:
                size = "?"
            info.setText(
                "<b>{}</b>　　{}：{}　　{}：{}<br>{}：{}<br>{}：{}".format(
                    e.get("name", ""), t("rollback.col.batch"), e.get("batch", ""),
                    t("rollback.time"), e.get("time", ""),
                    t("rollback.col.target"), e.get("target", ""),
                    t("rollback.col.size"), size))
            info.setToolTip(backup)
            h.addWidget(info, 1)

            row.setLayout(h)
            item.setSizeHint(row.sizeHint())
            self.list.setItemWidget(item, row)
            self._rows.append((e, chk))

        btns = QHBoxLayout()
        b_all = QPushButton(t("rollback.select_all"))
        b_inv = QPushButton(t("rollback.invert"))
        b_do = QPushButton(t("rollback.do"))
        b_close = QPushButton(t("rollback.cancel"))
        b_all.clicked.connect(lambda: self._toggle_all(True))
        b_inv.clicked.connect(self._invert)
        b_do.clicked.connect(self._do_rollback)
        b_close.clicked.connect(self.reject)
        for b in (b_all, b_inv, b_do, b_close):
            btns.addWidget(b)
        btns.addStretch(1)
        root.addLayout(btns)

    def _toggle_all(self, checked):
        for _e, chk in self._rows:
            chk.setChecked(checked)

    def _invert(self):
        for _e, chk in self._rows:
            chk.setChecked(not chk.isChecked())

    def _do_rollback(self):
        chosen = [e for e, chk in self._rows if chk.isChecked()]
        if not chosen:
            QMessageBox.warning(self, t("msg.warning"), t("rollback.none_checked"))
            return
        if QMessageBox.question(
                self, t("rollback.title"),
                t("rollback.ask", count=len(chosen)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        ok = fail = 0
        detail = []
        done_entries = []
        for e in chosen:
            # R07：回滚前先把「当前已装 pak」备份一份，保留回滚后的前进能力。
            cur = e.get("target", "")
            if cur and os.path.isfile(cur):
                backup_current_target(cur, log=self._log)
            done, err = restore_backup(e, log=self._log)
            if done:
                ok += 1
                done_entries.append(e)
                detail.append(t("rollback.item_done", target=e.get("target", "")))
            else:
                fail += 1
                detail.append(t("rollback.item_fail",
                                name=e.get("name", ""), error=err))
        # R07：成功项从 manifest 移除并刷新列表，避免重复点回滚把备份再覆盖一遍。
        for e in done_entries:
            remove_manifest_entry(e, log=self._log)
            for i, (row_e, row_chk) in enumerate(self._rows):
                if row_e is e:
                    item = self.list.item(i)
                    if item is not None:
                        self.list.takeItem(i)
                    self._rows.pop(i)
                    break
        QMessageBox.information(
            self, t("rollback.title"),
            t("rollback.done", ok=ok, fail=fail, detail="\n".join(detail)))
        if fail == 0 and not self._rows:
            self.accept()
        elif fail == 0:
            # 还有剩余条目，留在窗口里让用户继续勾选或关闭
            if self._log:
                self._log(t("rollback.partial_done", ok=ok))


def guess_install_dir() -> str:
    """
    自动探测游戏 MOD 安装目录，找不到返回空字符串。

    候选目录全部来自 settings.ini 的 [Detect] 段（可写多行）。
    源码里不硬编码任何游戏安装路径。
    """
    for d in settings.get_list("install_dir_candidates"):
        if d and os.path.isdir(d):
            return d
    return ""


class ModPackerApp(QWidget, Ui_Form123):
    """Mod 打包工具主窗口"""
    
    def __init__(self):
        super().__init__()
        # 设置界面
        self.setupUi(self)
        # 右栏重排后至少要 620 高，否则「操作」区会被垂直空间压成一条横线
        self.setMinimumSize(720, 620)

        # R05：启动时就把工程根预注册进黑名单，不等待烘焙填充。
        boundary.register_project_hint(settings.get("scan_path", ""))

        # R10：勾选状态只在会话内记忆（按扫描目录分组，不落盘）
        self._mod_check_state = {}
        # R12：扫描转圈 timer
        self._scan_spinner_timer = None
        self._scan_spinner_item = None
        # R19：忙碌时锁住的按钮
        self._busy_buttons = []
        # 必填项门控：任务忙碌 / 扫描中一起参与按钮启用状态计算
        self._busy = False
        self._scan_busy = False
        # 打包安装测试：开头已一次性汇总确认，后续安装/启动环节的确认全部跳过
        self._pipeline_bypass_confirm = False

        # R05：本次会话打包返回的产物清单（绝对路径 -> mtime）。
        # 一键安装只从这份清单里挑 pak，不再按名字盲猜 output 里的陈旧包。
        self._session_paks = {}   # abs_path -> mtime(float)
        self._session_start = time.time()

        # 设置（惰性：文件不存在就走默认值，不创建）
        # 用模块级单例，保证各模块读到的是同一份配置
        self.settings = settings

        # 初始化扫描器
        self.scanner = ModScanner(self)
        
        # 初始化工作线程
        self.scanner_worker = None
        self.cook_dialog = None
        self.adv_dialog = None
        
        # 连接信号与槽
        self.connect_signals()
        
        # 初始化UI状态
        self.init_ui()
        
        # R03：主窗日志区（pythonw 下 print 不可见，必须有界面内日志）
        self._init_log_widget()

        # 记录启动日志
        self.log(t("app.started"))
        if getattr(settings, "last_error", ""):
            self._alert_settings_error()
    
    def _init_log_widget(self):
        """R03：在主窗内放一个只读日志区；run.bat 用 pythonw 时 print 看不见。"""
        if getattr(self, "log_widget", None) is not None:
            return
        self.log_widget = QTextEdit(self)
        self.log_widget.setReadOnly(True)
        self.log_widget.setMaximumHeight(110)
        self.log_widget.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.log_widget.setPlaceholderText("运行日志（同时写入 PakTool2/logs/）")
        layout = getattr(self, "verticalLayout_3", None)
        if layout is not None:
            layout.addWidget(self.log_widget)

    def _alert_settings_error(self):
        """R18：配置读写异常立即提示，不再静默吞掉。"""
        err = getattr(self.settings, "last_error", "")
        if not err:
            return
        print("[SETTINGS ERROR] " + err)
        QMessageBox.warning(self, t("msg.warning"),
                            t("settings.error", error=err))
        self.settings.last_error = ""

    def _save_settings(self) -> bool:
        ok = self.settings.save_if_dirty()
        if not ok and getattr(self.settings, "last_error", ""):
            self._alert_settings_error()
        return ok

    def _set_busy(self, busy: bool):
        """R19：忙碌时锁住操作按钮；解锁时也必须尊重必填项门控。"""
        self._busy = bool(busy)
        self._refresh_action_states()

    # ---------------- 必填项 / 按钮门控 ----------------
    # 红色 * 只打在前 4 个路径 / 名称上；"cmd" 参与门控但不标星
    #（启动命令允许留空，留空时只是「校验 / 启动」两个按钮灰掉）。
    REQUIRED_FIELDS = (
        ("project", "目标工程名", "lineEditProject"),
        ("engine",  "引擎路径",   "lineEditEngine"),
        ("scan",    "ue项目路径", "lineEditpatch"),
        ("install", "游戏MOD目录", "lineEditInstall"),
        ("cmd",     "启动命令",   "lineEditLaunchCmd"),
    )
    FIELD_LABELS = {k: label for k, label, _ in REQUIRED_FIELDS}

    # 按钮 → 它依赖哪些字段（缺任意一个就灰锁）
    ACTION_DEPS = {
        "pushButton_updatalist_2": ("scan",),
        "pushButton_updatalist_4": ("scan",),
        "ButtonCook": ("project", "engine", "scan"),
        "ButtonPack_4": ("project", "scan"),
        "btnOneClick": ("project", "engine", "scan"),
        "btnPipeline": ("project", "engine", "scan", "install"),
        "btnInstallOnly": ("install",),
        "ButtonInstallPanel": ("install",),
        "btnDryRun": ("cmd",),
        "btnLaunch": ("cmd",),
    }

    def _missing_required(self) -> dict:
        """返回 {字段key: 中文名}，只含当前没填的。"""
        missing = {}
        for key, label, attr in self.REQUIRED_FIELDS:
            w = getattr(self, attr, None)
            if w is None or not w.text().strip():
                missing[key] = label
        return missing

    def _default_tip(self, name: str) -> str:
        """按当前模式返回按钮原本的悬停说明（每次刷新重设，不缓存，避免过时）。"""
        adv = self.is_advanced
        if name == "ButtonCook":
            return t("adv.tip_cook_only") if adv else t("tip.cook")
        if name == "ButtonPack_4":
            return (t("adv.tip_pack_only") if adv
                    else "用已烘焙产物打包，不会安装或启动游戏。")
        if name == "btnOneClick":
            return t("adv.tip_pack") if adv else t("tip.oneclick")
        keys = {
            "pushButton_updatalist_2": "tip.validate_ue",
            "pushButton_updatalist_4": "tip.refresh_mods",
            "btnPipeline": "tip.pipeline",
            "btnInstallOnly": "tip.install_only",
            "btnDryRun": "tip.dryrun",
            "btnLaunch": "tip.launch",
            "ButtonInstallPanel": "tip.install_panel",
        }
        return t(keys[name]) if name in keys else ""

    def _refresh_action_states(self):
        """统一按钮门控：必填项缺失 / 任务忙碌 / 扫描中 → 灰色锁定。

        ★ 所有原本直接 setEnabled(True/False) 的地方都要改成调这里，
          否则扫描结束或 _set_busy(False) 会把缺字段锁定的按钮误解锁。
        """
        missing = self._missing_required()
        busy = bool(getattr(self, "_busy", False))
        scanning = bool(getattr(self, "_scan_busy", False))
        for name, deps in self.ACTION_DEPS.items():
            b = getattr(self, name, None)
            if b is None:
                continue
            lack = [self.FIELD_LABELS[d] for d in deps if d in missing]
            reasons = []
            if lack:
                reasons.append(t("ui.locked.missing", fields="、".join(lack)))
            if busy:
                reasons.append(t("ui.locked.busy"))
            if scanning and name == "pushButton_updatalist_4":
                reasons.append(t("ui.locked.scanning"))
            b.setEnabled(not reasons)
            b.setToolTip("\n".join(reasons) if reasons
                         else self._default_tip(name))

    def connect_signals(self):
        """连接所有按钮的点击事件"""
        # 浏览按钮
        self.pushButton_updatalist_3.clicked.connect(self.browse_folder)

        # 引擎路径：浏览 + 失焦后自动纠偏并记住
        self.ButtonEngineBrowse.clicked.connect(self.browse_engine)
        self.lineEditEngine.editingFinished.connect(self.normalize_engine_input)

        # 验证UE项目路径按钮
        self.pushButton_updatalist_2.clicked.connect(self.validate_ue_path)
        
        # 更新MOD列表按钮
        self.pushButton_updatalist_4.clicked.connect(self.update_mod_list)
        
        # 打包按钮
        self.ButtonPack_4.clicked.connect(self.start_packing)

        # 扫描地址输入框：失焦后自动纠偏（补 Content / 去引号 / 统一斜杠）
        self.lineEditpatch.editingFinished.connect(self.normalize_path_input)
        
        # 全选按钮
        self.Button_Allselect.clicked.connect(self.select_all)
        
        # 反选按钮
        self.ButtonNOTselect.clicked.connect(self.invert_selection)

         # 新增：清理临时文件按钮
        self.Button_CleanTemp.clicked.connect(self.clean_temp_files)

        # 局部烘焙按钮
        self.ButtonCook.clicked.connect(self.start_cooking)

        # 安装目录 + 安装面板
        self.ButtonInstallBrowse.clicked.connect(self.browse_install)
        self.lineEditInstall.editingFinished.connect(self.normalize_install_input)
        self.ButtonInstallPanel.clicked.connect(self.open_install_panel)

        # ---- 高级模式（打包配置）----
        if hasattr(self, "ButtonAdvMode"):
            self.ButtonAdvMode.clicked.connect(self.toggle_advanced_mode)
        if hasattr(self, "ButtonAddCfg"):
            self.ButtonAddCfg.clicked.connect(self._safe(self.add_profile))
            self.ButtonDelCfg.clicked.connect(
                self._safe(self.delete_selected_profile))

        # ---- 顶部项目栏：切换 / 添加 / 删除 ----
        if hasattr(self, "comboProject"):
            # 只在用户手动选择时触发（activated），程序化填充不触发
            self.comboProject.activated.connect(
                self._safe(self.on_project_switch))
            self.ButtonAddProject.clicked.connect(
                self._safe(self.add_project_ui))
            self.ButtonDelProject.clicked.connect(
                self._safe(self.del_project_ui))

        # ---- 「一键打包」按钮（烘焙 + 打包）：普通模式、高级模式都有 ----
        # 右侧按钮顺序（上→下）：烘焙 / 仅打包 / 一键打包 / 打包安装测试
        # 普通模式：ButtonCook=局部烘焙 / ButtonPack_4=仅打包 / btnOneClick=一键打包
        # 高级模式：ButtonCook=仅烘焙   / ButtonPack_4=仅打包 / btnOneClick=一键打包
        # 同一个按钮，文案在 toggle_advanced_mode 里按模式换，点击统一走
        # start_quick_pack（它再按模式分派）。
        if hasattr(self, "verticalLayout_2") and hasattr(self, "ButtonPack_4"):
            from PyQt6.QtWidgets import QPushButton
            self.btnOneClick = QPushButton(self)
            self.btnOneClick.setObjectName("btnOneClick")
            self.btnOneClick.setText(t("btn.oneclick"))
            self.btnOneClick.setToolTip(t("tip.oneclick"))
            self.btnOneClick.clicked.connect(self._safe(self.start_quick_pack))
            # 插到「仅打包」(ButtonPack_4) 的下面：烘焙 → 仅打包 → 一键打包
            idx = self.verticalLayout_2.indexOf(self.ButtonPack_4)
            self.verticalLayout_2.insertWidget(idx + 1, self.btnOneClick)
            self.btnOneClick.setVisible(True)  # 普通模式也显示（以前只有高级模式有）

        # ---- 「打包安装测试」按钮（打包→安装→启动游戏）----
        # 独立按钮，不动原有「一键打包」；两模式都显示。
        if hasattr(self, "verticalLayout_2") and hasattr(self, "ButtonPack_4"):
            from PyQt6.QtWidgets import QPushButton
            self.btnPipeline = QPushButton(self)
            self.btnPipeline.setObjectName("btnPipeline")
            self.btnPipeline.setText(t("btn.pipeline"))
            self.btnPipeline.setToolTip(t("tip.pipeline"))
            self.btnPipeline.clicked.connect(self._safe(self.start_pipeline))
            idx = self.verticalLayout_2.indexOf(self.ButtonInstallPanel)
            if idx < 0:
                idx = self.verticalLayout_2.count()
            self.verticalLayout_2.insertWidget(idx, self.btnPipeline)

        # ---- 启动命令（一行 cmd）+ 两个独立按钮 ----
        # 动态插到「安装目录」那行下面，不碰 ui_MainUi.py 生成的结构。
        if hasattr(self, "verticalLayout_3") and hasattr(self, "horizontalLayout_install"):
            from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit
            inst_idx = self.verticalLayout_3.indexOf(self.horizontalLayout_install)

            # 老配置迁移：旧版「游戏exe」+「启动参数」→ 一行命令，不丢已填内容
            cmd = (settings.get("game_launch_cmd") or "").strip()
            if not cmd:
                exe = (settings.get("game_exe_path") or "").strip()
                args = (settings.get("game_launch_args") or "").strip()
                cmd = (exe + (" " + args if args else "")).strip()

            # R02：Pak 引擎选择（自动回退 / UE4 专用 / 引擎自带 / 自定义）
            self.row_pak_exe = QHBoxLayout()
            lbl_pak = QLabel(t("label.pak_exe"))
            self.comboPakExe = QComboBox()
            self.comboPakExe.addItems([t("pak.mode_auto"), t("pak.mode_ue4"),
                                       t("pak.mode_engine"), t("pak.mode_custom")])
            mode = (settings.get("pak_exe_mode") or "auto").strip().lower()
            self.comboPakExe.setCurrentIndex(
                {"auto": 0, "ue4": 1, "engine": 2, "custom": 3}.get(mode, 0))
            self.comboPakExe.setToolTip(t("tip.pak_exe"))
            self.comboPakExe.currentIndexChanged.connect(self._on_pak_mode_changed)
            lbl_pak.setFixedWidth(96)
            lbl_pak.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.row_pak_exe.addWidget(lbl_pak)
            self.row_pak_exe.addWidget(self.comboPakExe, 1)
            # R16 后：这一行没有「浏览」按钮，放同宽占位，让下拉框右端
            # 与上面几行的输入框对齐，右边自然留空。
            pak_tail = QWidget()
            pak_tail.setFixedWidth(self.ButtonEngineBrowse.sizeHint().width())
            self.row_pak_exe.addWidget(pak_tail)
            self.verticalLayout_3.insertLayout(inst_idx + 1, self.row_pak_exe)

            self.row_launch_cmd = QHBoxLayout()
            lbl_cmd = QLabel(t("label.launch_cmd"))
            lbl_cmd.setFixedWidth(96)
            lbl_cmd.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.row_launch_cmd.addWidget(lbl_cmd)
            self.lineEditLaunchCmd = QLineEdit(cmd)
            self.lineEditLaunchCmd.setPlaceholderText(t("ph.launch_cmd"))
            self.lineEditLaunchCmd.setToolTip(t("tip.launch_cmd"))
            self.lineEditLaunchCmd.editingFinished.connect(self._on_launch_cmd_edited)
            self.row_launch_cmd.addWidget(self.lineEditLaunchCmd, 1)
            # R17：试运行按钮紧跟输入框右边，只校验不执行
            self.btnDryRun = QPushButton(t("btn.dryrun"))
            self.btnDryRun.setToolTip(t("tip.dryrun"))
            self.btnDryRun.clicked.connect(self._safe(self.dry_run_launch))
            self.row_launch_cmd.addWidget(self.btnDryRun)
            self.verticalLayout_3.insertLayout(inst_idx + 2, self.row_launch_cmd)

            # 「一键安装」「启动」两个按钮：跟打包安装测试互不干扰
            self.row_launch_btns = QHBoxLayout()
            self.btnInstallOnly = QPushButton(t("btn.install_only"))
            self.btnInstallOnly.setToolTip(t("tip.install_only"))
            self.btnInstallOnly.clicked.connect(self._safe(self.install_only))
            self.btnLaunch = QPushButton(t("btn.launch"))
            self.btnLaunch.setToolTip(t("tip.launch"))
            self.btnLaunch.clicked.connect(self._safe(self.launch_now))
            self.btnOutput = QPushButton(t("btn.output"))
            self.btnOutput.setToolTip(t("tip.output"))
            self.btnOutput.clicked.connect(self._safe(self.open_output_dir))
            self.btnRollback = QPushButton(t("btn.rollback"))
            self.btnRollback.setToolTip(t("tip.rollback"))
            self.btnRollback.clicked.connect(self._safe(self.rollback_ui))
            for b in (self.btnInstallOnly, self.btnLaunch, self.btnOutput, self.btnRollback):
                self.row_launch_btns.addWidget(b)
            self.row_launch_btns.addStretch(1)
            self.verticalLayout_3.insertLayout(inst_idx + 3, self.row_launch_btns)

        # ---- 必填项门控：任一输入框变化就即时刷新按钮可用状态 ----
        for attr in ("lineEditProject", "lineEditEngine", "lineEditpatch",
                     "lineEditInstall", "lineEditLaunchCmd"):
            le = getattr(self, attr, None)
            if le is not None:
                le.textChanged.connect(self._refresh_action_states)

        # ---- R01（P0）：只有「用户手动键入」才算改动，程序化 setText 不算 ----
        # textEdited 只在用户键盘编辑时发出；refresh_ui_from_settings / normalize
        # 里的 setText 不会触发它。closeEvent 因此只需 save_if_dirty()，不会再
        # 把界面上显示的默认值 / 测试假路径当成用户改动写回配置（今日事故根因）。
        for attr, key in (("lineEditProject", "project_name"),
                          ("lineEditEngine", "engine_root"),
                          ("lineEditpatch", "scan_path"),
                          ("lineEditInstall", "install_path"),
                          ("lineEditLaunchCmd", "game_launch_cmd")):
            le = getattr(self, attr, None)
            if le is not None:
                le.textEdited.connect(
                    lambda text, k=key: self.settings.set(k, text))
        # 受管按钮统一禁用态外观；3 个彩色按钮由 _apply_button_colors 追加规则
        colored = {"btnOneClick", "btnPipeline", "btnLaunch"}
        for name in self.ACTION_DEPS:
            b = getattr(self, name, None)
            if b is not None and name not in colored:
                b.setStyleSheet(_DISABLED_SS)

    def _safe(self, fn):
        """
        包一层：槽函数里抛异常时弹窗显示，而不是被 pythonw 静默吞掉。

        ★ 不把 Qt 的 clicked(checked) 参数透传下去 —— 这里包的都是无参槽，
          透传会变成 "takes 1 positional argument but 2 were given"。
        """
        def wrapper(*_a, **_k):
            try:
                return fn()
            except Exception as e:
                import traceback
                QMessageBox.critical(
                    self, t("msg.error"),
                    f"{type(e).__name__}: {e}\n\n"
                    + "\n".join(traceback.format_exc(limit=4).splitlines()[-6:]))
        return wrapper

    # ============ 启动命令 / 一键安装 / 启动 ============

    def _on_pak_mode_changed(self, index: int):
        """R02：记住 UnrealPak 选择模式，并立刻回显当前解析结果。"""
        mode = ["auto", "ue4", "engine", "custom"][max(0, min(3, index))]
        self.settings.set("pak_exe_mode", mode)
        self._save_settings()
        self.log(t("pak.mode_" + mode))
        self.log("UnrealPak: " + self.find_unreal_pak())

    def dry_run_launch(self):
        """R17：只解析/校验启动命令，绝不执行。steam:// 属正常启动方式。"""
        ok, detail = validate_launch_command(self._current_launch_cmd())
        key = "dryrun.ok" if ok else "dryrun.fail"
        msg = t(key, detail=detail)
        self.log(msg.replace("\n", " | "))
        QMessageBox.information(self, t("btn.dryrun"), msg)

    def open_output_dir(self):
        """R13：打开当前项目的产物目录。"""
        out = active_project_output_dir()
        if not out or not os.path.isdir(out):
            self.log(t("pack.src_missing", path=out or "（未设置）"))
            QMessageBox.warning(self, t("msg.warning"),
                                t("pack.src_missing", path=out or "（未设置）"))
            return
        os.startfile(out)
        self.log("打开输出目录: " + out)

    def rollback_ui(self):
        """R07：打开回滚窗口，勾选列表形式选择性回滚，逐条显示详细信息。"""
        entries = rollback_entries()
        if not entries:
            QMessageBox.information(self, t("rollback.title"), t("rollback.empty"))
            return
        dlg = RollbackDialog(entries, self, log=self.log)
        dlg.exec()

    def _on_launch_cmd_edited(self):
        """启动命令输入框失焦：记住"""
        if hasattr(self, "lineEditLaunchCmd"):
            self.settings.set("game_launch_cmd",
                              self.lineEditLaunchCmd.text().strip())

    def _current_launch_cmd(self) -> str:
        """取当前启动命令（顺手落盘，避免改完没失焦就点按钮）"""
        cmd = ""
        if hasattr(self, "lineEditLaunchCmd"):
            cmd = self.lineEditLaunchCmd.text().strip()
        self.settings.set("game_launch_cmd", cmd)
        self._save_settings()
        return cmd

    def install_only(self):
        """一键安装：只装【勾选的 MOD / 配置】对应的 pak，不打包、不启动。

        ★ 绝不扫描整个 output 装全部 —— 没勾选的东西不能被装进去。
          pak 名规则（和打包一致）：普通模式 <MOD名>.pak，合并模式
          <last_merged_name>.pak；高级模式 <配置名>.pak。
        """
        self.log(t("install_only.start"))
        out_dir = active_project_output_dir()
        fallback = self.lineEditInstall.text().strip()

        # 1) 精确算出"该装哪些 pak"：按勾选名单，而不是扫整个 output
        by_dir = {}
        missing = []
        if self.is_advanced:
            profiles = self.get_selected_profiles()
            if not profiles:
                QMessageBox.warning(self, t("msg.warning"), t("adv.none_selected"))
                self.log(t("install_only.none_selected"))
                return
            for p in profiles:
                name = (p.get("name") or "").strip()
                pak = os.path.join(out_dir, name + ".pak") if name else ""
                if not pak or not os.path.isfile(pak):
                    missing.append(name or "（无名配置）")
                    continue
                d = (p.get("install_dir") or "").strip() or fallback
                if not d:
                    self.log(t("pipeline.cfg_no_install_dir", name=name))
                    continue
                by_dir.setdefault(d, []).append(pak)
        else:
            selected = self.get_selected_mods()
            if not selected:
                QMessageBox.warning(self, t("msg.warning"), t("pack.none_selected"))
                self.log(t("install_only.none_selected"))
                return
            if not fallback:
                self.log(t("install_only.no_dir"))
                return
            # 合并模式：勾选的 MOD 都打进一个 <last_merged_name>.pak
            merge = bool(hasattr(self, "checkBoxMerge")
                         and self.checkBoxMerge.isChecked())
            names = ([settings.get("last_merged_name") or FALLBACKS["last_merged_name"]]
                     if merge else selected)
            for name in names:
                pak = os.path.join(out_dir, name + ".pak")
                if not os.path.isfile(pak):
                    missing.append(name)
                    continue
                by_dir.setdefault(fallback, []).append(pak)

        # R05：只装本次会话真实产物 —— 命中 _session_paks（打包返回清单）的直接
        # 采用；否则核对产物 mtime 是否晚于本次会话开始时间，早于它的一律视为
        # 陈旧包跳过，防止 output 残留同名旧包 / 合并名被改时装进非本次产物。
        stale = []
        for d, ps in list(by_dir.items()):
            kept = []
            for pak in ps:
                ap = os.path.normcase(os.path.abspath(pak))
                if ap in getattr(self, "_session_paks", {}):
                    kept.append(pak)
                    continue
                try:
                    fresh = os.path.getmtime(pak) >= getattr(self, "_session_start", 0)
                except Exception:
                    fresh = False
                if fresh:
                    kept.append(pak)
                else:
                    stale.append(os.path.basename(pak))
            if kept:
                by_dir[d] = kept
            else:
                del by_dir[d]
        if stale:
            self.log(t("install_only.stale", mods=", ".join(stale)))

        if missing:
            self.log(t("install_only.missing", mods=", ".join(missing)))
        if not by_dir:
            self.log(t("install_only.no_pak"))
            return
        self.log(t("install_only.found",
                   count=sum(len(v) for v in by_dir.values())))

        if not self._confirm_install(by_dir):
            self.log(t("install.cancelled"))
            return
        self._set_busy(True)
        total_ok = total_skip = total_fail = total_ro = 0
        try:
            for d, ps in by_dir.items():
                self.log(t("pipeline.install_into", path=d))
                o, s, f, _, ro = install_paks(ps, d, log=self.log)
                total_ok += o
                total_skip += s
                total_fail += f
                total_ro += ro
        finally:
            self._set_busy(False)
        # R08：只读跳过与其它 skip 分开汇总单列（不额外弹窗，避免拖慢一条龙）
        self.log(t("install_only.done") + " - " +
                 t("pipeline.install_summary",
                   ok=total_ok, skip=total_skip, fail=total_fail))
        if total_ro:
            self.log(t("install.readonly_summary", count=total_ro))

    def _confirm_install(self, by_dir: dict) -> bool:
        """R04：安装前预览「源 → 目标、覆盖数、只读跳过数」并二次确认。"""
        dirs = "\n".join("  " + d for d in by_dir)
        overwrite = readonly = count = 0
        for d, ps in by_dir.items():
            for p in ps:
                count += 1
                dst = os.path.join(d, os.path.basename(p))
                if os.path.exists(dst):
                    # R13：统一走 boundary.is_writable_target（r+b 试开，贴合 ACL）
                    if not boundary.is_writable_target(dst):
                        readonly += 1
                    else:
                        overwrite += 1
        msg = t("install.ask", count=count, dirs=dirs,
                overwrite=overwrite, readonly=readonly)
        return QMessageBox.question(
            self, t("install.ask_title"), msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def launch_now(self):
        """启动：只执行那一行启动命令，不打包也不安装"""
        cmd = self._current_launch_cmd()
        if not cmd:
            self.log(t("launch.no_cmd"))
            return
        # R17：执行前给摘要确认，steam:// 等协议属正常启动方式
        if QMessageBox.question(
                self, t("btn.launch"), t("launch.ask", cmd=cmd),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            self.log(t("launch.user_cancel"))
            return
        self.log(t("launch.cmd", cmd=cmd))
        ok, msg = launch_command(cmd, log=self.log)
        self.log(t("launch.done") if ok else t("launch.fail", error=msg))

    # ============================ 一键安装 ============================

    def browse_install(self):
        """浏览游戏 MOD 安装目录"""
        folder = QFileDialog.getExistingDirectory(
            self, t("install.browse_dst"),
            self.lineEditInstall.text() or "",
            QFileDialog.Option.ShowDirsOnly)
        if folder:
            self.lineEditInstall.setText(folder)
            self.settings.set("install_path", folder)
            self.log(t("install.dir_selected", path=folder))

    def normalize_install_input(self):
        """安装目录输入框失焦：纠偏 + 记住"""
        raw = self.lineEditInstall.text()
        cleaned = clean_path(raw)
        if cleaned and cleaned != raw.strip():
            self.lineEditInstall.setText(cleaned)
        self.settings.set("install_path", self.lineEditInstall.text())

    def open_install_panel(self):
        """打开安装面板（打包器的内置功能，不是独立程序）"""
        # 来源目录 = 当前项目的打包产物目录（output/<项目名>），两边天然是一套
        pak_dir = active_project_output_dir()
        install_dir = self.lineEditInstall.text().strip()
        if not install_dir:
            QMessageBox.warning(self, t("install.no_dir_title"),
                                t("install.no_dir"))
            return

        dlg = InstallDialog(self, pak_dir=pak_dir, install_dir=install_dir,
                            on_log=self.log)
        dlg.exec()
        # 面板里可能改了安装目录，同步回来并记住
        new_dir = dlg.edit_dst.text().strip()
        if new_dir and new_dir != install_dir:
            self.lineEditInstall.setText(new_dir)
            self.settings.set("install_path", new_dir)

    # ============================ 引擎路径 ============================

    def browse_engine(self):
        """浏览引擎目录"""
        folder = QFileDialog.getExistingDirectory(
            self, t("install.browse_engine"), "", QFileDialog.Option.ShowDirsOnly)
        if folder:
            self.lineEditEngine.setText(folder)
            self.log(t("engine.picked", path=folder))
            self.normalize_engine_input()

    def normalize_engine_input(self):
        """引擎输入框失焦：纠偏 + 记住"""
        raw = self.lineEditEngine.text()
        cleaned = clean_path(raw)
        if cleaned and cleaned != raw.strip():
            self.lineEditEngine.setText(cleaned)

        info = resolve_engine(self.lineEditEngine.text())
        if info["ok"]:
            # 回写成规范写法，让用户看到程序理解成了什么
            if info["root"] and clean_path(info["root"]) != clean_path(self.lineEditEngine.text()):
                self.log(t("engine.autofix",
                           old=self.lineEditEngine.text(), new=info["root"]))
            self.lineEditEngine.setText(info["root"])
            self.settings.set("engine_root", info["root"] or self.lineEditEngine.text().strip())

    def resolve_engine_info(self) -> dict:
        """解析引擎路径，失败时弹窗提示"""
        info = resolve_engine(self.lineEditEngine.text())
        if not info["ok"]:
            QMessageBox.warning(self, t("path.engine_invalid_title"),
                                info["reason"])
            self.log(t("path.engine_invalid_log", reason=info["reason"]))
        return info

    # ============================ 局部烘焙 ============================

    def start_cooking(self):
        """局部烘焙：只烘焙勾选的 MOD（高级模式下是勾选的配置）"""
        self._pipeline_bypass_confirm = False
        if self.is_advanced:
            self.start_advanced(do_pack=False)
            return
        self._start_cook()

    def start_quick_pack(self):
        """一键打包：先局部烘焙，烤完自动接着打包（普通/高级模式共用入口）

        普通模式：烘焙勾选的 MOD → 打包这些 MOD 的产物。
        高级模式：交给 start_advanced，它内部本来就是 烘焙 + 打包 一条龙。
        """
        self._pipeline_bypass_confirm = False  # 独立「一键打包」按钮：恢复逐项确认
        if self.is_advanced:
            self.start_advanced(do_pack=True, do_cook=True)
            return

        self.log(t("oneclick.start", count=len(self.get_selected_mods())))
        self._start_cook(after_cook=self._on_quick_cook_done)

    def _on_quick_cook_done(self, ok: bool, message: str):
        """烘焙结束后的回调 —— 只有烤成功了、且产物确实落到磁盘上，才继续打包"""
        if not ok:
            # 烤失败/被取消都不打包：否则会把上一次的旧产物打进 pak，
            # 包看着正常、进游戏却不生效，比直接报错更难查。
            cancelled = "取消" in (message or "")
            self.log(t("oneclick.cook_cancel") if cancelled
                     else t("oneclick.cook_fail"))
            return
        # ★ 烤完再确认一次产物：既防"引擎说成功、磁盘却没东西"，也防打包分支
        #   因为"还没产物"又回头去烤、陷入反复烘焙的死循环。
        check = self.resolve_paths()
        if not check.get("ok") or check.get("cooked_missing"):
            self.log(t("oneclick.cook_no_output"))
            return
        self.log(t("oneclick.cook_done"))
        # 只打包、不再补烤（allow_autocook=False），避免"烤了还是缺→再烤"死循环。
        if self.is_advanced:
            self.start_advanced(do_pack=True, do_cook=False)
        else:
            self._pack_normal(allow_autocook=False)

    def _start_cook(self, after_cook=None) -> bool:
        """普通模式局部烘焙的实现（start_cooking / start_quick_pack 共用）

        after_cook: 可选回调 (ok, message)，烘焙结束后调用；
                    「一键打包」靠它接上"烤完自动打包"。
        返回 True 表示已经拉起烘焙。
        """
        selected = self.get_selected_mods()
        if not selected:
            QMessageBox.warning(self, t("msg.warning"), t("cook.none_selected"))
            return False

        # 工程路径 → 定位 .uproject 和 Content\Mods
        info = self.resolve_paths()
        if not info["ok"]:
            # 只写日志不弹窗（2026-12-07 时空要求：路径无效不打断成弹窗）
            self.log(t("path.invalid_log", reason=info["reason"]))
            return False

        # .uproject 是烘焙命令必须的
        uproject = find_uproject(info["scan_dir"]) or find_uproject(
            os.path.dirname(info["scan_dir"]))
        if not uproject:
            QMessageBox.critical(
                self, t("cook.no_uproject_title"),
                t("cook.no_uproject", path=info["scan_dir"]))
            return False

        eng = self.resolve_engine_info()
        if not eng["ok"]:
            return False

        # 烘焙目标 = 工程 Content\Mods\<MOD名>（不是已烘焙目录！）
        content_dir = info["scan_dir"]
        mods_dir = os.path.join(content_dir, "Mods")
        cook_dirs = []
        missing = []
        for mod in selected:
            d = os.path.join(mods_dir, mod)
            if os.path.isdir(d):
                cook_dirs.append(d)
            else:
                missing.append(mod)
        if missing:
            QMessageBox.warning(
                self, t("cook.mods_missing_title"),
                t("cook.mods_missing", mods=", ".join(missing)))
            return False

        # 期望产出：Saved\Cooked\Windows\<工程名>\Content\Mods\<MOD名>
        expected = {}
        for mod in selected:
            expected[mod] = os.path.join(info["source_root"], mod)

        self.log(t("cook.start", count=len(selected), mods=", ".join(selected)))
        self.log(t("cook.project_file", path=uproject))
        self.log(t("cook.target", path=mods_dir))

        worker = CookWorker(eng["cmd"], uproject, cook_dirs, expected)
        self.cook_dialog = CookDialog(worker, self, on_done=after_cook)
        self._set_busy(True)
        self.cook_dialog.destroyed.connect(lambda *_a: self._set_busy(False))
        self.cook_dialog.show()

        # 用到了引擎，算是有东西要记
        self.settings.set("engine_root", eng["root"] or self.lineEditEngine.text().strip())
        self._save_settings()
        return True

    # ============================ 高级模式 ============================
    #
    # 普通模式只能一层一层按 Content\Mods\<MOD名> 打包；高级模式放开限制，
    # 让你指定 Content 下任意目录 / 资产，一行行存成"打包配置"，
    # 点打包时先局部烘焙这些内容，再每个配置打成一个 pak。
    #
    # ★ pak 内路径保持资产在 Content 下的原始相对结构，包名只做输出文件名。

    @property
    def is_advanced(self) -> bool:
        """当前是否处于高级模式"""
        return bool(hasattr(self, "ButtonAdvMode")
                    and self.ButtonAdvMode.isChecked())

    def toggle_advanced_mode(self):
        """切换普通 / 高级模式"""
        adv = self.is_advanced
        try:
            self.stackPages.setCurrentIndex(1 if adv else 0)
        except Exception:
            pass

        # 按钮标题跟着变，让用户知道点下去会去哪
        self.ButtonAdvMode.setText(t("btn.simple") if adv else t("btn.advanced"))

        # 高级模式下这三个没意义了（列表里已经不是 MOD 了；
        # 合并包名只属于普通模式合并打包，高级模式每个配置有自己的产物名）
        self.checkBoxMerge.setVisible(not adv)
        if hasattr(self, "lineEditMergedName"):
            self.lineEditMergedName.setVisible(not adv)
        self.pushButton_updatalist_4.setVisible(not adv)

        if adv:
            self.ButtonCook.setText(t("adv.btn_cook_only"))
            self.ButtonCook.setToolTip(t("adv.tip_cook_only"))
            self.ButtonPack_4.setText(t("adv.btn_pack_only"))
            self.ButtonPack_4.setToolTip(t("adv.tip_pack_only"))
            if hasattr(self, "btnOneClick"):
                # 高级模式的「一键打包」= 烤勾选配置里的目录/资产 + 每个配置一个 pak
                self.btnOneClick.setText(t("adv.btn_pack"))
                self.btnOneClick.setToolTip(t("adv.tip_pack"))
                self.btnOneClick.setVisible(True)
            self.refresh_profile_list()
        else:
            self.ButtonCook.setText(t("btn.cook"))
            self.ButtonCook.setToolTip(t("tip.cook"))
            self.ButtonPack_4.setText(t("btn.pack"))
            self.ButtonPack_4.setToolTip("")
            if hasattr(self, "btnOneClick"):
                # 普通模式的「一键打包」= 烤勾选的 MOD + 打成一个/多个 pak
                self.btnOneClick.setText(t("btn.oneclick"))
                self.btnOneClick.setToolTip(t("tip.oneclick"))
                self.btnOneClick.setVisible(True)

        self.log(t("adv.mode_switched",
                   mode=t("btn.advanced") if adv else t("btn.simple")))
        # 模式变了：按钮的悬停说明和可用性都跟着刷新
        self._refresh_action_states()

    def current_list_widget(self):
        """当前页对应的列表控件（全选/反选用）"""
        if self.is_advanced and hasattr(self, "listProfiles"):
            return self.listProfiles
        return getattr(self, "mod_list_widget", None)

    # ---------------- 配置列表 ----------------

    def refresh_profile_list(self):
        """重新读取打包配置目录（每行右侧带自己的「编辑」按钮）"""
        from PyQt6.QtWidgets import QHBoxLayout, QPushButton
        if not hasattr(self, "listProfiles"):
            return
        selected = set(p.get("name", "")
                       for p in self.get_selected_profiles())
        self.listProfiles.blockSignals(True)
        self.listProfiles.clear()

        profiles = []
        try:
            profiles = list_profiles()
        except Exception as e:
            self.log(t("adv.load_fail", error=e))

        if not profiles:
            item = QListWidgetItem(t("adv.list_empty"))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.listProfiles.addItem(item)
        else:
            for p in profiles:
                name = p["name"]
                full = load_profile(name) or {}
                items = dedupe_items(full.get("items", []))[0]
                note = (full.get("note") or "").strip()
                label = (t("adv.profile_item_note", name=name,
                           count=len(items), note=note) if note
                         else t("adv.profile_item", name=name,
                                count=len(items)))

                # 一行 = 勾选框 + 配置说明 + 这一行自己的编辑按钮
                row = QWidget(self.listProfiles)
                h = QHBoxLayout(row)
                h.setContentsMargins(4, 2, 4, 2)
                h.setSpacing(4)
                chk = QCheckBox(row)
                chk.setObjectName("cfg_chk")
                chk.setChecked(name in selected)
                txt = QLabel(label, row)
                edit_btn = QPushButton(t("btn.edit_cfg"), row)
                edit_btn.setObjectName("cfg_edit")
                edit_btn.setFixedWidth(46)
                edit_btn.setToolTip(t("btn.edit_cfg"))
                edit_btn.clicked.connect(
                    lambda _checked=False, n=name: self.edit_profile_by_name(n))
                h.addWidget(chk)
                h.addWidget(txt, 1)
                h.addWidget(edit_btn)

                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, full)
                item.setData(Qt.ItemDataRole.UserRole + 1, name)
                item.setData(Qt.ItemDataRole.UserRole + 2, "cfg")
                item.setSizeHint(row.sizeHint())
                self.listProfiles.addItem(item)
                self.listProfiles.setItemWidget(item, row)

        self.listProfiles.blockSignals(False)

    def get_selected_profiles(self) -> list:
        """勾选的打包配置（完整 dict）"""
        out = []
        if not hasattr(self, "listProfiles"):
            return out
        for i in range(self.listProfiles.count()):
            item = self.listProfiles.item(i)
            if item.data(Qt.ItemDataRole.UserRole + 2) == "cfg":
                row = self.listProfiles.itemWidget(item)
                chk = row.findChild(QCheckBox, "cfg_chk") if row else None
                checked = bool(chk and chk.isChecked())
            else:
                checked = item.checkState() == Qt.CheckState.Checked
            if not checked:
                continue
            data = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(data, dict):
                out.append(data)
        return out

    # ---------------- 上下文 ----------------

    def _profile_context_minimal(self) -> dict:
        """对话框用的最小上下文：Content 目录 + 已烘焙目录（可能还没生成）"""
        content_dir = ""
        info = self.resolve_paths()
        if info["ok"]:
            content_dir = info["scan_dir"]
        if not content_dir:
            content_dir = clean_path(self.lineEditpatch.text())
        cooked_root = ""
        if content_dir:
            # ★ 必须传工程名：Cooked\Windows 下面同时有 <工程名>\Content 和
            #   Engine\Content，不指定就会拿到引擎产物，后面打包全部错位。
            pname = guess_project_name(os.path.dirname(content_dir))
            cooked_root = (find_cooked_content_root(content_dir, pname)
                           or find_cooked_content_root(
                               os.path.dirname(content_dir), pname)
                           or self._guess_cooked_content_root(content_dir))
        return {"content_dir": content_dir, "cooked_root": cooked_root}

    @staticmethod
    def _guess_cooked_content_root(content_dir: str) -> str:
        r"""
        还没烘焙过时，预先推算"烤完会在哪"：
            <工程根>\Saved\Cooked\Windows\<工程名>\Content

        ★ <工程名> 必须取 .uproject 的名字（如 HalfSword），不是工程文件夹名
          （如 HalfSwordBP）——引擎是按 uproject 名建那一层的。猜成文件夹名
          会对着一个永远不会出现的目录验产物，表现就是"烤了却说没烤出来"。
          推断不出 .uproject 时才退回文件夹名。
        """
        project_root = os.path.dirname(content_dir)
        pname = guess_project_name(project_root) or os.path.basename(project_root)
        return os.path.join(project_root, "Saved", "Cooked", "Windows",
                            pname, "Content")

    @staticmethod
    def _guess_cooked_mods(content_dir: str) -> str:
        """还没烘焙过时，推算"烤完的 Mods 会在哪"（= 已烘焙 Content + Mods）"""
        return os.path.join(
            ModPackerApp._guess_cooked_content_root(content_dir), "Mods")

    def _profile_context(self) -> dict:
        """高级模式烘焙/打包所需的上下文。失败时 ok=False（已写日志提示）"""
        info = self.resolve_paths()
        if not info["ok"]:
            # 只写日志不弹窗（2026-12-07 时空要求：路径无效不打断成弹窗）
            self.log(t("path.invalid_log", reason=info["reason"]))
            return {"ok": False}

        content_dir = info["scan_dir"]
        if not content_dir or not os.path.isdir(content_dir):
            QMessageBox.warning(self, t("msg.warning"), t("adv.no_content_dir"))
            return {"ok": False}

        uproject = find_uproject(content_dir) or find_uproject(
            os.path.dirname(content_dir))
        if not uproject:
            QMessageBox.critical(self, t("cook.no_uproject_title"),
                                 t("cook.no_uproject", path=content_dir))
            return {"ok": False}

        eng = self.resolve_engine_info()
        if not eng["ok"]:
            return {"ok": False}

        # 已烘焙产物的 Content 目录 —— 真正的打包源
        cooked = (find_cooked_content_root(content_dir)
                  or find_cooked_content_root(os.path.dirname(content_dir)))

        return {
            "ok": True,
            "content_dir": content_dir,
            "cooked_content_root": cooked or
                self._guess_cooked_content_root(content_dir),
            "uproject": uproject,
            "engine_cmd": eng["cmd"],
            "info": info,
        }

    # ---------------- 配置的增删改 ----------------

    def add_profile(self):
        """新建打包配置"""
        ctx = self._profile_context_minimal()
        if not ctx["content_dir"]:
            QMessageBox.warning(self, t("msg.warning"),
                                t("adv.no_content_dir"))
            return
        existing = [p["name"] for p in list_profiles()]
        dlg = ProfileDialog(self, ctx["content_dir"], self.get_project_name(),
                            ctx["cooked_root"], existing_names=existing)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            path = save_profile(dlg.get_profile())
            self.log(t("adv.saved", path=path))
        except Exception as e:
            QMessageBox.critical(self, t("msg.error"), str(e))
            return
        self.refresh_profile_list()

    def edit_profile_by_name(self, name: str):
        """配置列表行内「编辑」按钮：直接编辑该行，不依赖勾选状态。"""
        full = load_profile(name)
        if not full:
            QMessageBox.warning(self, t("msg.warning"),
                                str(t("adv.load_fail", error=name)))
            return
        ctx = self._profile_context_minimal()
        dlg = ProfileDialog(self, ctx["content_dir"], self.get_project_name(),
                            ctx["cooked_root"], profile=full)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            path = save_profile(dlg.get_profile())
            self.log(t("adv.saved", path=path))
        except Exception as e:
            QMessageBox.critical(self, t("msg.error"), str(e))
            return
        self.refresh_profile_list()

    def delete_selected_profile(self):
        """删除勾选的配置（只删配置文件，不动工程内容）"""
        selected = self.get_selected_profiles()
        if not selected:
            QMessageBox.information(self, t("msg.tip"),
                                    t("adv.select_one_to_delete"))
            return
        names = [p.get("name", "") for p in selected]
        if QMessageBox.question(
                self, t("adv.del_confirm_title"),
                t("adv.del_confirm", name=", ".join(names)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        # R11：删除失败必须报出来，不再静默吞错
        failed = []
        for n in names:
            try:
                if not delete_profile(n):
                    failed.append(n)
            except Exception as e:
                self.log(str(e))
                failed.append(n)
        if failed:
            QMessageBox.warning(self, t("msg.warning"),
                                t("profile.delete_fail",
                                  names=", ".join(failed)))
            self.log(t("profile.delete_fail", names=", ".join(failed)))
        else:
            self.log(t("profile.delete_ok", names=", ".join(names)))
        self.refresh_profile_list()

    # ---------------- 打包安装测试：打包 → 安装 → 启动游戏 ----------------

    def _pipeline_collect_plan(self):
        """收集「打包安装测试」将要做的全部内容，供一次性汇总确认。

        返回 (lines: list[str], ok: bool)。ok=False 表示缺关键项、不该开始。
        """
        lines = []
        lines.append(t("pipeline.confirm_mode",
                       mode=t("btn.advanced") if self.is_advanced else "普通模式"))

        # 预判 pak 目标 → 目录，用于覆盖/只读统计
        targets = []  # (pak 名, 安装目录)
        if self.is_advanced:
            profiles = self.get_selected_profiles()
            if not profiles:
                QMessageBox.warning(self, t("msg.warning"), t("adv.none_selected"))
                return lines, False
            names = [(p.get("name") or "").strip() for p in profiles]
            lines.append(t("pipeline.confirm_targets",
                           count=len(names), mods=", ".join(names)))
            for p, name in zip(profiles, names):
                d = (p.get("install_dir") or "").strip()
                if d and name:
                    targets.append((name + ".pak", d))
                elif re.match(r"^pakchunk0-", name, re.IGNORECASE):
                    lines.append(t("pipeline.confirm_chunk0", name=name))
        else:
            mods = self.get_selected_mods()
            if not mods:
                QMessageBox.warning(self, t("msg.warning"), t("pack.none_selected"))
                return lines, False
            merge = bool(hasattr(self, "checkBoxMerge") and self.checkBoxMerge.isChecked())
            if merge:
                mname = (self.lineEditMergedName.text().strip()
                         if hasattr(self, "lineEditMergedName") else "")
                mname = mname or FALLBACKS["last_merged_name"]
                # R14：合并名带路径分隔符 → 不该开始
                if has_path_separator(mname):
                    lines.append(t("pipeline.err_merged_name", name=mname))
                    return lines, False
                lines.append(t("pipeline.confirm_merged", name=mname))
                install_dir = self.lineEditInstall.text().strip()
                if install_dir:
                    targets.append((mname + ".pak", install_dir))
            else:
                lines.append(t("pipeline.confirm_targets",
                               count=len(mods), mods=", ".join(mods)))
                install_dir = self.lineEditInstall.text().strip()
                for m in mods:
                    if install_dir:
                        targets.append((m + ".pak", install_dir))

        project = self.get_project_name()
        if project:
            lines.append(t("pipeline.confirm_project", project=project))

        dirs = sorted({d for _n, d in targets})
        if dirs:
            lines.append(t("pipeline.confirm_install", dirs="\n    ".join(dirs)))
        else:
            lines.append(t("pipeline.confirm_install", dirs="（未配置安装目录，将只打包）"))

        overwrite = readonly = 0
        for name, d in targets:
            dst = os.path.join(d, name)
            if os.path.exists(dst):
                # R13：统一走 boundary.is_writable_target（r+b 试开，贴合 ACL）
                if not boundary.is_writable_target(dst):
                    readonly += 1
                else:
                    overwrite += 1
        if overwrite:
            lines.append(t("pipeline.confirm_overwrite", overwrite=overwrite))
        if readonly:
            lines.append(t("pipeline.confirm_readonly", readonly=readonly))

        cmd = self._current_launch_cmd()
        if cmd:
            lines.append(t("pipeline.confirm_launch", cmd=cmd))
        else:
            lines.append(t("pipeline.confirm_nolaunch"))
        return lines, True

    def start_pipeline(self):
        """一键：打包 → 把刚打出的 pak 装进游戏 → 启动游戏。

        ★ 只在开头弹一个汇总确认框，列出本次所有待确认内容；
          确认后一路跑到底（安装/启动不再逐项弹窗），完成后进度窗自动关闭。
        普通模式：用现有打包流程，装到「游戏MOD目录」（全局 install_path）。
        高级模式：每个打包配置用自己的「安装位置」，逐配置安装。
        任何一步失败就停下，绝不拿旧产物安装/启动。
        """
        self.log(t("pipeline.start"))
        # 记住启动命令，避免用户改了输入框没失焦就点按钮
        self._current_launch_cmd()

        lines, ok = self._pipeline_collect_plan()
        if not ok:
            return
        msg = t("pipeline.confirm", body="\n".join(lines))
        if QMessageBox.question(
                self, t("pipeline.confirm_title"), msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            self.log(t("pipeline.confirm_cancelled"))
            return

        # 汇总已确认：后续安装/启动环节的二次确认全部跳过，直到本次流程结束。
        self._pipeline_bypass_confirm = True

        if self.is_advanced:
            # 高级模式：AdvancedWorker 完成后回调 on_done(packed)
            self.start_advanced(do_pack=True, do_cook="auto",
                                on_packed=self._pipeline_adv_done)
        else:
            # 普通模式：ProgressDialog 完成后回调 on_finished(ok, pak_paths)
            self.start_packing(on_packed=self._pipeline_normal_done)

    def _pipeline_normal_done(self, ok: bool, pak_paths: list):
        """普通模式打包完成：装到全局「游戏MOD目录」，再启动游戏"""
        if not ok or not pak_paths:
            self._pipeline_bypass_confirm = False
            self.log(t("pipeline.pack_failed" if not ok else t("pipeline.no_pak")))
            return
        self.log(t("pipeline.pack_done", count=len(pak_paths)))
        install_dir = self.lineEditInstall.text().strip()
        if not install_dir:
            self.log(t("install.no_dir"))
            return
        self._pipeline_finish_install_and_launch(
            [(p, install_dir) for p in pak_paths])

    def _pipeline_adv_done(self, packed: list):
        """高级模式打包完成：逐配置按各自的安装位置装，再启动游戏"""
        if not packed:
            self._pipeline_bypass_confirm = False
            self.log(t("pipeline.pack_failed"))
            return
        self.log(t("pipeline.pack_done", count=len(packed)))
        pairs = []
        for name, pak_path, install_dir in packed:
            install_dir = (install_dir or "").strip()
            if not install_dir:
                self.log(t("pipeline.cfg_no_install_dir", name=name))
                continue
            pairs.append((pak_path, install_dir))
        self._pipeline_finish_install_and_launch(pairs)

    def _pipeline_finish_install_and_launch(self, pairs: list):
        """安装（可多目标目录）→ 全部装完再启动游戏。

        开头已经一次性汇总确认过，这里除致命错误外不再弹窗打断用户。
        """
        bypass = self._pipeline_bypass_confirm
        try:
            if not pairs:
                self.log(t("pipeline.no_pak"))
                return

            # 按安装目录分组：同一目录的 pak 一起装，少写几次日志
            by_dir = {}
            for pak, install_dir in pairs:
                by_dir.setdefault(install_dir, []).append(pak)

            # R04：安装前预览 + 二次确认（打包安装测试在开头已汇总确认）
            if not bypass and not self._confirm_install(by_dir):
                self.log(t("install.cancelled"))
                return

            self._set_busy(True)
            total_ok = total_skip = total_fail = total_ro = 0
            try:
                for install_dir, paks in by_dir.items():
                    self.log(t("pipeline.install_into", path=install_dir))
                    o, s, f, _installed, ro = install_paks(paks, install_dir, log=self.log)
                    total_ok += o
                    total_skip += s
                    total_fail += f
                    total_ro += ro
            finally:
                self._set_busy(False)
            self.log(t("pipeline.install_summary",
                       ok=total_ok, skip=total_skip, fail=total_fail))
            # R08：只读跳过单独汇总单列，不额外弹窗（开头已一次性汇总确认）
            if total_ro:
                self.log(t("install.readonly_summary", count=total_ro))

            # R08：部分失败由用户决定是否仍启动（打包安装测试已汇总确认则直接继续）
            if total_fail > 0 and not bypass:
                if QMessageBox.question(
                        self, t("install.partial_title"),
                        t("install.partial_ask", ok=total_ok, skip=total_skip,
                          fail=total_fail),
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    self.log(t("launch.user_cancel"))
                    return

            if total_ok == 0:
                self.log(t("pipeline.install_none"))
                return

            cmd = self._current_launch_cmd()
            if not cmd:
                self.log(t("pipeline.no_exe"))
                return
            # R17：执行前确认摘要（打包安装测试已汇总确认则直接执行）
            if not bypass and QMessageBox.question(
                    self, t("btn.launch"), t("launch.ask", cmd=cmd),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                self.log(t("launch.user_cancel"))
                return
            ok, msg = launch_command(cmd, log=self.log)
            if ok:
                self.log(t("pipeline.done"))
            else:
                self.log(msg)
        finally:
            # 本次流程（含失败/取消）结束，恢复逐项确认
            self._pipeline_bypass_confirm = False

    # ---------------- 一键：烘焙 + 打包 ----------------

    def start_advanced(self, do_pack: bool = True, do_cook: bool = True,
                       on_packed=None):
        """高级模式打包。

        do_cook=True   先局部烘焙选中配置里的目录/资产，再打包（默认/一键打包）
        do_cook=False  跳过烘焙，直接把已烘焙产物打成 pak
        do_cook="auto" 产物齐就直打、缺就从 Content 补烤（「打包」按钮用）
        do_pack=False  只烘焙不打包（仅烘焙）
        """
        profiles = self.get_selected_profiles()
        if not profiles:
            QMessageBox.warning(self, t("msg.warning"), t("adv.none_selected"))
            return

        # ★ R06：高级模式允许覆盖同名 pak；仅对 chunk0 单独二次确认。
        #   打包安装测试已在开头汇总确认里提示过，这里不再重复弹窗。
        for p in profiles if not self._pipeline_bypass_confirm else []:
            name = (p.get("name") or "").strip()
            if name and re.match(r"^pakchunk0-", name, re.IGNORECASE):
                if QMessageBox.warning(
                        self, t("namecheck.title"),
                        t("namecheck.chunk0", name=name),
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    self.log(t("namecheck.chunk0_cancel"))
                    return

        ctx = self._profile_context()
        if not ctx["ok"]:
            return

        project_name = self.get_project_name()

        worker_ctx = {
            "content_dir": ctx["content_dir"],
            "cooked_content_root": ctx["cooked_content_root"],
            "uproject": ctx["uproject"],
            "engine_cmd": ctx["engine_cmd"],
            "project_name": project_name,
            "pack": do_pack,
            "do_cook": do_cook,
            "silence_timeout": int(settings.get("precise_silence_timeout") or 0),
            "max_timeout": int(settings.get("precise_max_timeout") or 0),
            # 实验性的 -map= 精确模式，默认关（详见 advanced.py 顶部说明）
            "precise_mode": settings.get("precise_map_mode", "0").strip()
                            in ("1", "true", "yes", "on"),
            "pack_config": {
                "output_dir": active_project_output_dir(),
                "temp_dir": paths.TEMP_DIR,
                "unreal_pak_path": self.find_unreal_pak(),
                "project_name": project_name,
            },
        }

        # R05：高级模式完成回调里记录本次产物 packed=[(name, path, dir), ...]
        def _adv_record_and_done(packed):
            self._record_session_paks(
                [p[1] for p in (packed or [])
                 if isinstance(p, (list, tuple)) and len(p) >= 2])
            if on_packed:
                return on_packed(packed)
            return None

        self.log(t("adv.start", count=len(profiles)))
        worker = AdvancedWorker(worker_ctx, profiles)
        # ★ R01：只认显式传入的回调（打包安装测试 / start_packing 转交）。
        #   一键打包不会带回调，也就不会偷偷安装+启动。
        self.adv_dialog = AdvancedDialog(
            worker, self, on_done=self._finish_cb(self._once(_adv_record_and_done)),
            quiet=bool(self._pipeline_bypass_confirm))
        self._set_busy(True)
        self.adv_dialog.destroyed.connect(lambda *_a: self._set_busy(False))
        self.adv_dialog.show()

        self.settings.set("engine_root", self.lineEditEngine.text().strip())
        self._save_settings()

    # ============================ pak 命名保护 ============================

    def check_pak_name(self, name: str, allow_rename: bool = True) -> str:
        """
        检查 pak 名字会不会和游戏原始 pak 撞车。

        命中 pakchunk<数字>- 这种命名就弹警告，要求改名；
        用户也可以坚持用原名（不拦死）。

        参数:
            name:        要检查的 pak 名
            allow_rename: 是否允许改名。分别打包时 pak 名必须等于 MOD 名
                          （否则对不上源目录），所以那种情况只警告不改名。

        返回：最终要用的名字；用户取消则返回 None
        """
        if not name or not game_pak_name_re().match(name):
            return name
        # 打包安装测试已在开头汇总确认，命名风险不再逐项弹窗；普通打包按钮照旧。
        if self._pipeline_bypass_confirm:
            self.log(t("namecheck.forced", name=name))
            return name

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(t("namecheck.title"))
        box.setText(t("namecheck.text", name=name))

        if allow_rename:
            box.setInformativeText(t("namecheck.rename_hint", name=name))
            btn_rename = box.addButton(t("namecheck.btn_rename"),
                                       QMessageBox.ButtonRole.AcceptRole)
        else:
            box.setInformativeText(t("namecheck.norename_hint"))
            btn_rename = None
        btn_force = box.addButton(t("namecheck.btn_force"),
                                  QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton(t("namecheck.btn_cancel"),
                                   QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_rename or btn_cancel)
        box.exec()

        clicked = box.clickedButton()
        if btn_rename is not None and clicked is btn_rename:
            new_name, ok = QInputDialog.getText(
                self, t("namecheck.rename_title"), t("namecheck.rename_prompt"),
                text=f"MOD_{name}")
            if not ok or not new_name.strip():
                return None
            new_name = new_name.strip()
            self.log(t("namecheck.renamed", old=name, new=new_name))
            return new_name
        if clicked is btn_force:
            self.log(t("namecheck.forced", name=name))
            return name
        return None

    def init_ui(self):
        """初始化UI状态"""
        # 设置窗口标题（文案来自 texts / settings.ini）
        self.setWindowTitle(t("app.title"))

        # 引擎路径：只从设置里读，没配过就留空等用户填
        saved_engine = self.settings.get("engine_root", "")
        if saved_engine:
            self.lineEditEngine.setText(saved_engine)

        # 扫描地址：只从设置里读，没配过就留空等用户填
        saved_scan = self.settings.get("scan_path", "")
        if saved_scan and os.path.exists(saved_scan):
            self.lineEditpatch.setText(saved_scan)

        # 目标工程名：优先用记住的值，没记过就用内置兜底
        if hasattr(self, 'lineEditProject'):
            saved_project = self.settings.get("project_name")
            if saved_project:
                self.lineEditProject.setText(saved_project)
            elif not self.lineEditProject.text().strip():
                self.lineEditProject.setText(FALLBACKS["project_name"])

        # 安装目录：优先用记住的值，否则自动探测游戏目录
        if hasattr(self, 'lineEditInstall'):
            saved_install = self.settings.get("install_path")
            if saved_install:
                self.lineEditInstall.setText(saved_install)
            else:
                guessed = guess_install_dir()
                if guessed:
                    self.lineEditInstall.setText(guessed)
                    self.log(t("install.autodetect", path=guessed))
        # R16：合并包名输入框（可配置并保留；改完失焦即落盘）
        if hasattr(self, "lineEditMergedName"):
            self.lineEditMergedName.setText(
                self.settings.get("last_merged_name") or FALLBACKS["last_merged_name"])
            self.lineEditMergedName.editingFinished.connect(self._on_merged_name_edited)

        # 初始化 MOD 列表控件
        self.initialize_mod_list()

        # 高级模式的配置列表也先把内容读进来（切过去就有东西）
        try:
            self.refresh_profile_list()
        except Exception:
            pass

        self.update_mod_list()

        # 顶部项目栏：刷新下拉并选中当前项目
        self.refresh_project_combo()

        # R19/R20：统一间距、右侧按钮栏成组、主操作配色
        for name in ("verticalLayout_2", "verticalLayout_3"):
            layout = getattr(self, name, None)
            if layout is not None:
                layout.setContentsMargins(10, 10, 10, 10)
                layout.setSpacing(6)
        self._build_action_group()
        self._apply_button_colors()

        # R14：高级配置列表也加子串搜索框
        if hasattr(self, "listProfiles") and not hasattr(self, "cfg_filter"):
            self.cfg_filter = QLineEdit()
            self.cfg_filter.setPlaceholderText(t("adv.filter_ph"))
            self.cfg_filter.textChanged.connect(self.filter_profile_list)
            parent = self.listProfiles.parentWidget()
            lay = parent.layout() if parent is not None else None
            idx = lay.indexOf(self.listProfiles) if lay is not None else -1
            if idx >= 0:
                lay.insertWidget(idx, self.cfg_filter)

        # 所有控件就位后，按必填项状态统一刷新一次按钮可用性
        self._refresh_action_states()

    def _build_action_group(self):
        """右侧栏：整栏固定 208px；工具 / 选项 / 操作三块，主操作 2×2。

        ★ 上一版把 4 个主操作塞进 QGroupBox 后被垂直空间压成一条横线
          （group 高度≈0，按钮实际看不见，就是"操作栏一团"的根因）。
          这一版改为：固定宽容器 + 紧凑网格 + 末尾 stretch，
          不再依赖 QGroupBox 的自动高度，也不会被输入框撑宽。
        """
        from PyQt6.QtWidgets import (QGridLayout, QHBoxLayout, QFrame,
                                    QVBoxLayout)
        if getattr(self, "_action_group", None) is not None:
            return
        if not (hasattr(self, "verticalLayout_2")
                and hasattr(self, "ButtonPack_4")
                and hasattr(self, "btnOneClick")):
            return

        RIGHT_W = 208
        old_lay = self.verticalLayout_2
        host = getattr(self, "horizontalLayout_2", None)
        if host is None:
            return

        # 1) 旧右栏布局从主布局里摘下来，控件对象全部保留
        for i in range(host.count() - 1, -1, -1):
            item = host.itemAt(i)
            if item is not None and item.layout() is old_lay:
                host.takeAt(i)
                break
        while old_lay.count():
            old_lay.takeAt(0)

        # 2) 固定宽容器 —— 这才是"右栏固定宽度"的真正保证
        panel = QWidget(self)
        panel.setObjectName("rightPanel")
        panel.setFixedWidth(RIGHT_W)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        def btn(name):
            return getattr(self, name, None)

        def grid(buttons, row_h):
            g = QGridLayout()
            g.setContentsMargins(0, 0, 0, 0)
            g.setHorizontalSpacing(6)
            g.setVerticalSpacing(6)
            for i, b in enumerate(buttons):
                if b is None:
                    continue
                b.setMinimumHeight(row_h)
                g.addWidget(b, i // 2, i % 2)
            return g

        # 3) 工具 2×2：高级模式 / 清理 / 更新列表 / 安装面板
        lay.addLayout(grid([btn("ButtonAdvMode"), btn("Button_CleanTemp"),
                            btn("pushButton_updatalist_4"),
                            btn("ButtonInstallPanel")], 28))

        # 4) 选项：合并包 + 合并包名一行放下（省一整行高度）
        row_opt = QHBoxLayout()
        row_opt.setContentsMargins(0, 0, 0, 0)
        row_opt.setSpacing(6)
        cb, le = btn("checkBoxMerge"), btn("lineEditMergedName")
        if cb is not None:
            cb.setFixedWidth(70)
            row_opt.addWidget(cb)
        if le is not None:
            le.setMinimumHeight(24)
            row_opt.addWidget(le, 1)
        lay.addLayout(row_opt)

        # 5) 「操作」分隔线 + 标签（不再用会被压缩的 QGroupBox 标题框）
        sep = QFrame(panel)
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        lay.addWidget(sep)
        lbl = QLabel(t("group.actions"), panel)
        lbl.setStyleSheet("color:#3c4655;font-weight:600;")
        lay.addWidget(lbl)

        # 6) 主操作 2×2，按钮有固定最小高度，绝不会再被压成 0
        lay.addLayout(grid([btn("ButtonCook"), btn("ButtonPack_4"),
                            btn("btnOneClick"), btn("btnPipeline")], 30))
        lay.addStretch(1)

        host.addWidget(panel)
        # 重新绑定：后续若还有对 verticalLayout_2 的操作，作用于新布局
        self.verticalLayout_2 = lay
        self._action_group = panel

    def _apply_button_colors(self):
        """R20：一键打包蓝 / 打包安装测试橙 / 启动灰。"""
        styles = {
            "btnOneClick": ("#2f6fed", "#ffffff"),
            "btnPipeline": ("#d9740c", "#ffffff"),
            "btnLaunch": ("#7b8794", "#ffffff"),
        }
        for name, (bg, fg) in styles.items():
            b = getattr(self, name, None)
            if b is not None:
                # 禁用态单独给一条规则，避免按钮被灰锁时还显示彩色
                b.setStyleSheet(
                    f"QPushButton#{name}{{background:{bg};color:{fg};"
                    "font-weight:600;border-radius:4px;padding:5px;}"
                    f"QPushButton#{name}:disabled{{background:#eef1f5;"
                    "color:#9aa4b2;border:1px solid #d7dde6;}")
        # R15/R22：补齐 tooltip，统一「仅打包」叫法
        tips = {
            "ButtonCook": "只烘焙勾选的 MOD / 配置，不打包。",
            "ButtonPack_4": "用已烘焙产物打包，不会安装或启动游戏。",
            "lineEditpatch": t("tip.scan"),
            "lineEditInstall": t("tip.install"),
            "listProfiles": t("adv.chunk0_hint"),
        }
        for name, tip in tips.items():
            w = getattr(self, name, None)
            if w is not None:
                w.setToolTip(tip)

    # ============================ 多项目 ============================

    def refresh_project_combo(self):
        """刷新顶部项目下拉框，并选中当前激活项目"""
        if not hasattr(self, "comboProject"):
            return
        self.comboProject.blockSignals(True)
        self.comboProject.clear()
        names = list_projects()
        self.comboProject.addItems(names)
        active = get_active()
        if active and active in names:
            self.comboProject.setCurrentText(active)
        self.comboProject.blockSignals(False)

    def on_project_switch(self):
        """下拉框选择项目：保存当前 -> 切换 -> 重载 -> 刷新界面"""
        if not hasattr(self, "comboProject"):
            return
        name = self.comboProject.currentText().strip()
        if not name:
            return
        active = get_active()
        if name == active:
            self.log(t("project.switch_same", name=name))
            return
        # 1) 先把当前界面的改动落到当前项目
        self.collect_settings_from_ui()
        self._save_settings()
        # 2) 切换激活项 + 重载配置单例
        if not set_active(name):
            self.log(t("project.switch_fail", error="未知项目"))
            self.refresh_project_combo()
            return
        try:
            self.settings.reload(project_ini_path(name))
        except Exception as e:
            self.log(t("project.switch_fail", error=e))
            self.refresh_project_combo()
            return
        # R05/R18：新项目的工程根立即进黑名单；文案覆盖已在 settings.reload 里清掉。
        boundary.register_project_hint(self.settings.get("scan_path", ""))
        if getattr(self.settings, "last_error", ""):
            self._alert_settings_error()
        # 3) 刷新所有跟项目相关的界面
        self.refresh_ui_from_settings()
        self.refresh_profile_list()
        self.update_mod_list()
        self.log(t("project.switch", name=name))

    def _on_merged_name_edited(self):
        """R16：合并包名改完即落盘，切项目/重开都保留。"""
        if not hasattr(self, "lineEditMergedName"):
            return
        name = self.lineEditMergedName.text().strip()
        # R14：包名不许带路径分隔符（/ 或 \\）——会改变 pak 落盘位置。
        if has_path_separator(name):
            QMessageBox.warning(self, t("msg.warning"),
                                t("pack.err_merged_name", name=name))
            self.lineEditMergedName.setText(
                self.settings.get("last_merged_name")
                or FALLBACKS["last_merged_name"])
            return
        self.settings.set("last_merged_name", name)
        self._save_settings()

    def collect_settings_from_ui(self):
        """把界面当前字段写回 settings（不落盘）"""
        try:
            self.settings.set("scan_path", self.lineEditpatch.text())
            self.settings.set("project_name", self.lineEditProject.text())
            self.settings.set("engine_root", self.lineEditEngine.text())
            if hasattr(self, "lineEditInstall"):
                self.settings.set("install_path", self.lineEditInstall.text())
            if hasattr(self, "lineEditMergedName"):
                self.settings.set("last_merged_name",
                                  self.lineEditMergedName.text().strip())
        except Exception:
            pass

    def refresh_ui_from_settings(self):
        """用当前项目的配置刷新界面字段"""
        self.lineEditEngine.setText(self.settings.get("engine_root", ""))
        saved_scan = self.settings.get("scan_path", "")
        if saved_scan:
            self.lineEditpatch.setText(saved_scan)
        saved_project = self.settings.get("project_name")
        if saved_project:
            self.lineEditProject.setText(saved_project)
        elif not self.lineEditProject.text().strip():
            self.lineEditProject.setText(FALLBACKS["project_name"])
        saved_install = self.settings.get("install_path")
        if saved_install:
            self.lineEditInstall.setText(saved_install)
        # R16：合并包名随项目切换刷新
        if hasattr(self, "lineEditMergedName"):
            self.lineEditMergedName.setText(
                self.settings.get("last_merged_name") or FALLBACKS["last_merged_name"])
        # 切项目后字段可能变空，重新计算灰锁（setText 同值时不会发 textChanged）
        self._refresh_action_states()

    def add_project_ui(self):
        """新建项目"""
        name, ok = QInputDialog.getText(
            self, t("project.add_title"), t("project.add_prompt"))
        if not ok or not name.strip():
            return
        try:
            created = add_project(name)
        except ValueError as e:
            QMessageBox.warning(self, t("project.add_title"), str(e))
            return
        # 切到新项目（其 ini 此时是默认空配置）
        set_active(created)
        self.settings.reload(project_ini_path(created))
        self.refresh_project_combo()
        self.refresh_ui_from_settings()
        self.refresh_profile_list()
        self.log(t("project.add_ok", name=created))

    def del_project_ui(self):
        """删除当前项目（询问是否连产物一起删）"""
        name = get_active()
        if not name:
            return
        if len(list_projects()) <= 1:
            QMessageBox.warning(self, t("project.del_title"),
                                t("project.del_last"))
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(t("project.del_title"))
        box.setText(t("project.del_text", name=name))
        cb = QCheckBox(t("project.del_output_checkbox", name=name))
        box.setCheckBox(cb)
        box.addButton(QMessageBox.StandardButton.Yes)
        box.addButton(QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        delete_output = box.checkBox().isChecked()
        try:
            delete_project(name, delete_output)
        except ValueError as e:
            QMessageBox.warning(self, t("project.del_title"), str(e))
            return
        # 激活项已在 delete_project 内回退到剩余项目
        self.settings.reload(project_ini_path(get_active()))
        self.refresh_project_combo()
        self.refresh_ui_from_settings()
        self.refresh_profile_list()
        self.update_mod_list()
        if delete_output:
            self.log(t("project.del_output_ok", name=name))
        else:
            self.log(t("project.del_ok", name=name))

    def initialize_mod_list(self):
        """初始化 MOD 列表控件"""
        # 获取 scrollArea 的内容 widget
        scroll_widget = self.scrollArea.widget()
        if scroll_widget:
            # 创建垂直布局
            layout = QVBoxLayout(scroll_widget)
            layout.setContentsMargins(0, 0, 0, 0)
        
            # R14：MOD 子串搜索框
            self.mod_filter = QLineEdit(scroll_widget)
            self.mod_filter.setPlaceholderText(t("mod.filter_ph"))
            self.mod_filter.textChanged.connect(self.filter_mod_list)
            layout.addWidget(self.mod_filter)

            # 创建 QListWidget
            self.mod_list_widget = QListWidget(scroll_widget)
            self.mod_list_widget.setObjectName("mod_list_widget")
            self.mod_list_widget.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
            self.mod_list_widget.setToolTip(t("tip.mod_list"))

            # R21：列表选中色
            self.mod_list_widget.setStyleSheet(
                "QListWidget::item:selected{background-color:#DDEBF7;color:#1b2331;}")

            # 添加到布局
            layout.addWidget(self.mod_list_widget)

            # R10：提示项不可勾选，全选/反选不会把它当 MOD
            hint = QListWidgetItem(t("mod.hint"))
            hint.setData(Qt.ItemDataRole.UserRole, "hint")
            hint.setFlags(Qt.ItemFlag.NoItemFlags)
            self.mod_list_widget.addItem(hint)

    def clean_temp_files(self):   #清理临时工作目录
        """清理临时工作目录 runtime\\temp"""
        import shutil
        from PyQt6.QtWidgets import QMessageBox, QProgressDialog
        from PyQt6.QtCore import Qt
        
        # 1. 定义或获取临时目录路径
        # 跟 start_packing 用同一个来源，避免"清的和写的不是一处"
        temp_dir = paths.TEMP_DIR

        self.log(t("temp.start", path=temp_dir))

        # 2. 检查目录是否存在
        if not os.path.exists(temp_dir):
            QMessageBox.information(self, t("msg.tip"),
                                    t("temp.not_exist", path=temp_dir))
            self.log(t("temp.not_exist_log", path=temp_dir))
            return

        # 3. 安全确认
        reply = QMessageBox.question(
            self,
            t("temp.confirm_title"),
            t("temp.confirm", path=temp_dir),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply != QMessageBox.StandardButton.Yes:
            self.log(t("temp.cancelled"))
            return
        
        # 4. 执行删除
        try:
            # 可以添加一个简单的进度提示
            progress = QProgressDialog(t("temp.progress"), t("btn.cancel"), 0, 0, self)
            progress.setWindowTitle(t("temp.cleaning_title"))
            progress.setWindowModality(Qt.WindowModality.WindowModal)
            progress.setCancelButton(None)  # 可选：禁用取消按钮
            progress.show()
            QApplication.processEvents()  # 确保UI更新
            
            # 删除整个临时目录（R10：走 safe 网关）
            boundary.safe_rmtree(temp_dir, purpose="清理临时文件")
            self.log(t("temp.done_log", path=temp_dir))

            progress.close()
            QMessageBox.information(self, t("temp.done_title"),
                                    t("temp.done", path=temp_dir))

        except Exception as e:
            error_msg = t("temp.fail", error=e)
            self.log(error_msg)
            QMessageBox.critical(self, t("msg.error"), error_msg)



    def browse_folder(self):
        """浏览文件夹"""
        folder = QFileDialog.getExistingDirectory(
            self,
            "选择MOD文件夹",
            "",
            QFileDialog.Option.ShowDirsOnly
        )
        if folder:
            self.lineEditpatch.setText(folder)
            self.log(t("path.picked", path=folder))
            self.normalize_path_input()

    def validate_ue_path(self):
        """验证UE项目路径，并显示程序实际解析出的两个目录"""
        path = self.lineEditpatch.text().strip()
        if not path:
            QMessageBox.warning(self, t("msg.warning"), t("scan.empty"))
            return

        info = self.resolve_paths()
        if not info["ok"]:
            self.log(t("path.invalid_log", reason=info["reason"]))
            return

        self.log(t("scan.scan_dir_log", path=info["scan_dir"]))
        self.log(t("scan.source_log", path=info["source_root"]))
        QMessageBox.information(
            self, t("msg.valid_title"),
            t("scan.valid_detail",
              scan=info["scan_dir"], source=info["source_root"])
        )
    


    def update_mod_list(self):
        """更新MOD列表（R12：后台线程扫描 + 主窗列表内转圈，不再同步卡界面）"""
        self.log(t("scan.start"))
        try:
            info = self.resolve_paths()
            if not info["ok"]:
                self.log(t("path.invalid_log", reason=info["reason"]))
                return

            path = info["scan_dir"]
            self.lineEditpatch.setText(path)
            boundary.register_project_hint(path)
            self.log(t("scan.dir_log", path=path))
            self.log(t("scan.source_log", path=info["source_root"]))

            if getattr(self, "mod_list_widget", None) is None:
                self.initialize_mod_list()

            # R10：保存上一目录的勾选，稍后恢复本目录的会话内勾选
            old_key = getattr(self, "_current_scan_key", "")
            if old_key and hasattr(self, "mod_list_widget"):
                self._mod_check_state[old_key] = self.get_selected_mods()
            self._current_scan_key = path

            # 防重入：已在扫描就不再起第二个线程
            if self.scanner_worker is not None and self.scanner_worker.isRunning():
                self.log("扫描已在进行中，忽略重复点击")
                return

            self._scan_busy = True
            self._refresh_action_states()
            self.pushButton_updatalist_4.setText(t("scan.scanning_btn"))
            self._set_scan_spinner(True)

            worker = ScannerWorker(path)
            self.scanner_worker = worker
            worker.scan_completed.connect(self.on_scan_completed)
            worker.scan_error.connect(self.on_scan_error)
            worker.finished.connect(self.on_scan_finished)
            worker.start()

        except Exception as e:
            error_msg = t("scan.error", error=e)
            self.log(error_msg)
            self._set_scan_spinner(False)
            QMessageBox.critical(self, t("msg.error"), error_msg)
            self._scan_busy = False
            self._refresh_action_states()
            self.pushButton_updatalist_4.setText(t("btn.refresh"))

    def _set_scan_spinner(self, on: bool):
        """R12：列表内「扫描中」点阵动画，不用小窗、不假死。

        ★ 空格/盲文符号在部分中文字体下渲染不出来，改用普通 ASCII 点：
          「扫描中.」→「扫描中..」→「扫描中...」→「扫描中..」循环。
        """
        if self._scan_spinner_timer:
            self._scan_spinner_timer.stop()
            self._scan_spinner_timer.deleteLater()
            self._scan_spinner_timer = None
        widget = getattr(self, "mod_list_widget", None)
        if widget is None:
            self._scan_spinner_item = None
            return
        if not on:
            # 把遗留的「扫描中」项摘掉，避免扫描结束后还卡在列表里
            item = getattr(self, "_scan_spinner_item", None)
            if item is not None:
                row = widget.row(item)
                if row >= 0:
                    widget.takeItem(row)
            self._scan_spinner_item = None
            return
        widget.clear()
        item = QListWidgetItem(t("mod.scanning", spin="."))
        item.setData(Qt.ItemDataRole.UserRole, "hint")
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        widget.addItem(item)
        self._scan_spinner_item = item
        self._scan_spinner_timer = QTimer(self)
        frames = [".", "..", "...", ".."]
        state = {"i": 0}

        def tick():
            state["i"] = (state["i"] + 1) % len(frames)
            if self._scan_spinner_item is not None:
                self._scan_spinner_item.setText(
                    t("mod.scanning", spin=frames[state["i"]]))
        self._scan_spinner_timer.timeout.connect(tick)
        self._scan_spinner_timer.start(350)

    def filter_mod_list(self, text: str):
        """R14：子串过滤，勾选状态不受影响。"""
        widget = getattr(self, "mod_list_widget", None)
        if widget is None:
            return
        q = (text or "").strip().lower()
        for i in range(widget.count()):
            item = widget.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == "hint":
                item.setHidden(False)
                continue
            item.setHidden(bool(q) and q not in item.text().lower())

    def filter_profile_list(self, text: str):
        """R14：高级模式配置列表复用同样的子串过滤。"""
        widget = getattr(self, "listProfiles", None)
        if widget is None:
            return
        q = (text or "").strip().lower()
        for i in range(widget.count()):
            item = widget.item(i)
            if item.data(Qt.ItemDataRole.UserRole + 2) == "cfg":
                data = item.data(Qt.ItemDataRole.UserRole) or {}
                hay = " ".join(str(data.get(k, "") or "")
                               for k in ("name", "note")).lower()
            else:
                if not (item.flags() & Qt.ItemFlag.ItemIsEnabled):
                    item.setHidden(False)
                    continue
                hay = item.text().lower()
            item.setHidden(bool(q) and q not in hay)




    
    def on_scan_completed(self, mod_folders: list):
        """扫描完成回调（主线程）：转圈消失、恢复勾选、应用过滤。"""
        self._set_scan_spinner(False)
        widget = self.get_mod_list_widget()
        if mod_folders and widget is not None:
            key = getattr(self, "_current_scan_key", "")
            checked = set(self._mod_check_state.get(key, []))
            self.scanner.populate_list_widget(widget, mod_folders, checked=checked)
            self.log(t("scan.found", count=len(mod_folders)))
            if hasattr(self, "mod_filter"):
                self.filter_mod_list(self.mod_filter.text())
        else:
            if widget is not None:
                widget.clear()
                hint = QListWidgetItem(t("mod.hint"))
                hint.setData(Qt.ItemDataRole.UserRole, "hint")
                hint.setFlags(Qt.ItemFlag.NoItemFlags)
                widget.addItem(hint)
            self.log(t("scan.no_mods"))
        self._scan_busy = False
        self._refresh_action_states()
        self.pushButton_updatalist_4.setText(t("btn.refresh"))

    def on_scan_error(self, error_msg: str):
        """扫描错误回调"""
        self._set_scan_spinner(False)
        QMessageBox.critical(self, t("scan.error_title"),
                             t("scan.error", error=error_msg))
        self.log(t("scan.error_log", error=error_msg))
        self._scan_busy = False
        self._refresh_action_states()
        self.pushButton_updatalist_4.setText(t("btn.refresh"))

    def on_scan_finished(self):
        """扫描线程结束回调"""
        self._set_scan_spinner(False)
        self._scan_busy = False
        self._refresh_action_states()
        self.pushButton_updatalist_4.setText(t("btn.refresh"))
    
    def get_mod_list_widget(self) -> QListWidget:
        """获取 MOD 列表控件。

        ★ 不能再用 findChild(QListWidget)：它会先命中高级模式的 listProfiles，
          导致扫描结果填进隐藏页、普通列表永远停在「扫描中」。
        """
        w = getattr(self, "mod_list_widget", None)
        if w is not None:
            return w
        return self.findChild(QListWidget, "mod_list_widget")
    

    def get_selected_mods(self) -> list:
        """获取列表中勾选的MOD名称"""
        if getattr(self, "mod_list_widget", None) is None:
            return []

        mods = []
        for i in range(self.mod_list_widget.count()):
            item = self.mod_list_widget.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == "hint":
                continue
            if item.checkState() == Qt.CheckState.Checked:
                mods.append(item.text())
        return mods

    def get_project_name(self) -> str:
        """获取目标游戏工程名（pak 内顶层目录名）"""
        name = ""
        if hasattr(self, 'lineEditProject') and self.lineEditProject:
            name = self.lineEditProject.text().strip()
        # 没填就用设置里的兜底值，不写死在代码里
        return name.strip("\\/") or settings.get("project_name", FALLBACKS["project_name"])

    def resolve_paths(self, raw_path: str = None) -> dict:
        """
        容错解析用户填写的路径，自动补全成两个真正需要的目录。

        输入框里填下面任意一种都能认（大小写、正斜杠/反斜杠、末尾分隔符、
        多余引号、多打几层少打几层都不影响）：

            工程根目录         <工程目录>
            工程根目录(带\\)   <工程目录>\\
            Content 目录       <工程目录>\\Content
            Mods 目录          <工程目录>\\Content\\Mods
            已烘焙目录         <工程目录>\\Saved\\Cooked\\Windows\\...\\Content\\Mods
            .uproject 文件     <工程目录>\\<工程名>.uproject

        返回 dict:
            ok          是否解析成功
            reason      失败原因 / 成功时的说明
            scan_dir    列出 MOD 用的 Content 目录（未烘焙，稳定路径）
            source_root 真正的打包源：已烘焙(Cooked)的 Mods 目录
            input       清洗后的输入路径
        """
        raw = self.lineEditpatch.text() if raw_path is None else raw_path
        p = clean_path(raw)
        result = {"ok": False, "reason": "", "scan_dir": "", "source_root": "", "input": p}

        if not p or p in (".", os.sep):
            result["reason"] = "路径为空，请填写 UE 工程目录"
            return result

        # 支持直接填文件（比如 .uproject）：取其所在目录
        if os.path.isfile(p):
            p = os.path.dirname(p)
            result["input"] = p

        if not os.path.isdir(p):
            result["reason"] = f"路径不存在：{p}"
            return result

        # 候选目录：输入路径本身 + 逐级向上（最多 8 级），每级再附带它的 Content 子目录
        # 8 级足够从 ...\Saved\Cooked\Windows\HalfSword\Content\Mods 一路退回工程根
        candidates = []
        cur = p
        for _ in range(8):
            if cur and cur not in candidates:
                candidates.append(cur)
                content_sub = find_subdir(cur, "Content")
                if content_sub and content_sub not in candidates:
                    candidates.append(content_sub)
            parent = os.path.dirname(cur)
            if not parent or parent == cur:
                break
            cur = parent

        scan_dir = ""     # 未烘焙的 Content 目录（列出 MOD 用）
        cooked_mods = ""  # 已烘焙的 Mods 目录（真正打包源）

        for c in candidates:
            # c 本身就是 Mods 目录，或 c 下面有 Mods 子目录
            mods = c if os.path.basename(c).lower() == "mods" else find_subdir(c, "Mods")
            if not mods or not os.path.isdir(mods):
                continue
            content_dir = os.path.dirname(mods)
            if is_cooked_path(content_dir):
                if not cooked_mods:
                    cooked_mods = mods
            elif not scan_dir:
                scan_dir = content_dir

        # 已烘焙目录：上面没直接命中，就从候选根推导 Saved\Cooked\...
        if not cooked_mods:
            for c in candidates:
                cooked_mods = find_cooked_mods(c)
                if cooked_mods:
                    break

        # 兜底：从设置里读的已烘焙目录。
        # 设置里没配就不兜底 —— 不猜路径，直接让上面的提示告诉用户去填。
        fallback_root = clean_path(settings.get("cooked_mods_root", ""))
        if not cooked_mods and fallback_root and os.path.isdir(fallback_root):
            cooked_mods = fallback_root
            result["fallback"] = True
            result["reason"] = t("path.fallback_reason", path=cooked_mods)

        # ★ 还没有已烘焙产物时不再直接判死。
        #   「局部烘焙」本来就是把 Content 烤成产物，如果因为 cooked 目录还不
        #   存在就把 ok 置 False，烘焙自己就启动不了（鸡生蛋死结——这正是
        #   "局部烘焙像摆设"的根因）。所以只要找到了未烘焙的 Content 目录就放行，
        #   并推算产物将来会在哪；真正打包前会先补一次烘焙。
        if not cooked_mods and scan_dir:
            cooked_mods = self._guess_cooked_mods(scan_dir)
            result["cooked_missing"] = True

        # 没有未烘焙的 Content 目录时，至少用烘焙目录列出 MOD 名
        if not scan_dir and cooked_mods:
            scan_dir = os.path.dirname(cooked_mods)

        if not cooked_mods:
            result["reason"] = t("path.no_cooked")
            return result

        result["ok"] = True
        result["scan_dir"] = scan_dir
        result["source_root"] = cooked_mods
        return result

    def normalize_path_input(self):
        """输入框失焦/浏览后自动纠偏：把用户填的路径清洗并回写成规范的 Content 目录"""
        raw = self.lineEditpatch.text()
        cleaned = clean_path(raw)
        if not cleaned:
            return
        # 先做最小纠正：去掉引号/斜杠混写/末尾分隔符
        if cleaned != raw.strip():
            self.lineEditpatch.setText(cleaned)
        # ★ R01 补丁：程序 setText 不触发 textEdited，这里必须显式落盘，
        #   否则浏览/清洗后的路径重启后会丢（复审 P1-1）。
        self.settings.set("scan_path", self.lineEditpatch.text())

        info = self.resolve_paths()
        if not info["ok"]:
            return
        # R05：路径一改就预注册工程黑名单，不等烘焙。
        boundary.register_project_hint(info.get("scan_dir", ""))
        boundary.register_project_hint(p)
        # 再纠正成规范的扫描目录，让用户一眼看到程序实际理解成了什么
        if info["scan_dir"] and clean_path(info["scan_dir"]) != clean_path(self.lineEditpatch.text()):
            self.log(t("path.autofix", old=self.lineEditpatch.text(),
                       new=info["scan_dir"]))
            self.lineEditpatch.setText(info["scan_dir"])
            # autofix 的规范化结果也要落盘（复审 P2），保持与 UI 显示一致。
            self.settings.set("scan_path", self.lineEditpatch.text())

    def find_unreal_pak(self) -> str:
        r"""
        查找 UnrealPak.exe。

        ★ 重要：必须用 UE4 时代的那一份（2016 年，约 6 MB），
          它打出来的 pak 是 **version 3** 格式，游戏 / UE4SS 能正常加载。

          引擎自带的（UE 5.4 那份，约 180 KB）打出来是 **version 11** 格式，
          实测游戏加载不了 —— 已确认的坑，不要改回用它。

        优先级：
          1. 设置里显式指定的路径（settings.ini 的 unreal_pak_path）
          2. 跟着程序走的那份（app\bin\UnrealPak.exe，通常是 UE4 版）
          3. 旧布局：根目录 / 上级目录里的那份（兼容没搬过的老版本）
          4. 引擎自带的 —— 仅当前面全部不存在时才兜底，且会用日志明确告警

        ★ 前三项都不含任何个人路径，只有最后一项依赖引擎目录。
        """
        # ★ R02：保留「自动回退」，但增加用户可选模式；注释写清 v11 风险。
        #   auto   = UE4 版优先，缺失才退引擎自带（默认，兼容旧行为）
        #   ue4    = 只用 UE4 版，缺失直接报错（由后续 exists 校验拦下）
        #   engine = 只用引擎自带（产出 version 11，游戏加载不了，知情排障用）
        #   custom = 只用 settings 里指定的 unreal_pak_path
        mode = (settings.get("pak_exe_mode") or "auto").strip().lower()
        if mode not in ("auto", "ue4", "engine", "custom"):
            self.log(t("pak.mode_invalid", mode=mode or "(空)"))
            mode = "auto"

        specified = clean_path(settings.get("unreal_pak_path", ""))
        # 程序自带依赖（搜索顺序见 paths.resolve_bundled）+ 旧布局兜底
        candidates = [
            paths.resolve_bundled("UnrealPak.exe"),
            os.path.join(paths.ROOT, "UnrealPak.exe"),
            os.path.join(os.path.dirname(paths.ROOT), "UnrealPak.exe"),
        ]

        if mode == "custom":
            if specified and os.path.exists(specified):
                return specified
            self.log("Pak 引擎=自定义，但 unreal_pak_path 不存在或为空：" + specified)
            return specified or candidates[0]

        if mode == "engine":
            eng = resolve_engine(self.lineEditEngine.text())
            if eng["ok"] and eng["pak"]:
                self.log(t("unrealpak.warn_fallback"))
                self.log(t("unrealpak.warn_version"))
                return eng["pak"]
            self.log("Pak 引擎=引擎自带，但引擎路径无效，未找到 UnrealPak.exe")
            return candidates[0]

        # auto / ue4：显式指定 > 自带 UE4 > 旧布局
        if specified and os.path.exists(specified):
            return specified
        for path in candidates:
            if os.path.exists(path):
                return path

        if mode == "ue4":
            self.log("Pak 引擎=UE4 专用：未找到 UE4 版 UnrealPak.exe，请配置 unreal_pak_path")
            return candidates[0]

        # auto 兜底：引擎自带 v11，必须打两条警告（事后版本校验仍会拦）
        eng = resolve_engine(self.lineEditEngine.text())
        if eng["ok"] and eng["pak"]:
            self.log(t("unrealpak.warn_fallback"))
            self.log(t("unrealpak.warn_version"))
            return eng["pak"]
        return candidates[0]

    def closeEvent(self, event):
        """R01：只存 dirty。界面值已由 textEdited/normalize 在用户编辑时 set，
        这里不再无条件回写——程序化 setText（切项目/刷新/测试）不会被当成改动落盘。"""
        try:
            if self._save_settings():
                self.log(t("settings.saved", path=self.settings.ini_path))
        except Exception as e:
            self.log(t("settings.save_fail", error=e))
        event.accept()

    def start_packing(self, on_packed=None):
        """开始批量打包（按钮入口）

        高级模式：优先用已烘焙产物打；有项目还没烤过就先补烤再打。
        普通模式：已烤的直接打；没烤的先从 Content 烤出来再打。

        on_packed: 打包安装测试传入的完成回调 (ok, pak_paths)。
        """
        # ★ R01：回调只作为显式参数往下传，不再存实例变量。
        #   一键打包/仅烘焙/仅打包都不传回调 —— 只烘焙打包，不安装不启动。
        if on_packed is None:
            self._pipeline_bypass_confirm = False  # 独立「仅打包」：恢复逐项确认
        if self.is_advanced:
            # ★ 不再"跳过烘焙直接拿旧产物"：那样没烤过就会报「未 cook」。
            #   交给 AdvancedWorker 的 auto 判断——产物齐就直接打、缺就补烤。
            self.start_advanced(do_pack=True, do_cook="auto", on_packed=on_packed)
            return
        self._pack_normal(allow_autocook=True, on_packed=on_packed)

    @staticmethod
    def _once(cb):
        """R01-C：一次性回调包装，重复触发直接 no-op。"""
        if not cb:
            return None
        state = {"done": False}

        def wrapper(*args, **kwargs):
            if state["done"]:
                return
            state["done"] = True
            return cb(*args, **kwargs)
        return wrapper

    def _record_session_paks(self, paths):
        """R05：记录本次会话真实打包产物（普通模式 pak_paths / 高级模式 path）。

        一键安装据此挑选产物，而不是按 MOD 名去 output 盲猜——避免合并名被改、
        或残留同名旧包时装进非本次产物。
        """
        if not hasattr(self, "_session_paks"):
            self._session_paks = {}
        for p in (paths or []):
            try:
                # normcase：Windows 下大小写归一，避免清单命中退化成 mtime 分支。
                ap = os.path.normcase(os.path.abspath(p))
                if os.path.isfile(ap):
                    self._session_paks[ap] = os.path.getmtime(ap)
            except Exception:
                pass

    def _finish_cb(self, cb):
        """R19：任务结束统一解锁按钮，再执行可选的业务回调。

        R05：无论是否带业务回调，都先记录本次打包产物清单（供一键安装复用）。
        注意高级模式回调参数是 packed 列表 [(name, path, dir), ...]，普通模式
        是 (ok, pak_paths)；这里分别兼容。
        """
        def wrapper(*args, **kwargs):
            self._set_busy(False)
            # 普通模式：args = (ok, pak_paths)
            if len(args) >= 2 and isinstance(args[0], bool):
                self._record_session_paks(args[1])
            if cb:
                return cb(*args, **kwargs)
        return wrapper

    @staticmethod
    def _tree_mtime(root: str) -> float:
        """目录树下最新的文件 mtime；目录不存在 / 为空返回 0.0。"""
        newest = 0.0
        if not os.path.isdir(root):
            return newest
        for dp, _dirs, files in os.walk(root):
            for f in files:
                try:
                    m = os.path.getmtime(os.path.join(dp, f))
                except OSError:
                    continue
                if m > newest:
                    newest = m
        return newest

    def _stale_mods(self, mods, info) -> list:
        """找出「产物存在、但源文件比产物新」的 MOD。

        只查存在性会让「打包安装测试」拿上一次的旧产物装进游戏——
        改了 MOD 却看不到效果（2026-12-07 时空实测踩坑），这里按
        源目录树 vs 产物目录树的最新 mtime 判断谁新谁旧。
        """
        src_base = os.path.join(info["scan_dir"], "Mods")
        stale = []
        for m in mods:
            cooked = os.path.join(info["source_root"], m)
            if not os.path.isdir(cooked):
                continue  # 缺产物的情况由 missing 分支负责
            if self._tree_mtime(os.path.join(src_base, m)) > self._tree_mtime(cooked):
                stale.append(m)
        return stale

    def _pack_normal(self, allow_autocook: bool = True, on_packed=None):
        """普通模式打包。allow_autocook=True 时，缺产物会先补烤再打。

        ★ 从"烤完回调"进来时传 allow_autocook=False：只打包、不再补烤，
          防止"烤了还是缺 → 又去烤"的无限循环。
        """
        # 获取选中的MOD
        if getattr(self, "mod_list_widget", None) is None:
            self.log(t("pack.no_list"))
            return

        selected_mods = self.get_selected_mods()
        if not selected_mods:
            QMessageBox.warning(self, t("msg.warning"), t("pack.none_selected"))
            self.log(t("pack.none_selected_log"))
            return

        # 合并包开关
        merge = bool(hasattr(self, 'checkBoxMerge') and self.checkBoxMerge.isChecked())

        # 容错解析输入路径（工程根 / Content / Mods / 已烘焙目录 都能认）
        info = self.resolve_paths()
        if not info["ok"]:
            self.log(t("path.invalid_log", reason=info["reason"]))
            return

        # ★ 没烤过 / 勾选的 MOD 还没烤出来 → 不报「未 ready」，也不拿旧东西：
        #   直接按 Content 把这些 MOD 烤出来，烤完自动接着打包。
        # ★ 产物在、但比源文件旧 → 同样重烤：不重烤就会把上一次的内容打进
        #   pak，改了 MOD 却「打包安装测试」装不进新内容（2026-12-07 踩坑）。
        missing = [m for m in selected_mods
                   if not os.path.isdir(os.path.join(info["source_root"], m))]
        stale = []
        if not missing and not info.get("cooked_missing"):
            stale = self._stale_mods(selected_mods, info)
        if info.get("cooked_missing") or missing or stale:
            label = ", ".join(missing + stale) or "（全部）"
            if not allow_autocook:
                # 已经补烤过一次还缺/还旧 → 不再递归补烤，明确报错收尾。
                if stale:
                    self.log(t("pack.stale_cook_fail",
                               mods=", ".join(stale)))
                else:
                    self.log(t("pack.autocook_fail", mods=label))
                return
            if stale and not missing and not info.get("cooked_missing"):
                self.log(t("pack.stale_cook", mods=", ".join(stale)))
            else:
                self.log(t("pack.autocook", mods=label))
            self._start_cook(after_cook=self._on_quick_cook_done)
            return

        # 扫描地址：工程 Content 目录，用于列出 Mods（稳定路径）
        base_path = info["scan_dir"]
        # 打包源：已烘焙的 Mods 目录（自动定位，不占用输入框）
        source_root = info["source_root"]

        # 没定位到烘焙目录、用了兜底路径时明确提醒（打错源 = 打出来的 pak 无效）
        if info.get("fallback"):
            # 打包安装测试已在开头汇总确认，兜底路径不再打断；普通打包照旧询问。
            if self._pipeline_bypass_confirm:
                self.log(t("path.fallback_used", path=source_root))
            else:
                reply = QMessageBox.warning(
                    self, t("path.fallback_title"),
                    t("path.fallback_ask", reason=info["reason"]),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No
                )
                if reply != QMessageBox.StandardButton.Yes:
                    self.log(t("pack.cancelled_fallback"))
                    return
                self.log(t("path.fallback_used", path=source_root))

        # 目标游戏工程名（pak 内顶层目录）
        project_name = self.get_project_name()

        # pak 命名安全检查（怕和游戏原始 pak 撞车）
        # 合并模式：名字是用户填的，可以重命名
        # 分别模式：pak 名必须等于 MOD 名才能对应上源目录，所以只警告、不改名
        if merge:
            # R16：合并包名改为界面可配置并保留——直接读输入框，不再每次弹窗问名字。
            output_name = (self.lineEditMergedName.text().strip()
                           if hasattr(self, "lineEditMergedName") else "")
            if not output_name:
                output_name = FALLBACKS["last_merged_name"]
            # R14：合并名带路径分隔符会改变 pak 落盘位置，直接拦下
            if has_path_separator(output_name):
                QMessageBox.warning(self, t("msg.warning"),
                                    t("pack.err_merged_name", name=output_name))
                return
            # 留空回退默认值也写回设置，免得下次又是空
            self.settings.set("last_merged_name", output_name)
            self._save_settings()
            self.log(t("pack.merge_name", name=output_name))

            # 撞名保护照旧：合并包名字允许改名，不算「重复命名弹窗」
            checked = self.check_pak_name(output_name)
            if checked is None:
                self.log(t("namecheck.cancelled"))
                return
            output_name = checked
        else:
            output_name = ""
            # R16：分别打包时撞 pakchunk<数字>- 的每个 MOD 都弹一次警告（保持此行为）。
            for mod in selected_mods:
                if self.check_pak_name(mod, allow_rename=False) is None:
                    self.log(t("namecheck.cancelled"))
                    return

        self.log(t("pack.start", count=len(selected_mods),
                   mods=", ".join(selected_mods)))
        self.log(t("pack.scan_dir", path=base_path))
        self.log(t("pack.target", project=project_name, source=source_root))
        if merge:
            self.log(t("pack.merge_mode", count=len(selected_mods),
                       name=output_name))
            self.log(t("pack.merge_path", project=project_name))
        else:
            self.log(t("pack.split_mode"))
            self.log(t("pack.split_path", project=project_name))

        # 创建打包配置
        config = {
            "source_root": source_root,
            "output_dir": active_project_output_dir(),
            "temp_dir": paths.TEMP_DIR,
            "unreal_pak_path": self.find_unreal_pak(),
            "project_name": project_name,
            "merge": merge,
            "output_name": output_name,
        }
        

        # 验证路径是否存在
        if not os.path.exists(config["source_root"]):
            QMessageBox.critical(self, t("msg.error"),
                                 t("pack.src_missing", path=config["source_root"]))
            return

        if not os.path.exists(config["unreal_pak_path"]):
            QMessageBox.critical(self, t("msg.error"),
                                 t("pack.exe_missing", path=config["unreal_pak_path"]))
            return

        # 创建并显示进度对话框
        try:
            self.progress_dialog = ProgressDialog(
                config, selected_mods, self,
                on_finished=self._finish_cb(self._once(on_packed)),
                quiet=bool(self._pipeline_bypass_confirm))
            self._set_busy(True)
            self.progress_dialog.destroyed.connect(lambda *_a: self._set_busy(False))
            self.progress_dialog.show()  # 显示对话框
            self.log(t("pack.launching"))

        except Exception as e:
            # 弹出错误提示，显示具体异常
            QMessageBox.critical(self, t("pack.dlg_fail_title"),
                                 t("pack.dlg_fail", error=e))
            self.log(t("pack.dlg_fail_log", error=e))


    
    def _set_row_checked(self, list_widget, item, checked: bool):
        """兼容普通 MOD 项与高级配置的行内复选框。"""
        if item.data(Qt.ItemDataRole.UserRole + 2) == "cfg":
            row = list_widget.itemWidget(item)
            chk = row.findChild(QCheckBox, "cfg_chk") if row else None
            if chk is not None:
                chk.setChecked(checked)
            return
        item.setCheckState(Qt.CheckState.Checked if checked
                           else Qt.CheckState.Unchecked)

    def _is_row_checked(self, list_widget, item) -> bool:
        if item.data(Qt.ItemDataRole.UserRole + 2) == "cfg":
            row = list_widget.itemWidget(item)
            chk = row.findChild(QCheckBox, "cfg_chk") if row else None
            return bool(chk and chk.isChecked())
        return item.checkState() == Qt.CheckState.Checked

    def select_all(self):
        """全选功能（作用于当前页的列表）"""
        list_widget = self.current_list_widget()
        if list_widget is not None:
            for i in range(list_widget.count()):
                item = list_widget.item(i)
                if item.data(Qt.ItemDataRole.UserRole) == "hint":
                    continue
                self._set_row_checked(list_widget, item, True)
            self.log(t("select_all.done"))

    def invert_selection(self):
        """反选功能（作用于当前页的列表）"""
        list_widget = self.current_list_widget()
        if list_widget is not None:
            for i in range(list_widget.count()):
                item = list_widget.item(i)
                if item.data(Qt.ItemDataRole.UserRole) == "hint":
                    continue
                self._set_row_checked(
                    list_widget, item,
                    not self._is_row_checked(list_widget, item))
            self.log(t("invert.done"))
    
    def log(self, message: str):
        """R03：主窗可见 + 滚动文件日志；pythonw 下 print 不再唯一出口。"""
        import datetime
        timestamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
        line = f"[{timestamp}] {message}"
        print(line)

        # 主窗日志区（限行数，避免长时间运行内存膨胀）
        widget = getattr(self, "log_widget", None)
        if widget is not None:
            widget.append(line)
            if widget.document().blockCount() > 800:
                cursor = widget.textCursor()
                cursor.movePosition(cursor.MoveOperation.Start)
                cursor.select(cursor.SelectionType.BlockUnderCursor)
                cursor.removeSelectedText()
                cursor.deleteChar()

        # 滚动文件日志，只落在 PakTool2 内（R10：走 safe 网关；写失败不打断业务）
        try:
            import datetime as _dt
            log_dir = os.path.join(paths.PROJECT_ROOT, "logs")
            boundary.safe_makedirs(log_dir, purpose="日志目录")
            path = os.path.join(
                log_dir, "gui_" + _dt.datetime.now().strftime("%Y%m%d") + ".log")
            with boundary.safe_open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass  # 日志写失败不能反过来打断业务


# 说明：这里原本有 5 个模块级重复函数（browse_folder / validate_ue_path /
# select_all / invert_selection / log），是 ModPackerApp 类方法的残留副本。
# Python 里 self.xxx() 只会命中类方法，这些模块级函数永远不会被调用，已删除。


def main():
    """程序入口函数"""
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei", 9))  # R21：统一字体

    # 创建主窗口
    window = ModPackerApp()
    window.show()
    
    # 运行应用程序
    sys.exit(app.exec())
    



if __name__ == "__main__":
    main()