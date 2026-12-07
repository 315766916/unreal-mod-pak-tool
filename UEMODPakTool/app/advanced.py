#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
高级模式：自定义打包配置

普通模式只能按 "Content\Mods\<MOD名>" 这一层来打包；高级模式放开这个限制，
让你指定 Content 下**任意**目录或资产，一键完成「局部烘焙 → 合并打包」。

============================================================================
★ 三条核心约定（决定了这个模块为什么长这样）
============================================================================

1. pak 内的路径保持资产在 Content 下的**原始相对结构**，pak 名不参与包内路径。

       /Game/UI/UI_Attention_NoGore1.uasset
    -> ../../../<工程名>/Content/UI/UI_Attention_NoGore1.uasset

   因为资产之间的引用是按原包路径存的，一旦重挂到别的目录，引用就断了，
   加载直接失败。想让资产挂到 Mods\<新MOD名>\ 下，只能在 UE 里移动资产，
   打包阶段做不到。

2. 配置文件只存 **Content 相对路径**，不存绝对路径。
   这样既能安全上传到 GitHub（不泄露个人目录），换机器也能直接复用。

3. 真·局部烘焙（UE4.27 / UE5.4 通用）：用 -cooksinglepackage 配合 -Map=<包>
   精确烤"显式请求的包 + 其硬引用依赖"，粒度可以精确到单个资产，不再需要把整个
   目录塞进 -CookDir（旧方案 -CookDir 是「加法」，会把整工程闭包叠进来，不是局部）。
   UE5 额外加 -DisableUnsolicitedPackages 双保险；UE4.27 无此开关，靠
   -cooksinglepackage -Map= 即可。两个分支都走纯命令行，绝不改项目 ini、
   绝不删项目烘焙产物（见 app/boundary.py 任务级硬约束）。

   历史坑（保留作警示，别改回去）：早期只写 -map= 而不带 -cooksinglepackage 时，
   UE 会退回默认 seed（工程 StartupSoftObjectPath / Maps to Cook）烤整个工程 ——
   实测 Total 6481 个包、几十分钟、不报错。所以「精确烤」的前提是 -cooksinglepackage
   必须存在，build_cook_args 已做硬校验（既没 -cooksinglepackage/-Map= 的命令
   直接拒绝，宁可不跑也不全量）。

   运行期兜底 cook_scope_guard（scope_limit）：数引擎吐出的 "Cooking /Game/..."
   去重个数，超阈值杀掉 —— 万一 -cooksinglepackage/-DisableUnsolicitedPackages
   被无视，不会在不知情下烤完整工程。
"""

import json
import os
import re
import time

import boundary

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListView, QMainWindow, QMessageBox, QPushButton, QTextEdit,
    QTreeView, QVBoxLayout,
)

from pathutil import clean_path
import paths
from cooker import (run_cook_version_aware, check_outputs,
                     detect_editor_running, reset_cook_state)
from packer import ContentPacker, EXPECTED_PAK_VERSION, PackerStatus, safe_filename
from settings import settings, FALLBACKS
from texts import get as _t

# UE 资产文件的扩展名（点和扩展名都要小写比较）
ASSET_EXTS = (".uasset", ".uexp", ".ubulk", ".ufont", ".uptnl")


def profiles_dir() -> str:
    """
    打包配置文件的存放目录。

    优先级：settings.ini 里的 profile_dir > 当前项目的独立 profiles 目录 >
    旧版全局 <程序根>\\config\\profiles。
    """
    d = clean_path(settings.get("profile_dir", ""))
    if d:
        return d
    try:
        from projects import active_project_profiles_dir
        p = active_project_profiles_dir()
        if p:
            return p
    except Exception:
        pass
    return paths.profiles_dir()


def _profile_path(name: str) -> str:
    return os.path.join(profiles_dir(), safe_filename(name) + ".json")


# ===========================================================================
# 配置存取
# ===========================================================================

def list_profiles() -> list:
    """列出所有打包配置，返回 [{"name", "path", "mtime"}]，按名字排序"""
    d = profiles_dir()
    out = []
    if not os.path.isdir(d):
        return out
    try:
        for entry in sorted(os.listdir(d)):
            if not entry.lower().endswith(".json"):
                continue
            full = os.path.join(d, entry)
            if not os.path.isfile(full):
                continue
            info = load_profile_from_file(full)
            name = info.get("name") or entry[:-5]
            out.append({"name": name, "path": full,
                        "mtime": os.path.getmtime(full)})
    except Exception:
        pass
    return out


def load_profile_from_file(path: str) -> dict:
    """读一个配置文件。坏了返回空 dict（不让程序起不来）"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def load_profile(name: str) -> dict:
    p = load_profile_from_file(_profile_path(name))
    if p:
        p.setdefault("name", name)
        p.setdefault("items", [])
    return p


def save_profile(profile: dict) -> str:
    """保存配置，返回文件路径"""
    d = profiles_dir()
    boundary.safe_makedirs(d, purpose="保存打包配置目录")
    name = (profile.get("name") or "").strip()
    path = _profile_path(name)
    payload = {
        "name": name,
        "note": profile.get("note", ""),
        "install_dir": profile.get("install_dir", ""),
        "items": profile.get("items", []),
        # 保留带 # 注释的原始文本；老配置没有这个字段时回退成空串，
        # 下次编辑对话框会自行用 items 重建，兼容性不受影响。
        "raw_text": profile.get("raw_text", ""),
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    # ensure_ascii=False + utf-8，中文也好读
    with boundary.safe_open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return path


def delete_profile(name: str) -> bool:
    path = _profile_path(name)
    try:
        if os.path.isfile(path):
            boundary.safe_remove(path, purpose="删除打包配置")
            return True
    except Exception:
        pass
    return False


# ===========================================================================
# 输入归一化
# ===========================================================================

def normalize_entry(raw: str, content_dir: str, project_name: str = "",
                    cooked_root: str = "") -> tuple:
    r"""
    把用户的一行输入归一化成一个 item。

    支持的写法（都认）：
        磁盘绝对路径      <工程>\Content\UI\UI_Attention_NoGore1.uasset
        磁盘绝对目录      <工程>\Content\UI
        已烘焙路径        <工程>\Saved\Cooked\Windows\...\Content\UI
        UE 包路径         /Game/UI/UI_Attention_NoGore1
        UE 包路径(带扩展) /Game/UI/UI_Attention_NoGore1.uasset
        工程包路径        <工程名>/Content/UI/UI_Attention_NoGore1
        Content 相对路径  UI\UI_Attention_NoGore1       （直接写也认）

    参数:
        raw:           一行原始输入
        content_dir:   工程未烘焙的 Content 目录
        project_name:  目标工程名（用于剥掉 "<工程名>/Content/" 前缀）
        cooked_root:   已烘焙的 Content 目录（用于把已烘焙路径还原成相对路径）

    返回: (item: dict|None, error: str)
        成功时 error 为空串；失败时 item 为 None。
    """
    # ★ 先处理 UE 包路径 /Game/... —— 不能先过 clean_path：
    #   clean_path 里的 os.path.normpath 会把 "/Game/UI" 的前导斜杠吃掉，
    #   变成 "Game\UI"，后面就认不出来了。
    raw_l = (raw or "").strip().strip('"\'').strip()
    low_raw = raw_l.replace("\\", "/").lower()

    if low_raw in ("/game", "/game/"):
        return None, _t("adv.err_content_root", raw=raw)
    if low_raw.startswith("/game/"):
        rel = raw_l[len("/Game/"):].replace("\\", "/").strip("/")
        return _classify(rel, content_dir)

    if low_raw.startswith("/engine/"):
        return None, _t("adv.err_engine_asset", raw=raw)

    s = clean_path(raw)
    if not s:
        return None, _t("adv.err_empty_line")

    low = s.lower().replace("\\", "/")

    # ---- 3. "<工程名>/Content/xxx" 这种带工程名的包路径写法 ----
    # 注意：截取 rel 要用原始的 s，不能用 lower 过的 low，
    # 否则路径会被全部小写掉。
    if project_name:
        pref = project_name.lower().replace("\\", "/").strip("/") + "/content/"
        if low.startswith(pref):
            rel = s.replace("\\", "/").strip("/")[len(pref):].strip("/")
            if rel:
                return _classify(rel, content_dir)

    # ---- 4. 绝对路径 ----
    if os.path.isabs(s):
        for base in (content_dir, cooked_root):
            if not base or not os.path.isdir(base):
                continue
            b = os.path.normpath(base).lower()
            p = os.path.normpath(s).lower()
            if p == b:
                return None, _t("adv.err_content_root", raw=raw)
            if p.startswith(b + os.sep):
                rel = os.path.relpath(s, base).replace("\\", "/")
                item, err = _classify(rel, content_dir)
                if item:
                    return item, ""
                return None, err
        return None, _t("adv.err_outside", raw=raw)

    # ---- 5. 相对路径：直接当 Content 下的相对路径 ----
    if low == "content":
        return None, _t("adv.err_content_root", raw=raw)
    if low.startswith("content/"):
        rel = s.replace("\\", "/").strip("/")[len("content/"):].strip("/")
        if not rel:
            return None, _t("adv.err_content_root", raw=raw)
        return _classify(rel, content_dir)

    return _classify(s.replace("\\", "/").strip("/"), content_dir)


def _classify(rel: str, content_dir: str) -> tuple:
    """把 Content 相对路径判定成 dir 还是 asset"""
    rel = (rel or "").replace("\\", "/").strip("/")
    if not rel:
        return None, _t("adv.err_content_root", raw=rel)

    # R15（时空拍板）：拒绝所有 .. 段 —— 相对路径不允许越出 Content 范围。
    if any(seg == ".." for seg in rel.split("/")):
        return None, _t("adv.err_dotdot", rel=rel)

    abs_path = os.path.join(content_dir, rel.replace("/", os.sep))

    if os.path.isdir(abs_path):
        return {"type": "dir", "rel": rel}, ""

    if os.path.isfile(abs_path):
        stem, ext = os.path.splitext(abs_path)
        if ext.lower() not in ASSET_EXTS:
            return None, _t("adv.err_not_asset", rel=rel)
        return {"type": "asset", "rel": rel[:-(len(ext))]}, ""

    # 没写扩展名也可能是资产
    if os.path.isfile(abs_path + ".uasset"):
        return {"type": "asset", "rel": rel}, ""

    return None, _t("adv.err_not_found", rel=rel)


def parse_entries(text: str, content_dir: str, project_name: str = "",
                  cooked_root: str = "") -> tuple:
    """
    解析多行输入框里的所有行。

    # 注释规则（一行的第一个 # 起，后面全是注释，整段丢掉）：
      · 行首就是 #（含前导空白）→ 整行跳过 = 暂时不打包这一项
      · 路径后面跟 # → 只解析 # 前面的路径，# 后是行尾备注，不影响打包
    空行照旧跳过。

    返回: (items, errors)
        errors: [("第 N 行", 原因), ...]
    """
    items, errors = [], []
    for i, raw in enumerate((text or "").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        item, err = normalize_entry(line, content_dir, project_name, cooked_root)
        if item:
            items.append(item)
        else:
            errors.append((f"第 {i} 行", err))
    return items, errors


def comment_warnings(text: str) -> list:
    """R18：路径本身含 # 时会被当成注释截断，这里逐行提示用户。

    不改变既有解析规则（第一个 # 起算注释），只把「可能被吞掉的路径」报出来。
    """
    out = []
    for i, raw in enumerate((text or "").splitlines(), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        cut = stripped.find("#")
        if cut < 0:
            continue
        tail = stripped[cut + 1:].strip()
        # 注释里像路径的片段（含反斜杠/正斜杠/盘符）才可能是被吞的路径
        if tail and ("\\" in tail or "/" in tail or re.match(r"^[A-Za-z]:", tail)):
            out.append(_t("adv.hash_warning", line=i, tail=tail))
    return out


def normalize_display_text(text: str, content_dir: str, project_name: str = "",
                           cooked_root: str = "") -> str:
    r"""
    把编辑框里的文本逐行归一化成「Content 相对路径 + 保留 # 注释」。

    用途有两个（都调用这个统一函数，避免两处逻辑漂移）：
      1) 打开老配置回显时 —— 老配置可能存了绝对路径，打开就显示相对路径；
      2) 点「确定」保存时   —— 保证 raw_text 落盘的一定是相对路径。

    每行：按第一个 # 拆成「路径」+「注释」；路径交给 normalize_entry 转成
    Content 相对路径，再用 _item_text 风格补回 .uasset；注释原样拼回。
    解析不了的行原样保留（真正的错误由 parse_entries 报错拦）。
    """
    out = []
    for raw in (text or "").splitlines():
        stripped = raw.strip()
        if not stripped:
            out.append(raw)
            continue
        cut = stripped.find("#")
        body = stripped[:cut].strip() if cut >= 0 else stripped
        comment = stripped[cut:] if cut >= 0 else ""
        if not body:
            out.append(raw)
            continue
        it, _err = normalize_entry(
            body, content_dir, project_name, cooked_root)
        if it:
            rel = it.get("rel", "")
            piece = rel + (".uasset" if it.get("type") == "asset" else "")
            out.append(piece + ("   " + comment if comment else ""))
        else:
            out.append(raw)
    return "\n".join(out)


def as_item(x) -> dict:
    """
    把 items 里的一项补成 {"type", "rel"}。

    ★ 为什么需要：配置文件里 items 允许写成裸字符串（手写 json、旧版本配置、
      或者用户直接编辑 packprofiles/*.json 都会这样）。下游的 dedupe_items /
      ContentPacker.stage 一律按 dict 取值，不做这层兼容就会抛
      ``'str' object has no attribute 'get'``，整轮打包直接失败。
    """
    if isinstance(x, dict):
        rel = str(x.get("rel") or "").strip().strip("/\\")
        itype = x.get("type") or ""
    else:
        rel = str(x or "").strip().strip("/\\")
        itype = ""
    if itype not in ("asset", "dir"):
        itype = ("asset" if os.path.splitext(rel)[1].lower() in ASSET_EXTS
                 else "dir")
    return {"type": itype, "rel": rel}


def dedupe_items(items: list) -> tuple:
    r"""
    去重，并且把被父目录覆盖的子项吸收掉。

    例：同时给了 Mods\Foo 和 Mods\Foo\Bar.uasset，只保留前者 ——
    后者已经在前者里面了，重复烤/重复打包都是白费时间。

    返回: (去重后的 items, 被吃掉的子项列表)
    """
    # 0) 兼容裸字符串（见 as_item 的说明）
    items = [as_item(i) for i in items]
    items = [i for i in items if i["rel"]]

    # 1) 完全一样的重复项先去掉
    unique, seen = [], set()
    for i in items:
        key = (i.get("type"), i.get("rel"))
        if key not in seen:
            seen.add(key)
            unique.append(i)

    dirs = [i for i in unique if i.get("type") == "dir"]
    assets = [i for i in unique if i.get("type") == "asset"]

    # 2) 目录之间：保留最靠上的父目录
    kept_dirs = []
    for d in sorted(dirs, key=lambda x: x["rel"]):
        if any(d["rel"] == k["rel"] or d["rel"].startswith(k["rel"] + "/")
               for k in kept_dirs):
            continue
        kept_dirs.append(d)

    # 3) 落在已保留目录范围内的子项（目录或资产）统统吸收
    absorbed = []
    kept_assets = []
    for a in assets:
        if any(a["rel"] == d["rel"] or a["rel"].startswith(d["rel"] + "/")
               for d in kept_dirs):
            absorbed.append(a["rel"])
            continue
        kept_assets.append(a)
    for d in dirs:
        if all(d["rel"] != k["rel"] for k in kept_dirs):
            absorbed.append(d["rel"])

    return kept_assets + kept_dirs, absorbed


# ===========================================================================
# 添加 / 编辑配置 的对话框
# ===========================================================================

class ProfileDialog(QDialog):
    """
    新建 / 编辑一个打包配置。

    包名：只决定输出的 pak 文件名，不参与 pak 内的目录结构。
    项目：每行一个，可以是目录也可以是资产；支持粘贴绝对路径、UE 包路径、
          也可以点「选资产」「选目录」多选。
    """

    def __init__(self, parent, content_dir: str, project_name: str = "",
                 cooked_root: str = "", existing_names: list = None,
                 profile: dict = None):
        super().__init__(parent)
        self.content_dir = content_dir
        self.project_name = project_name
        self.cooked_root = cooked_root
        self.existing_names = [n.lower() for n in (existing_names or [])]
        self.profile = profile or {}

        editing = bool(self.profile)
        self.setWindowTitle(_t("adv.edit_title") if editing
                            else _t("adv.add_title"))
        self.resize(660, 520)

        root = QVBoxLayout(self)

        # ---- 包名 ----
        # 注意：这一行只能加进 group 的布局里。之前两边都 addLayout 过一次，
        # 结果对话框里"包名"重复出现两遍（Qt 会把同一个 layout 挪来挪去）。
        row_name = QHBoxLayout()
        self.edit_name = QLineEdit(self.profile.get("name", ""))
        self.edit_name.setPlaceholderText(_t("adv.name_ph"))
        self.edit_name.setToolTip(_t("adv.name_tip"))
        row_name.addWidget(self.edit_name, 1)

        group_name = QGroupBox(_t("adv.group_name"))
        lay_gn = QVBoxLayout(group_name)
        lay_gn.addLayout(row_name)
        lbl_hint = QLabel(_t("adv.group_name_hint"))
        lbl_hint.setWordWrap(True)
        lay_gn.addWidget(lbl_hint)
        root.addWidget(group_name)

        # ---- 项目列表 ----
        group_items = QGroupBox(_t("adv.group_items"))
        lay_items = QVBoxLayout(group_items)

        # 常驻的 # 注释说明（放在输入框上方，随时可见，不依赖 placeholder）
        lbl_comment = QLabel(_t("adv.items_comment_hint"))
        lbl_comment.setWordWrap(True)
        lay_items.addWidget(lbl_comment)

        self.text_items = QTextEdit()
        self.text_items.setPlaceholderText(_t("adv.items_ph"))
        self.text_items.setToolTip(_t("adv.items_tip"))
        # ★ 注释要能"暂时禁用、以后恢复"：优先回显保存的原始文本（含 # 注释），
        #   老配置没有 raw_text 字段时，才退回用 items 重建。
        #   两种情况都过 normalize_display_text：老配置里可能存着绝对路径，
        #   打开就归一化成相对路径（配置约定只存相对路径、换机器能用）。
        raw = self.profile.get("raw_text")
        if raw is None:
            raw = "\n".join(
                self._item_text(i) for i in self.profile.get("items", []))
        else:
            raw = normalize_display_text(
                raw, content_dir, project_name, cooked_root)
        self.text_items.setPlainText(raw)
        lay_items.addWidget(self.text_items, 1)

        row_pick = QHBoxLayout()
        self.btn_pick_asset = QPushButton(_t("adv.btn_pick_asset"))
        self.btn_pick_asset.clicked.connect(self.pick_assets)
        self.btn_pick_dir = QPushButton(_t("adv.btn_pick_dir"))
        self.btn_pick_dir.clicked.connect(self.pick_dirs)
        row_pick.addWidget(self.btn_pick_asset)
        row_pick.addWidget(self.btn_pick_dir)
        row_pick.addStretch(1)
        lay_items.addLayout(row_pick)

        root.addWidget(group_items, 1)

        # ---- 自动安装位置（打包安装测试用，每个配置单独指定）----
        row_inst = QHBoxLayout()
        row_inst.addWidget(QLabel(_t("adv.install_dir_label")))
        self.edit_install_dir = QLineEdit(self.profile.get("install_dir", ""))
        self.edit_install_dir.setToolTip(_t("pipeline.adv_install_dir_hint"))
        self.edit_install_dir.setPlaceholderText(_t("adv.install_dir_ph"))
        row_inst.addWidget(self.edit_install_dir, 1)
        btn_inst_browse = QPushButton(_t("btn.browse"))
        btn_inst_browse.clicked.connect(self.browse_install_dir)
        row_inst.addWidget(btn_inst_browse)
        root.addLayout(row_inst)

        # ---- 备注 ----
        row_note = QHBoxLayout()
        row_note.addWidget(QLabel(_t("adv.note_label")))
        self.edit_note = QLineEdit(self.profile.get("note", ""))
        row_note.addWidget(self.edit_note, 1)
        root.addLayout(row_note)

        # ---- 按钮 ----
        row_btn = QHBoxLayout()
        row_btn.addStretch(1)
        btn_ok = QPushButton(_t("msg.ok_save"))
        btn_ok.setFixedWidth(100)
        btn_ok.clicked.connect(self.on_accept)
        btn_cancel = QPushButton(_t("btn.cancel"))
        btn_cancel.setFixedWidth(90)
        btn_cancel.clicked.connect(self.reject)
        row_btn.addWidget(btn_ok)
        row_btn.addWidget(btn_cancel)
        root.addLayout(row_btn)

        if editing:
            self.edit_name.setEnabled(False)   # 名字就是文件名，改了要搬家

    # ---------------- 辅助 ----------------

    @staticmethod
    def _item_text(item: dict) -> str:
        rel = item.get("rel", "")
        # 磁盘写法最好认：和包路径二选一都行，这里给磁盘相对 Content
        return rel + (".uasset" if item.get("type") == "asset" else "")

    def _start_dir(self) -> str:
        return self.content_dir or ""

    def browse_install_dir(self):
        """浏览：这个配置的自动安装位置（游戏 MOD 目录）"""
        folder = QFileDialog.getExistingDirectory(
            self, _t("adv.install_dir_browse"),
            self.edit_install_dir.text() or "",
            QFileDialog.Option.ShowDirsOnly)
        if folder:
            self.edit_install_dir.setText(clean_path(folder))

    def _append_lines(self, lines: list):
        # ★ 选资产/目录后立刻归一化成相对路径，界面所见即所得；
        #   不再把 K:\...\Content\... 的绝对路径塞进编辑框。
        lines = normalize_display_text(
            "\n".join(lines), self.content_dir,
            self.project_name, self.cooked_root).splitlines()
        cur = self.text_items.toPlainText()
        existing = [l.strip() for l in cur.splitlines() if l.strip()]
        for ln in lines:
            if ln not in existing:
                existing.append(ln)
        self.text_items.setPlainText("\n".join(existing))

    def pick_assets(self):
        """多选 .uasset 文件"""
        names, _ = QFileDialog.getOpenFileNames(
            self, _t("adv.pick_asset_title"), self._start_dir(),
            "UE 资产 (*.uasset);;所有文件 (*)")
        if names:
            self._append_lines([clean_path(n) for n in names])

    def pick_dirs(self):
        """
        多选目录。

        Qt 原生对话框一次只能选一个目录，这里关掉原生、把列表视图改成多选，
        就能 Ctrl/Shift 多选了。另外原生框里混选文件和目录是不行的，
        所以这两个动作做成了两个按钮。
        """
        dlg = QFileDialog(self, _t("adv.pick_dir_title"), self._start_dir())
        dlg.setFileMode(QFileDialog.FileMode.Directory)
        dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        for view_name in ("listView", "treeView"):
            view = dlg.findChild(QListView, view_name)
            if view is None:
                view = dlg.findChild(QTreeView, view_name)
            if view is not None:
                view.setSelectionMode(
                    QAbstractItemView.SelectionMode.ExtendedSelection)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            picked = [clean_path(p) for p in dlg.selectedFiles() if p]
            if picked:
                self._append_lines(picked)

    # ---------------- 保存 ----------------

    def on_accept(self):
        name = (self.edit_name.text() or "").strip()
        if not name:
            QMessageBox.warning(self, _t("msg.tip"), _t("adv.err_no_name"))
            return
        if safe_filename(name) != name:
            reply = QMessageBox.question(
                self, _t("msg.tip"),
                _t("adv.err_name_invalid", name=name, fixed=safe_filename(name)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes)
            if reply != QMessageBox.StandardButton.Yes:
                return
            name = safe_filename(name)
            self.edit_name.setText(name)

        # 编辑时不参与重名检查（名字锁死本来就改不了）
        if not self.profile and name.lower() in self.existing_names:
            QMessageBox.warning(self, _t("msg.tip"),
                                _t("adv.err_name_exists", name=name))
            return

        items, errors = parse_entries(
            self.text_items.toPlainText(), self.content_dir,
            self.project_name, self.cooked_root)
        if errors:
            detail = "\n".join(f"{where}: {why}" for where, why in errors[:15])
            if len(errors) > 15:
                detail += "\n" + _t("adv.err_more", count=len(errors) - 15)
            QMessageBox.warning(self, _t("adv.parse_fail_title"),
                                _t("adv.parse_fail", count=len(errors))
                                + "\n\n" + detail)
            return
        # R18：含 # 的合法路径会被注释规则吞掉，立即提示（不改既有解析规则）
        warns = comment_warnings(self.text_items.toPlainText())
        if warns:
            QMessageBox.warning(self, _t("msg.tip"), "\n\n".join(warns[:10]))
        if not items:
            QMessageBox.warning(self, _t("msg.tip"), _t("adv.err_no_items"))
            return

        items, absorbed = dedupe_items(items)
        if absorbed:
            QMessageBox.information(
                self, _t("msg.tip"),
                _t("adv.absorbed", count=len(absorbed))
                + "\n  " + "\n  ".join(absorbed[:10]))

        # R16：自动安装位置校验（留空 = 不自动装，不校验）
        install_dir = clean_path(self.edit_install_dir.text())
        if install_dir:
            if not os.path.isabs(install_dir):
                QMessageBox.warning(
                    self, _t("msg.tip"),
                    _t("adv.err_install_rel", path=install_dir))
                return
            if not os.path.isdir(install_dir):
                QMessageBox.warning(
                    self, _t("msg.tip"),
                    _t("adv.err_install_notdir", path=install_dir))
                return
            try:
                ok, why = boundary.check_game_install(install_dir)
                if not ok:
                    QMessageBox.warning(
                        self, _t("msg.tip"),
                        _t("adv.err_install_out", path=install_dir, error=why))
                    return
            except Exception as e:
                QMessageBox.warning(
                    self, _t("msg.tip"),
                    _t("adv.err_install_out", path=install_dir, error=e))
                return

        self.profile = {
            "name": name,
            "note": (self.edit_note.text() or "").strip(),
            # 这个配置专属的自动安装位置（打包安装测试用；留空=不自动装）
            "install_dir": install_dir,
            "items": items,
            # ★ 归一化后落盘：路径转成 Content 相对路径、# 注释完整保留。
            #   否则点「选资产」加进来的绝对路径会原样存下，下次打开又是
            #   K:\...\Content\...（配置约定只存相对路径、换机器能用）。
            "raw_text": normalize_display_text(
                self.text_items.toPlainText(), self.content_dir,
                self.project_name, self.cooked_root),
        }
        self.accept()

    def get_profile(self) -> dict:
        return self.profile


# ===========================================================================
# 一条龙：烘焙 →（必要时降级）→ 打包
# ===========================================================================

class AdvancedWorker(QThread):
    """
    把选中的打包配置跑完：**局部烘焙 → 合并打包**。

    烘焙分两步走（最多启动两次引擎）：
      第一遍：目录用 -CookDir，资产用 -map= 精确烤
      第二遍：只对"没烤出来 / 超时"的资产降级 —— 改为烤它所在的整个目录，
              并且**保留第一遍已经成功的 -map=**（少了它们，下一次 -iterate
              会把上一次的成果当垃圾回收掉）
    """

    log_signal = pyqtSignal(str)
    status_signal = pyqtSignal(str)
    progress_signal = pyqtSignal(float)
    finished_signal = pyqtSignal(bool, str)

    def __init__(self, ctx: dict, profiles: list):
        super().__init__()
        self.ctx = ctx
        self.profiles = profiles
        self._cancelled = False
        self.packer_ref = None
        # 打包安装测试用：成功的产物 [(配置名, pak路径, 安装位置), ...]
        self.packed = []

    # ---------------- 对外 ----------------

    def cancel(self):
        self._cancelled = True
        if self.packer_ref is not None:
            try:
                self.packer_ref.cancel()
            except Exception:
                pass

    def log(self, msg: str):
        self.log_signal.emit(str(msg))

    # ---------------- 主流程 ----------------

    def run(self):
        try:
            self._run()
        except Exception as e:
            self.status_signal.emit(_t("adv.status_fail"))
            self.log(f"❌ 出错：{e}")
            self.finished_signal.emit(False, str(e))

    def _run(self):
        ctx = self.ctx
        content_dir = ctx["content_dir"]
        cooked_root = ctx["cooked_content_root"]
        project_name = ctx["project_name"]

        self.log("=" * 56)
        self.log(_t("adv.start", count=len(self.profiles)))
        self.log(_t("adv.project_file", path=ctx["uproject"]))
        self.log(_t("adv.content_dir", path=content_dir))
        self.log(_t("adv.cooked_root", path=cooked_root))
        self.log("=" * 56)

        # ---- 1. 汇总所有配置的项目（去重、吸收子项）----
        raw_items = []
        for p in self.profiles:
            for i in p.get("items", []):
                it = as_item(i)
                if not it["rel"]:
                    continue
                # ★ 以磁盘实际情况再校正一次：配置里写成裸字符串、或者
                #   类型标错（目录写成了 asset），这里都会按真实路径纠正。
                fixed, _err = normalize_entry(it["rel"], content_dir,
                                              project_name, cooked_root)
                raw_items.append(fixed or it)
        items, absorbed = dedupe_items(raw_items)
        assets = [i for i in items if i.get("type") == "asset"]
        dirs = [i for i in items if i.get("type") == "dir"]
        self._assets, self._dirs = assets, dirs
        abs_dirs = [os.path.join(content_dir, d["rel"].replace("/", os.sep))
                    for d in dirs]

        if absorbed:
            self.log(_t("adv.absorbed_log", count=len(absorbed)))
            for a in absorbed[:20]:
                self.log(f"    · {a}")
        self.log(_t("adv.summary", assets=len(assets), dirs=len(dirs)))
        for d in dirs:
            self.log(f"    目录 {d['rel']}")
        for a in assets:
            self.log(f"    资产 {a['rel']}")

        if not items:
            self.finished_signal.emit(False, _t("adv.no_items"))
            return

        # 单资产的父目录也要进 cook 范围：真·局部方案里，这些目录会被枚举成
        # -Map= 包（build_cook_args 在没显式 map_paths 时从 cook_dirs 枚举），
        # 没有它引擎会退回默认 seed 烤整个工程。
        asset_dirs = []
        for a in assets:
            parent = os.path.dirname(a["rel"])
            if not parent:
                # 资产直接躺在 Content 根下，降级等于烤整个 Content，太大了
                self.log(_t("adv.degrade_root", rel=a["rel"]))
                continue
            d = os.path.join(content_dir, parent.replace("/", os.sep))
            if os.path.isdir(d) and d not in asset_dirs:
                asset_dirs.append(d)

        all_dirs = list(dict.fromkeys(abs_dirs + asset_dirs))

        if all_dirs and self.log:
            self.log(_t("adv.cook_scope", count=len(all_dirs)))
            for d in all_dirs:
                self.log(f"    ↳ {d}")

        # ---- 2. 烘焙 ----
        missing_after = []
        do_cook = ctx.get("do_cook", True)
        # ★ auto：产物齐就直接打包；有项目还没烤过才补烤。这样「打包」按钮
        #   既不会因为没烤过而报「未 cook」，也不会每次都无谓重烤。
        if do_cook == "auto":
            _ok0, _miss0 = self._check(cooked_root, dirs, assets)
            # ★ 不只查存在：产物在但源文件更新（过期产物）也要重烤，
            #   否则「打包安装测试」会拿旧内容装进游戏。
            _stale0 = self._stale_products(dirs, assets) if not _miss0 else []
            if _miss0 or _stale0:
                if _stale0 and not _miss0:
                    self.log(_t("adv.stale_cook", count=len(_stale0)))
                    for _r in _stale0:
                        self.log(f"    ↻ {_r}")
                else:
                    self.log(_t("adv.autocook", count=len(_miss0)))
                do_cook = True
            else:
                self.log(_t("adv.skip_cook"))
                do_cook = False
        if do_cook:
            if assets and self.ctx.get("precise_mode"):
                # 实验路线：先 -map= 精确烤，缺的再降级烤目录
                ok_list, missing_list = self._bake_precise(
                    assets, all_dirs, cooked_root)
                if missing_list and not self._cancelled:
                    missing_after = self._bake_degraded(
                        missing_list, ok_list, all_dirs, cooked_root)
            elif all_dirs:
                expected = {}
                for a in assets:
                    expected[a["rel"]] = os.path.join(
                        cooked_root, a["rel"].replace("/", os.sep) + ".uasset")
                for d in dirs:
                    expected[d["rel"]] = os.path.join(
                        cooked_root, d["rel"].replace("/", os.sep))
                self._run_cook(all_dirs, [], expected, "1/1")
                _, missing_after = self._check(cooked_root, dirs, assets)
                # ★ 漏烤补救（非破坏式）：第一遍增量烘焙偶尔会跳过"cook 状态说
                #   done、但磁盘实际没产出"的资产。按 2026-10-31 锁定规则，禁止
                #   删除项目烘焙产物，所以这里不再"删目录/Metadata"来强制重烤，
                #   而是再跑一次真·局部烘焙（-cooksinglepackage -Map=<显式包>
                #   -iterate），靠显式点名 + 增量让引擎重新烤这些资产。
                #   reset_cook_state 内部会被 boundary 护栏拦下（跳过删除、返回
                #   False），不影响流程。其它 MOD 的产物原封不动留在磁盘。
                if missing_after and not self._cancelled:
                    self.log(_t("adv.rebake_force",
                               count=len(missing_after)))
                    platform_root = os.path.dirname(cooked_root.rstrip(os.sep))
                    reset_cook_state(platform_root, [d["rel"] for d in dirs],
                                     log=self.log)
                    self._run_cook(all_dirs, [], expected, "1/1 局部重烤",
                                   no_iterate=False)
                    _, missing_after = self._check(cooked_root, dirs, assets)
            else:
                self.finished_signal.emit(False, _t("adv.nothing_to_cook"))
                return
        else:
            self.log(_t("adv.skip_cook"))

        if self._cancelled:
            self.finished_signal.emit(False, _t("adv.cancelled"))
            return

        if missing_after:
            self.log(_t("adv.cook_missing", count=len(missing_after)))
            for m in missing_after[:20]:
                self.log(f"    ❌ {m}")
            self.status_signal.emit(_t("adv.status_fail"))
            self.finished_signal.emit(
                False, _t("adv.cook_fail", items=", ".join(missing_after[:10])))
            return

        self.log("-" * 56)
        self.log(_t("adv.cook_ok"))

        if not ctx.get("pack", True):
            self.status_signal.emit(_t("adv.status_cooked"))
            self.finished_signal.emit(True, _t("adv.cooked_only_done"))
            return

        # ---- 3. 每个配置打一个 pak ----
        total = len(self.profiles)
        ok_count, fail_count = 0, 0
        done = []
        for idx, p in enumerate(self.profiles, 1):
            if self._cancelled:
                break
            name = p.get("name") or "Profile"
            items_p = dedupe_items(p.get("items", []))[0]
            self.status_signal.emit(_t("adv.packing", name=name,
                                       i=idx, total=total))
            self.log("-" * 56)
            self.log(_t("adv.pack_start", name=name, count=len(items_p)))

            packer = ContentPacker(ctx["pack_config"])
            self.packer_ref = packer
            result = packer.pack(cooked_root, items_p, name,
                                 self._progress_callback)

            if result.status == PackerStatus.COMPLETED:
                ok_count += 1
                done.append((name, result.output_file, result.file_size))
                self.log(_t("adv.pack_ok", name=name, file=result.output_file,
                            size=self._size(result.file_size)))
            else:
                fail_count += 1
                self.log(_t("adv.pack_fail", name=name,
                            error=result.error_message))
            self.packer_ref = None

        if self._cancelled:
            self.finished_signal.emit(False, _t("adv.cancelled"))
            return

        self.progress_signal.emit(100.0)
        self.status_signal.emit(_t("adv.status_done"))
        summary = _t("adv.all_done", ok=ok_count, fail=fail_count,
                     total=total, version=EXPECTED_PAK_VERSION)
        for name, path, _size in done:
            summary += f"\n  · {name}.pak"
        self.log("=" * 56)
        self.log(summary)
        # 打包安装测试用：把 (配置名, pak路径, 该配置安装位置) 留下，
        # 供 on_done 逐配置安装（每个配置单独指定安装位置）。
        self.packed = [(name, path, p.get("install_dir", ""))
                       for name, path, _size in done
                       for p in self.profiles
                       if (p.get("name") or "Profile") == name]
        self.finished_signal.emit(fail_count == 0, summary)

    # ---------------- 烘焙的两遍 ----------------

    def _bake_precise(self, assets, abs_dirs, cooked_root):
        """
        实验路线（precise_map_mode=1 才启用）：地图用 -map= 精确烤。

        ★ -map= 只认 .umap。喂一个普通 .uasset 进去，引擎不报错，而是
          退回默认 seed 把整个工程烤一遍（实测 6481 个包）。所以这里按后缀
          分流：.umap 走 -map=，其余资产退回"烤它所在目录"。

        注意 cook 范围（目录）依然要带上 —— 少了它，引擎同样会按默认 seed 烤整个工程。
        这一遍结束后必须逐个验产物：-map= 最典型的失败方式是
        "命令没报错，但一个文件都没烤出来"。

        返回 (烤出来的 rel 列表, 没烤出来的 rel 列表)
        """
        maps = [a for a in assets if a["rel"].lower().endswith(".umap")]
        others = [a for a in assets if not a["rel"].lower().endswith(".umap")]
        map_paths = ["/Game/" + a["rel"] for a in maps]

        extra_dirs = list(abs_dirs)
        for a in others:
            parent = os.path.dirname(a["rel"])
            if not parent:
                continue
            d = os.path.join(self.ctx["content_dir"], parent.replace("/", os.sep))
            if os.path.isdir(d) and d not in extra_dirs:
                extra_dirs.append(d)

        if map_paths:
            self.log(_t("adv.precise_maps", n=len(map_paths)))
        if others:
            self.log(_t("adv.precise_dirs", n=len(others),
                        dirs=len(extra_dirs) - len(abs_dirs)))

        expected = {a["rel"]: os.path.join(
            cooked_root, a["rel"].replace("/", os.sep) + ".uasset")
            for a in assets}
        for d in getattr(self, "_dirs", []):
            expected[d["rel"]] = os.path.join(
                cooked_root, d["rel"].replace("/", os.sep))
        self._run_cook(extra_dirs, map_paths, expected, "1/2")
        if self._cancelled:
            return [], []
        ok_list, missing = self._check(cooked_root, [], assets)
        if missing:
            self.log(_t("adv.precise_missing", count=len(missing)))
            for m in missing[:20]:
                self.log(f"    ⚠ {m}")
        return ok_list, missing

    def _bake_degraded(self, missing_assets, ok_assets, abs_dirs, cooked_root):
        """
        第二遍：把没烤出来的资产降级成"烤它所在的整个目录"。

        保留已成功的 -map=：下一轮 -iterate 如果 cook 集合变了，
        引擎可能把上一轮的产物清掉。
        """
        extra_dirs = []
        for rel in missing_assets:
            parent = os.path.dirname(rel)
            if not parent:
                # 资产直接在 Content 根下 —— 降级等于烤整个 Content，太大了，不干
                self.log(_t("adv.degrade_root", rel=rel))
                continue
            d = os.path.join(self.ctx["content_dir"], parent.replace("/", os.sep))
            if os.path.isdir(d) and d not in extra_dirs:
                extra_dirs.append(d)
        if not extra_dirs:
            return missing_assets

        keep_maps = ["/Game/" + r for r in ok_assets]
        keep_expected = {r: os.path.join(
            cooked_root, r.replace("/", os.sep) + ".uasset") for r in ok_assets}
        expected = {}
        missing_as_assets = [{"type": "asset", "rel": r} for r in missing_assets]
        for a in missing_as_assets:
            expected[a["rel"]] = os.path.join(
                cooked_root, a["rel"].replace("/", os.sep) + ".uasset")
        if keep_expected:
            expected.update(keep_expected)

        self.log(_t("adv.degrade", count=len(missing_assets),
                    dirs=len(extra_dirs)))
        for d in extra_dirs:
            self.log(f"    ↳ {d}")

        # ★ 降级重烤：第一遍若因 -iterate 增量状态漏烤，这里再跑一次真·局部烘焙。
        #   按锁定规则不删项目文件，reset_cook_state 被 boundary 拦下（跳过删除），
        #   直接带 -iterate 重烤本次选定的目录 + 保留已成功的 -map= —— 范围只限
        #   abs_dirs+extra_dirs，其它 MOD 的产物原封不动留在磁盘。
        content_dir = self.ctx.get("content_dir", "")
        platform_root = os.path.dirname(cooked_root.rstrip(os.sep))
        reset_dirs = []
        for d in (abs_dirs + extra_dirs):
            if content_dir and d.startswith(content_dir):
                rel = os.path.relpath(d, content_dir).replace(os.sep, "/")
            else:
                rel = os.path.basename(d)
            reset_dirs.append(rel)
        reset_cook_state(platform_root, reset_dirs, log=self.log)
        self._run_cook(abs_dirs + extra_dirs, keep_maps, expected, "2/2",
                       no_iterate=False)
        if self._cancelled:
            return []
        _ok, missing = self._check(cooked_root, [], missing_as_assets)
        return missing

    # ---------------- 底层 ----------------

    def _progress_callback(self, progress, message):
        """给 ContentPacker 用的进度回调（签名跟 packer 那边的约定一致）"""
        if progress is not None:
            self.progress_signal.emit(float(progress.progress_percentage))
        if message:
            self.log(str(message))

    def _run_cook(self, dirs, map_paths, expected, stage, no_iterate=False):
        ctx = self.ctx
        # ★ 没有范围就直接拒发：既没 cook 目录也没 -Map= 包，等于"按默认 seed
        #   烤整个工程"，所以这里卡死，宁可不跑也不全量。
        if not dirs and not map_paths:
            raise ValueError(_t("adv.err_no_cookdir"))

        self.status_signal.emit(_t("adv.status_cooking", stage=stage))
        self.log("-" * 56)
        self.log(_t("adv.cook_stage", stage=stage))
        self.log(_t("adv.scope_limit", limit=self._scope_limit(dirs)))
        if no_iterate:
            # ★ 兜底重烤（只在"局部重置失败"这种极端情况下才会走到）：去掉
            #   -iterate。注意：UE 不带 -iterate 时会执行
            #   "Clearing all cooked content for platform Windows" 清空整个
            #   平台 cooked 缓存，范围外 MOD 的产物也会一起没——这不是局部烘焙，
            #   只是兜底保命用。正常漏烤走的是 reset_cook_state + 保留 -iterate。
            self.log("    ⚠ 兜底全量重烤：去掉 -iterate（会清空整平台 cooked 缓存，"
                     "范围外 MOD 产物一并丢失），仅局部重置失败时的保命手段。")
        # ★ 编辑器开着会和 cook 争抢 EditorDomain oplog / DDC，让启动和着色器
        #   编译阶段更慢、静默更久，严重时互相锁文件。检测到就提醒（不强制关）。
        if detect_editor_running():
            self.log("    ⚠ 检测到 Unreal Editor 正在运行：建议先关闭它再烘焙，"
                     "否则可能变慢、静默超时被拖长，甚至锁文件导致失败。")
        self.log("-" * 56)

        # 版本感知：UE4/UE5 都走 build_cook_args 的真·局部烘焙——纯命令行
        # -cooksinglepackage [-DisableUnsolicitedPackages] -Map= -iterate，
        # 绝不注入/改项目 ini、绝不删项目烘焙产物。
        res = run_cook_version_aware(
            ctx["engine_cmd"], ctx["uproject"], list(dirs), "Windows", map_paths,
            log=self.log,
            silence_timeout=ctx.get("silence_timeout", 0),
            max_timeout=ctx.get("max_timeout", 0),
            scope_limit=self._scope_limit(dirs),
            no_iterate=no_iterate,
            abort=lambda: self._cancelled,
        )
        self.log(_t("adv.cook_done_reason", msg=res.get("reason") or "正常结束"))
        if res.get("timed_out"):
            # 超范围/超时被砍掉时，别让流程继续去打包半产物
            self.log(_t("adv.cook_aborted"))
        return res

    def _scope_limit(self, dirs: list) -> int:
        r"""
        算出"这次最多允许烤多少个工程包"。

        目的只有一个：万一 -CookDir 被引擎无视，别让它在后台悄悄烤完整工程。
        估算办法是数请求目录里的源文件数，再留足冗余（依赖、贴图、
        自动生成的子包都会被一起拉进来，所以倍数给得比较宽）。
        """
        if settings.get("cook_scope_guard", "1").strip() not in ("1", "true",
                                                                 "yes", "on"):
            return 0
        manual = settings.get("cook_scope_limit", "").strip()
        if manual:
            try:
                return max(1, int(manual))
            except ValueError:
                pass

        n = 0
        for d in dirs:
            try:
                for _root, _dirs, files in os.walk(d):
                    n += sum(1 for f in files
                             if os.path.splitext(f)[1].lower() in ASSET_EXTS)
            except Exception:
                pass
        # 依赖链会拉进不少东西，给 8 倍 + 300 的冗余，再多就说明范围没收住
        return max(n * 8 + 300, 800)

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

    def _stale_products(self, dirs, assets) -> list:
        """找出「产物在、但源文件比产物新」的项目（rel 列表）。

        auto 只查存在性时，改过的源文件会被旧产物顶掉——「打包安装测试」
        装进游戏的还是上一次的内容（2026-12-07 时空实测踩坑）。
        """
        content_dir = self.ctx["content_dir"]
        cooked_root = self.ctx["cooked_content_root"]
        stale = []
        for d in dirs:
            src = os.path.join(content_dir, d["rel"].replace("/", os.sep))
            dst = os.path.join(cooked_root, d["rel"].replace("/", os.sep))
            if os.path.isdir(dst) and self._tree_mtime(src) > self._tree_mtime(dst):
                stale.append(d["rel"])
        for a in assets:
            src = None
            for ext in ASSET_EXTS:
                cand = os.path.join(
                    content_dir, (a["rel"] + ext).replace("/", os.sep))
                if os.path.isfile(cand):
                    src = cand
                    break
            dst = os.path.join(
                cooked_root, a["rel"].replace("/", os.sep) + ".uasset")
            if src and os.path.isfile(dst):
                try:
                    if os.path.getmtime(src) > os.path.getmtime(dst):
                        stale.append(a["rel"])
                except OSError:
                    pass
        return stale

    def _check(self, cooked_root, dirs, assets, since_ts=0.0):
        """检查产物在不在，返回 (有的, 缺的)"""
        expected = {}
        for d in dirs:
            expected[d["rel"]] = os.path.join(
                cooked_root, d["rel"].replace("/", os.sep))
        for a in assets:
            expected[a["rel"]] = os.path.join(
                cooked_root, a["rel"].replace("/", os.sep) + ".uasset")
        ok_list, missing, fresh = check_outputs(expected, since_ts)
        for name in ok_list:
            # 给了起始时间就能分辨"旧产物躺在那"和"这次真烤了"
            if since_ts and name not in fresh:
                self.log(f"    ⚠ {name}（产物存在，但本次没更新）")
            else:
                self.log(f"    ✅ {name}")
        for name in missing:
            self.log(f"    ❌ {name}")
        return ok_list, missing

    @staticmethod
    def _size(n: int) -> str:
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024.0:
                return f"{n:.1f} {unit}"
            n /= 1024.0
        return f"{n:.1f} TB"


# ===========================================================================
# 高级模式的进度窗
# ===========================================================================

class AdvancedDialog(QMainWindow):
    """复用打包/烘焙进度窗的界面，显示高级模式全流程日志"""

    log_signal = pyqtSignal(str)
    status_signal = pyqtSignal(str)

    def __init__(self, worker: AdvancedWorker, parent=None, on_done=None, quiet=False):
        super().__init__(parent)
        from ProgressDialog_ui import Ui_ProgressDialog
        self.ui = Ui_ProgressDialog()
        self.ui.setupUi(self)

        self.worker = worker
        # 打包安装测试用：成功后回传 worker 产出的 pak 列表 [(name, path), ...]
        self.on_done = on_done
        # 打包安装测试：完成后不弹结果窗，自动关闭；普通打包照旧提示。
        self.quiet = bool(quiet)
        self.setWindowTitle(_t("adv.dialog_title",
                               count=len(worker.profiles)))
        self.resize(720, 520)

        self.log_signal.connect(self.log_message)
        self.status_signal.connect(self.update_status)

        self.ui.cancelButton.setText(_t("btn.cancel"))
        self.ui.cancelButton.clicked.connect(self.on_cancel_clicked)
        if hasattr(self.ui, "minimizeButton"):
            self.ui.minimizeButton.clicked.connect(self.showMinimized)
        if hasattr(self.ui, "logTextEdit"):
            self.ui.logTextEdit.setReadOnly(True)
        if hasattr(self.ui, "progressBar"):
            self.ui.progressBar.setRange(0, 0)   # 无法预知进度，用忙碌条
        if hasattr(self.ui, "modProgressBar"):
            self.ui.modProgressBar.setVisible(False)

        self.update_status(_t("adv.status_preparing"))

        self.worker.log_signal.connect(self.log_message)
        self.worker.status_signal.connect(self.update_status)
        self.worker.finished_signal.connect(self.on_finished)
        self.worker.progress_signal.connect(self.on_progress)
        self.worker.start()

    # ---------------- 槽 ----------------

    def log_message(self, message: str):
        if hasattr(self.ui, "logTextEdit"):
            ts = time.strftime("%H:%M:%S", time.localtime())
            self.ui.logTextEdit.append(f"[{ts}] {message}")
            if hasattr(self.ui, "actionAutoScroll") and self.ui.actionAutoScroll.isChecked():
                sb = self.ui.logTextEdit.verticalScrollBar()
                sb.setValue(sb.maximum())

    def update_status(self, message: str):
        if hasattr(self.ui, "statusLabel"):
            self.ui.statusLabel.setText(f"{_t('adv.status_prefix')}: {message}")

    def on_progress(self, value: float):
        if hasattr(self.ui, "progressBar"):
            self.ui.progressBar.setRange(0, 100)
            self.ui.progressBar.setValue(int(value))

    def on_cancel_clicked(self):
        if self.worker.isRunning():
            self.worker.cancel()
            self.update_status(_t("adv.status_cancelling"))
            self.ui.cancelButton.setEnabled(False)
            self.log_message(_t("adv.cancel_log"))
        else:
            self.close()

    def on_finished(self, ok: bool, message: str):
        if hasattr(self.ui, "progressBar"):
            self.ui.progressBar.setRange(0, 100)
            self.ui.progressBar.setValue(100 if ok else 0)
        self.update_status(_t("adv.status_done") if ok
                           else _t("adv.status_fail"))
        self.log_message("-" * 56)
        self.log_message(message)
        self.ui.cancelButton.setText(_t("btn.close_short"))
        self.ui.cancelButton.setEnabled(True)

        if not self.quiet:
            if ok:
                QMessageBox.information(self, _t("adv.done_title"), message)
            else:
                QMessageBox.warning(self, _t("adv.fail_title"), message)

        # 打包安装测试：成功后接安装+启动。失败/取消一律不接（不装旧产物）。
        if ok and self.on_done:
            self.on_done(list(getattr(self.worker, "packed", [])))
        if self.quiet:
            # 完成即自动关闭，不留在屏幕上打断用户
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event):
        if self.worker.isRunning():
            reply = QMessageBox.question(
                self, _t("adv.confirm_close_title"),
                _t("adv.confirm_close"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        event.accept()
