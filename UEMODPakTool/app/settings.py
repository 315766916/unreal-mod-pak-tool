#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
设置持久化（settings.ini）

============================================================================
★ 设计原则：代码里不写死任何路径 / 文案
============================================================================

  所有具体路径（UE 工程目录、引擎目录、游戏安装目录、打包源……）
  一律不在 .py 源码里出现，只存在于 settings.ini 中，或由程序自动探测。

  这样做的目的：
    1. 源码可以安全上传到 GitHub，不会泄露个人目录结构；
    2. 换机器 / 换游戏 / 换引擎，改一个 ini 就行，不用改代码；
    3. settings.ini 本身不上传（见 .gitignore）。

  仓库里附带 settings.example.ini 作为模板，复制成 settings.ini 后填写即可。
  没有 settings.ini 时程序照常能跑，只是路径要手动填 —— 只会"提示你填"，
  不会崩溃，也不会偷偷猜一个路径去用。

============================================================================
★ 惰性创建
============================================================================

  启动时只读不写。文件不存在就安静跳过，绝不主动生成。
  只有真的有东西要记（用户改过某个可记忆项）才落盘。

============================================================================
★ 编码
============================================================================

  显式 UTF-8 读写。ini 里存中文路径，configparser 在 Windows 上默认按 gbk
  处理，换机器/换环境容易乱码，这里写死 utf-8。
"""

import configparser
import os
import shutil

import paths
import texts

# ===========================================================================
# 可记忆项的默认值
#
# ★ 全部为空字符串 —— 这里不能出现任何真实路径。
#   留空表示"还没配置"，程序会自动探测或提示用户填写。
# ===========================================================================

DEFAULTS = {
    # ---------------- 路径类 ----------------
    "engine_root": "",          # UE 引擎根目录（局部烘焙用）
    "scan_path": "",            # UE 工程路径（烘焙源 + 列出 MOD）
    "install_path": "",         # 游戏 MOD 安装目录（一键安装用）
    "cooked_mods_root": "",     # 已烘焙(Cooked)的 Mods 目录（真正的打包源；留空=自动探测）
    "unreal_pak_path": "",      # UnrealPak.exe 路径（留空=自动探测，必须用 UE4 版！）
    # UE4 版优先；auto=自动回退（默认），ue4=只用 UE4 版，engine=只用引擎自带，
    # custom=只用 unreal_pak_path 指定的那一份。引擎自带会打出 v11，需知情使用。
    "pak_exe_mode": "auto",
    "game_exe_path": "",        # 兼容老配置：旧版「游戏exe」框的内容（已并入 game_launch_cmd）
    "game_launch_args": "",     # 兼容老配置：旧版「启动参数」框的内容
    "game_launch_cmd": "",      # 游戏启动命令行（整行 cmd，如 steam://rungameid/2642680 -fileopenlog）

    # ---------------- 参数类 ----------------
    "project_name": "",         # 目标游戏工程名（pak 内顶层目录名）
    "last_merged_name": "",     # 合并包文件名（界面输入框可配置，改后自动保留）
    "game_pak_name_pattern": "",  # 撞名判定正则（[Detect] 段，留空用内置规则）

    # ---------------- 高级模式 ----------------
    "profile_dir": "",          # 打包配置的存放目录（留空=<程序根>\config\profiles）
    "precise_silence_timeout": "",  # 烘焙：沉默上限（秒）
    "precise_max_timeout": "",      # 烘焙：总时长上限（秒）
    "precise_map_mode": "",     # 是否用 -map= 精确烤单个资产（默认关，见下）
    "cook_scope_guard": "",     # 是否启用"全量烘焙兜底"检测（默认开）
    "cook_scope_limit": "",     # 最多允许烤多少个工程包（留空=自动估算）
}

# 多行列表项（ini 里用缩进续行写多条），以及它们所在的段
LIST_KEYS = {
    "install_dir_candidates": "Detect",   # 游戏 MOD 安装目录候选（自上而下优先）
}

# 单行项所在的段；没列出的都在主段 SECTION
SECTION_OVERRIDES = {
    "game_pak_name_pattern": "Detect",    # 判定"和游戏原 pak 撞名"的正则
}

# 这些 key 留空时用的兜底值（不含任何个人路径信息）
FALLBACKS = {
    # ★ 目标工程名默认留空：这是必填项（界面带红星，空值时操作按钮灰锁），
    #   不再预填 "HalfSwordUE5" 这种具体工程名（2026-12-07 时空要求）。
    #   打包前用户必须自己填，pak 内顶层目录名完全跟着界面走。
    "project_name": "",
    "last_merged_name": "MergedMods",
    # 高级模式的精确烘焙超时（秒）—— 见 cooker.run_cook_process 里的说明。
    # 沉默判定只在「引擎已经开始烤包之后」生效（启动+全局着色器编译阶段
    # 本来就安静几十秒，不能误杀）。这个值只约束"烤包过程中"的静默，
    # 烤包阶段静默超过它才判卡死。设大一点更稳妥（默认 120 秒）。
    "precise_silence_timeout": "120",
    # ★ 总时长上限（秒）。默认 0 = 不限总时长。
    #   为什么默认不限：UE5 的 -CookDir 对本工程是"加法"——即使只选一个目录，
    #   引擎也会烤整个工程闭包（本工程约 6700 个包），加上首次/缓存失效时
    #   全局着色器要重编十几分钟，烤完经常超过 10 分钟。给个 600 的小上限会把
    #   这种"正常但慢"的烘焙当成卡死杀掉。真正卡死由下面两道看门狗兜底：
    #     1) 引擎启动后完全没输出超过 STARTUP_SILENCE_TIMEOUT(600s) → 启动失败；
    #     2) 还没开始烤包却长时间无输出 → 启动/准备阶段卡死；
    #     3) 已开始烤包却连续 silence_timeout(120s) 无输出 → 烤包阶段卡死。
    #   想要总时长上限的用户可在此手动填秒数（如 3600）。
    "precise_max_timeout": "0",
    # ★ precise_map_mode 默认关闭，这是 2026-10-17 真机实测的结论：
    #   只给 -map= 不给 -CookDir 时，引擎不会"只烤这一个资产"，而是退回默认
    #   seed 把整个工程烤一遍（实测 6481 个包）。所以默认走
    #   "烤资产所在目录"这条稳妥路径；想继续试 -map= 就把它改成 1。
    "precise_map_mode": "0",
    # 全量烘焙兜底（数 "Cooking /Game/xxx" 去重个数超了就中止）。
    # ★ 默认关闭（"0"）：本工程 -CookDir 闭包本身就是整个工程（约 6700 包），
    #   按"源文件数×8+300"估算会把这种【正确行为】误杀。该工程的"局部烘焙"
    #   其实是"项目级增量 cook"，范围收敛靠 -iterate 的增量判定而非包数上限。
    #   如果你换了小工程、确实想防"退化为全量"，可把这里改回 "1" 并在
    #   cook_scope_limit 里填一个合理的上限。
    "cook_scope_guard": "0",
    "cook_scope_limit": "",      # 留空 = 按源目录里的资产数自动估算（仅 cook_scope_guard=1 时生效）
}

# 主配置段
SECTION = "PakTool2"
# 文案覆盖段
TEXT_SECTION = "Texts"

# ini 顶部的说明文字
_HEADER = (
    "; PakTool2 设置\n"
    ";\n"
    "; 这个文件是在你改动过设置后自动生成的，可以直接改，也可以删掉恢复默认。\n"
    "; 它包含个人路径信息，已加入 .gitignore，不会被上传到 GitHub。\n"
    ";\n"
    "; [PakTool2] 段：路径与参数\n"
    ";   engine_root       UE 引擎根目录（局部烘焙要用它里面的 UnrealEditor-Cmd.exe）\n"
    ";   scan_path         UE 工程路径（列出 MOD 名单 + 作为烘焙源）\n"
    ";   install_path      游戏 MOD 安装目录（一键安装的目标）\n"
    ";   game_launch_cmd   游戏启动命令行（整行，如 steam://rungameid/2642680 -fileopenlog）\n"
    ";                     「启动」按钮和「打包安装测试」最后一步都执行它；留空=不启动\n"
    ";   game_exe_path     兼容旧版 exe 框；game_launch_cmd 为空时自动接过来\n"
    ";   game_launch_args  兼容旧版参数框；同上\n"
    ";   cooked_mods_root  已烘焙(Cooked)的 Mods 目录，即真正的打包源\n"
    ";                     留空则自动从 scan_path 推导 Saved\\Cooked\\...\n"
    ";   unreal_pak_path   UnrealPak.exe 路径，留空则自动探测\n"
    ";                     ★ 必须是 UE4 版（约 6MB）！引擎自带的 UE5 版\n"
    ";                       ㅤ打出的是 version 11，游戏加载不了。\n"
    ";   pak_exe_mode      UnrealPak 选择：auto=自动回退（默认）/ ue4=只用 UE4 版\n"
    ";                     / engine=只用引擎自带（v11，需知情使用）/ custom=只用 unreal_pak_path\n"
    ";   project_name      目标游戏工程名，决定 pak 内顶层目录名\n"
    ";   last_merged_name  合并包文件名（对应普通模式界面「合并包名」输入框，改后自动保留）\n"
    ";\n"
    ";   profile_dir       高级模式「打包配置」的存放目录\n"
    ";                     留空则用程序根目录下的 config\\profiles\\\n"
    ";   precise_silence_timeout  烘焙时的沉默上限（秒）\n"
    ";                     连续这么久一个字都没输出就判定卡死并中止。\n"
    ";                     ★ 不用固定总时长：引擎加载本身就要几十秒，会误判。\n"
    ";   precise_max_timeout      烘焙的总时长上限（秒），兜底\n"
    ";   precise_map_mode  是否用 -map= 精确烤单个资产（默认 0 = 关）\n"
    ";                     ★ 实测：只给 -map= 不给 -CookDir 时引擎会把\n"
    ";                       ㅤ整个工程烤一遍（6481 个包），比烤目录慢得多。\n"
    ";                       ㅤ改成 1 才会启用 -map= 精确模式（实验性）。\n"
    ";   cook_scope_guard  全量烘焙兜底检测（默认 1 = 开）\n"
    ";                     引擎烤的包数超过阈值就中止，防止偷偷全量烤。\n"
    ";   cook_scope_limit  上面那个阈值，留空按源目录资产数自动估算\n"
    ";\n"
    "; [Texts] 段：界面文案覆盖（可选，不写就用内置默认）\n"
    ";   写法：key = 你的说法，例如  btn.pack = 开始打包\n"
    ";\n"
    "; 编码：UTF-8\n"
)


class Settings:
    """设置读写"""

    def __init__(self, ini_path: str):
        self.ini_path = ini_path
        self.values = dict(DEFAULTS)
        # 多行列表项：key -> list[str]
        self.lists = {k: [] for k in LIST_KEYS}
        self.text_values = {}
        self._dirty = False      # 是否有改动需要落盘
        self._loaded = False     # 是否从文件读到过内容
        self.last_error = ""     # 最近一次读/写失败原因（R18：有异常立即提示）
        self.load()

    # ---------------- 读写 ----------------

    def load(self):
        """读取设置。文件不存在则静默跳过，不创建。"""
        if not os.path.isfile(self.ini_path):
            return
        try:
            cp = configparser.ConfigParser()
            # 关键：显式 utf-8，否则中文路径在 Windows 上会按 gbk 解析
            with open(self.ini_path, "r", encoding="utf-8") as f:
                cp.read_file(f)

            # 路径与参数（主段）
            if cp.has_section(SECTION):
                for key in DEFAULTS:
                    if cp.has_option(SECTION, key):
                        self.values[key] = cp.get(SECTION, key).strip()
                self._loaded = True

            # 归到别的段的单行项（如 Detect 段里的正则）
            for key, sec in SECTION_OVERRIDES.items():
                if cp.has_section(sec) and cp.has_option(sec, key):
                    self.values[key] = cp.get(sec, key).strip()

            # 多行列表项
            for key, sec in LIST_KEYS.items():
                if not cp.has_section(sec) or not cp.has_option(sec, key):
                    continue
                raw = cp.get(sec, key)
                self.lists[key] = [
                    line.strip()
                    for line in raw.replace("\r", "\n").split("\n")
                    if line.strip()
                ]

            # 文案覆盖
            if cp.has_section(TEXT_SECTION):
                self.text_values = {k: v for k, v in cp.items(TEXT_SECTION)}
                # configparser 默认把 key 转小写，这里做一次规范化，
                # 只保留我们认识的 key，避免污染
                known = set(texts.keys())
                self.text_values = {
                    k: v for k, v in self.text_values.items() if k in known
                }
                if self.text_values:
                    # 先清掉上一个项目的 [Texts] 覆盖，再应用本项目自己的
                    texts.reset()
                    texts.override(self.text_values)
        except Exception as e:
            # 配置文件坏了也不该让程序起不来，但要把异常记下来交给界面提示。
            self.last_error = f"读取配置失败：{e}"

    def save_if_dirty(self) -> bool:
        """
        落盘。没有改动就不写文件（惰性创建的核心）。

        返回：是否真的写了文件
        """
        if not self._dirty:
            return False
        try:
            import boundary
            boundary.safe_makedirs(os.path.dirname(self.ini_path) or ".",
                                   purpose="配置目录")
            cp = configparser.ConfigParser()
            cp.add_section(SECTION)
            for key in DEFAULTS:
                cp.set(SECTION, key, self.values.get(key, DEFAULTS[key]))

            # 归到别的段的项
            for key, sec in SECTION_OVERRIDES.items():
                if not cp.has_section(sec):
                    cp.add_section(sec)
                cp.set(sec, key, self.values.get(key, DEFAULTS.get(key, "")))

            # 多行列表项（续行要缩进）
            for key, sec in LIST_KEYS.items():
                if not cp.has_section(sec):
                    cp.add_section(sec)
                items = self.lists.get(key) or []
                if items:
                    joined = "\n" + "\n".join("    " + it for it in items)
                    cp.set(sec, key, joined)
                else:
                    cp.set(sec, key, "")

            if self.text_values:
                cp.add_section(TEXT_SECTION)
                for k in sorted(self.text_values):
                    cp.set(TEXT_SECTION, k, self.text_values[k])
            # 写前留一份旧文件备份：写坏了还能手工找回（R18）
            if os.path.isfile(self.ini_path):
                try:
                    boundary.safe_copy2(self.ini_path, self.ini_path + ".bak",
                                        purpose="配置写前备份")
                except Exception:
                    pass
            with boundary.safe_open(self.ini_path, "w", encoding="utf-8") as f:
                f.write(_HEADER)
                cp.write(f)
            self._dirty = False
            self.last_error = ""
            return True
        except Exception as e:
            self.last_error = f"保存配置失败：{e}"
            return False

    # ---------------- 取值 / 改值 ----------------

    def get(self, key: str, default: str = "") -> str:
        """
        取值。值为空时回落到 FALLBACKS（如果有），再没有才用 default。
        """
        v = self.values.get(key, "")
        if not v:
            v = FALLBACKS.get(key, default)
        return v

    def set(self, key: str, value: str):
        """设置。只有值真的变了才标记需要落盘。"""
        if key not in DEFAULTS:
            return
        value = (value or "").strip()
        old = self.values.get(key, "")
        if value == old:
            return
        self.values[key] = value
        self._dirty = True

    # ---------------- 列表项 ----------------

    def get_list(self, key: str) -> list:
        """取多行列表项（如安装目录候选）"""
        return list(self.lists.get(key) or [])

    def set_list(self, key: str, items):
        """写多行列表项。内容没变就不标记落盘。"""
        if key not in LIST_KEYS:
            return
        items = [str(i).strip() for i in (items or []) if str(i).strip()]
        if items == self.lists.get(key):
            return
        self.lists[key] = items
        self._dirty = True

    def set_text(self, key: str, value: str):
        """记录一条文案覆盖（会写进 [Texts] 段）"""
        if not key or not value:
            return
        self.text_values[key] = value
        texts.override({key: value})
        self._dirty = True

    def reload(self, ini_path: str):
        """
        切换到另一个项目的配置文件：保留同一个对象身份（所有
        `from settings import settings` 的引用不受影响），只把内部状态
        重置成新文件的内容。
        """
        self.ini_path = ini_path
        self.values = dict(DEFAULTS)
        self.lists = {k: [] for k in LIST_KEYS}
        self.text_values = {}
        self._dirty = False
        self._loaded = False
        self.last_error = ""
        # ★ 切项目时先清掉上一个项目的 [Texts] 覆盖，避免文案残留（R18）。
        texts.reset()
        self.load()

    # ---------------- 文案 ----------------

    @staticmethod
    def text(key: str, **kwargs) -> str:
        """取文案，支持占位符填充"""
        return texts.get(key, **kwargs)

    @property
    def dirty(self) -> bool:
        return self._dirty


# ===========================================================================
# 全局单例
#
# 所有模块都从这里取配置，保证"读到的永远是同一份"。
# ini 不存在时也只是拿到一堆空字符串，不会崩 —— 由 UI 提示用户去填。
# ===========================================================================

def default_ini_path() -> str:
    """
    settings.ini 的路径：<程序根>\\config\\settings.ini

    ★ 这里不自己拼目录，一律问 paths —— 布局只有一份定义。
      第一次运行会把旧版根目录里的 settings.ini 迁进来（见 paths.migrate_legacy），
      所以老用户升级后配置不会丢。
    """
    return paths.ini_path()


# 目录建好 + 旧配置迁进来（幂等，代价只有几次 os.path.exists）
try:
    paths.ensure_layout()
    paths.migrate_legacy()
except Exception:
    pass

settings = Settings(default_ini_path())

# 多项目：保证至少有一个项目，并把全局单例指向当前激活项目的 ini。
# 首跑会把旧版单项目 settings.ini 当作第一个项目导入，老配置不丢。
try:
    import projects
    projects.init_active_project(settings)
except Exception:
    pass
