# -*- coding: utf-8 -*-
"""
目录布局 —— 全程序唯一"文件在哪"的来源。

PakTool2 两层结构（运行环境与程序本体分离）：:

    PakTool2/                  工程总目录（启动器在此）
      run.bat                  启动器（无黑框，双击）
      Engine/                  运行环境（Python venv）
        .venv/                 python + PyQt6（不上传，按需自建）
      output/                  打出来的 pak（项目级，放在程序本体之外）
      UEMODPakTool/            ★ 程序本体（ROOT 推导到这里）
        LauncherPackTool.py    启动器 .py
        README.md / 交接文档
        app/                   全部代码 + bin/UnrealPak.exe
        config/                settings.ini / settings.example.ini / profiles/
        runtime/               temp/（原 _TempWorking）、logs/
        dev/                   冒烟测试等开发脚本
        docs/                  预览图等文档素材

★ output/ 刻意放在 UEMODPakTool 之外（项目根 PakTool2/output），不随程序
  本体搬动；代码里只通过 OUTPUT_DIR 引用，改位置只需动 paths.py。

★ 兼容两种形态，避免"搬目录搬到一半就跑不起来"：
    1. 代码在 app\\（正式，即 UEMODPakTool\\app\\）
    2. 代码平铺在 ROOT 下（开发期 / 迁移前）
  判定只看 paths.py 自己所在目录是不是叫 app / src，因此无论代码在
  UEMODPakTool\\app\\ 还是平铺在别处，路径都能自动跟过来。

★ 想临时换个工作根目录（比如测试用），设环境变量 PAKTOOL_ROOT 即可。

约定：本模块**不 import 项目内任何模块**，谁都可以安全地 import 它。
"""

import os
import shutil

# ---------------------------------------------------------------------------
# 基础定位
# ---------------------------------------------------------------------------

APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _is_code_subdir(path: str) -> bool:
    """本文件是不是躺在 app\\ / src\\ 这类"代码子目录"里"""
    return os.path.basename(path).lower() in ("app", "src")


_env_root = os.environ.get("PAKTOOL_ROOT", "").strip()

if _env_root:
    ROOT = os.path.abspath(_env_root)
elif _is_code_subdir(APP_DIR):
    ROOT = os.path.dirname(APP_DIR)
else:
    ROOT = APP_DIR

_PACKED = _is_code_subdir(APP_DIR)

# 项目根（PakTool2）：UEMODPakTool 的上一层。output/ 放在这里，不在程序本体内。
PROJECT_ROOT = os.path.dirname(ROOT)

CONFIG_DIR = os.path.join(ROOT, "config")
RUNTIME_DIR = os.path.join(ROOT, "runtime")
TEMP_DIR = os.path.join(RUNTIME_DIR, "temp")
LOG_DIR = os.path.join(RUNTIME_DIR, "logs")
# output 在项目根（PakTool2/output），刻意放在 UEMODPakTool 之外
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "output")

# 随程序走的二进制依赖（UnrealPak.exe 就在这里）
BIN_DIR = os.path.join(APP_DIR, "bin") if _PACKED else APP_DIR

# 需要自动创建的空目录
MANAGED_DIRS = (CONFIG_DIR, RUNTIME_DIR, TEMP_DIR, LOG_DIR, OUTPUT_DIR)


# ---------------------------------------------------------------------------
# 具体文件名
# ---------------------------------------------------------------------------

def ini_path() -> str:
    """用户设置：config\\settings.ini"""
    return os.path.join(CONFIG_DIR, "settings.ini")


def example_ini_path() -> str:
    """设置模板（可上传仓库）：config\\settings.example.ini"""
    return os.path.join(CONFIG_DIR, "settings.example.ini")


def profiles_dir() -> str:
    """打包配置：config\\profiles"""
    return os.path.join(CONFIG_DIR, "profiles")


def resolve_bundled(name: str) -> str:
    r"""
    找一个随程序发布的文件（如 UnrealPak.exe），返回**第一个存在的**路径；
    都不存在时返回最可能的位置（bin 下），交给调用方去报"文件不存在"。

    搜索顺序：app\bin\ → app\ → ROOT\ → ROOT 的上级
    （最后两个是为了兼容"依赖还散在根目录"的旧形态）
    """
    candidates = [
        os.path.join(BIN_DIR, name),
        os.path.join(APP_DIR, name),
        os.path.join(APP_DIR, "bin", name),
        os.path.join(ROOT, name),
        os.path.join(os.path.dirname(ROOT), name),
    ]
    seen = set()
    for p in candidates:
        key = os.path.normcase(p)
        if key in seen:
            continue
        seen.add(key)
        if os.path.exists(p):
            return p
    return candidates[0]


# ---------------------------------------------------------------------------
# 初始化 / 迁移
# ---------------------------------------------------------------------------

def ensure_layout() -> dict:
    """把该有的目录建起来，返回一份布局说明（供日志打印）"""
    import boundary  # 函数内导入：boundary 顶层要 import 本模块，避免循环
    for d in MANAGED_DIRS + (BIN_DIR, profiles_dir()):
        try:
            boundary.safe_makedirs(d, purpose="初始化工具目录布局")
        except OSError:
            pass
    return describe()


def _move(src: str, dst: str, log=None) -> bool:
    """移动单个文件/目录；目标已存在就不动（绝不覆盖用户数据）"""
    try:
        if not os.path.exists(src) or os.path.exists(dst):
            return False
        import boundary
        boundary.safe_makedirs(os.path.dirname(dst), purpose="迁移目标目录")
        boundary.safe_move(src, dst, purpose="配置迁移")
        if log:
            log(f"  已迁移 {os.path.basename(src)} -> {dst}")
        return True
    except Exception as e:
        if log:
            log(f"  ⚠ 迁移失败（跳过）：{src}  ({e})")
        return False


def migrate_legacy(log=None) -> list:
    r"""
    把旧版平铺布局里的东西搬进新目录。幂等，可反复调用。

    搬的东西（都只在新位置**还不存在**时才动）：
        settings.ini            -> config\settings.ini
        settings.example.ini    -> config\settings.example.ini
        packprofiles\*.json     -> config\profiles\*.json
        UnrealPak.exe           -> app\bin\UnrealPak.exe（仅代码已进 app 时）

    不搬 _TempWorking：它是临时垃圾，位置变了直接重建就行，
    旧目录留着不影响运行，用户想删随时可以删。
    """
    moved = []
    if os.path.normcase(CONFIG_DIR) == os.path.normcase(ROOT):
        return moved  # 根目录本身就是配置目录，没什么可搬的

    # 1) settings.ini —— 绝不把用户配置搞丢，这是唯一有"记忆"的文件
    if _move(os.path.join(ROOT, "settings.ini"), ini_path(), log):
        moved.append("settings.ini")

    # 2) 设置模板
    if _move(os.path.join(ROOT, "settings.example.ini"), example_ini_path(), log):
        moved.append("settings.example.ini")

    # 3) 打包配置（逐个文件搬，目标是已存在的同名文件一律不覆盖）
    old_profiles = os.path.join(ROOT, "packprofiles")
    if os.path.isdir(old_profiles):
        for entry in sorted(os.listdir(old_profiles)):
            src = os.path.join(old_profiles, entry)
            if not os.path.isfile(src):
                continue
            if _move(src, os.path.join(profiles_dir(), entry), log):
                moved.append(entry)
        try:
            if not os.listdir(old_profiles):
                os.rmdir(old_profiles)          # 空了就顺手收掉
        except OSError:
            pass

    # 4) 依赖：代码已进 app\ 时，把根目录那份 UnrealPak.exe 收进 app\bin\
    if _PACKED:
        target = os.path.join(BIN_DIR, "UnrealPak.exe")
        for legacy in (os.path.join(ROOT, "UnrealPak.exe"),):
            if _move(legacy, target, log):
                moved.append("UnrealPak.exe")
                break

    return moved


def describe() -> dict:
    """布局摘要（日志里打一份，出问题时一眼看出程序认为自己在哪）"""
    return {
        "root": ROOT,
        "app": APP_DIR,
        "config": CONFIG_DIR,
        "runtime": RUNTIME_DIR,
        "output": OUTPUT_DIR,
        "bin": BIN_DIR,
        "packed": _PACKED,
    }
