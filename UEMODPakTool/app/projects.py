# -*- coding: utf-8 -*-
r"""
多项目管理 —— 让打包器兼容多个 MOD 项目。

============================================================================
设计：每个项目完全独立
============================================================================

    config/projects/<name>/
        settings.ini    该项目的配置（路径 / 参数 / 文案覆盖）
        profiles/       该项目的打包配置预设
    output/<name>/      该项目的打包产物

    config/projects_registry.json  注册表：项目清单 + 当前激活项

★ 为什么是「每项目一套」而不是「共享预设 + 各自 settings」：
    不同游戏（Half Sword / Boundary / …）的引擎路径、MOD 目录、工程名、
    烘焙源、打包预设全都不一样，混在一起反而容易配错。彻底隔离最干净。

★ 项目名即目录名：自动做非法字符清洗（\\/:*?"<>| 换成下划线，空格换下划线，
    去首尾点/空格），保证能当文件夹名用。

★ 删除项目：默认只删配置与预设，是否连产物（output/<name>）一起删，
    由调用方在 UI 上询问用户后决定（见 Main.del_project_ui）。
"""

import os
import json
import shutil

import paths


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------

PROJECTS_DIR = os.path.join(paths.CONFIG_DIR, "projects")
REGISTRY_PATH = os.path.join(paths.CONFIG_DIR, "projects_registry.json")

# 文件名 / 目录名不能用的字符
_ILLEGAL = set('\\/:*?"<>|')


def projects_dir() -> str:
    return PROJECTS_DIR


def registry_path() -> str:
    return REGISTRY_PATH


def _safe_name(name: str) -> str:
    """把任意名字清洗成合法目录名（纯 ASCII，跨语言系统均可访问）。

    ★ 非 ASCII 字符（中文/日文等）一律替换为 '_'：注册表里仍保留用户原始名
    （显示用），只有落盘的 config/projects/<name> 与 output/<name> 目录名被
    清洗。这样外国人（非 UTF-8 locale / 不支持中文路径的工具）也能正常打开。
    """
    name = (name or "").strip()
    if not name:
        return ""
    cleaned = "".join(
        c if (c not in _ILLEGAL and ord(c) < 128) else "_"
        for c in name
    )
    cleaned = cleaned.strip(". ").replace(" ", "_")
    return cleaned


# ---------------------------------------------------------------------------
# 注册表读写
# ---------------------------------------------------------------------------

def _load_registry() -> dict:
    if os.path.isfile(REGISTRY_PATH):
        try:
            with open(REGISTRY_PATH, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("projects", [])
                data.setdefault("active", "")
                return data
        except Exception:
            pass
    return {"projects": [], "active": ""}


def _save_registry(data: dict) -> None:
    import boundary
    boundary.safe_makedirs(paths.CONFIG_DIR, purpose="项目注册表目录")
    tmp = REGISTRY_PATH + ".tmp"
    with boundary.safe_open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, REGISTRY_PATH)


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------

def list_projects() -> list:
    """返回所有项目名（按注册顺序）"""
    return [p["name"] for p in _load_registry()["projects"]]


def get_active() -> str:
    """当前激活项目名；没有激活项但有项目时回退到第一个"""
    reg = _load_registry()
    active = reg.get("active", "")
    if active and any(p["name"] == active for p in reg["projects"]):
        return active
    if reg["projects"]:
        return reg["projects"][0]["name"]
    return ""


def set_active(name: str) -> bool:
    """切换激活项目。成功返回 True"""
    reg = _load_registry()
    if not any(p["name"] == name for p in reg["projects"]):
        return False
    reg["active"] = name
    _save_registry(reg)
    return True


# ---------------------------------------------------------------------------
# 每项目目录
# ---------------------------------------------------------------------------

def project_config_dir(name: str) -> str:
    return os.path.join(PROJECTS_DIR, _safe_name(name))


def project_ini_path(name: str) -> str:
    return os.path.join(project_config_dir(name), "settings.ini")


def project_profiles_dir(name: str) -> str:
    return os.path.join(project_config_dir(name), "profiles")


def project_output_dir(name: str) -> str:
    return os.path.join(paths.OUTPUT_DIR, _safe_name(name))


def active_project_output_dir() -> str:
    a = get_active()
    return project_output_dir(a) if a else paths.OUTPUT_DIR


def active_project_profiles_dir() -> str:
    a = get_active()
    return project_profiles_dir(a) if a else paths.profiles_dir()


def ensure_project_dirs(name: str) -> None:
    import boundary
    for d in (project_config_dir(name),
              project_profiles_dir(name),
              project_output_dir(name)):
        try:
            boundary.safe_makedirs(d, purpose="创建项目目录")
        except OSError:
            pass


# ---------------------------------------------------------------------------
# 增 / 删
# ---------------------------------------------------------------------------

def add_project(name: str) -> str:
    """
    新增项目。返回清洗后的名字。

    已存在同名项目抛 ValueError；空名抛 ValueError。
    """
    clean = _safe_name(name)
    if not clean:
        raise ValueError("项目名称不能为空")
    if clean in list_projects():
        raise ValueError(f"项目「{clean}」已存在")
    ensure_project_dirs(clean)
    reg = _load_registry()
    reg["projects"].append({"name": clean})
    if not reg.get("active"):
        reg["active"] = clean
    _save_registry(reg)
    return clean


def delete_project(name: str, delete_output: bool) -> bool:
    """
    删除项目（其配置目录 + 打包预设）。

    delete_output=True 时连 output/<name> 一起删。
    至少保留一个项目，否则抛 ValueError。
    返回 True 表示删除成功。
    """
    reg = _load_registry()
    if len(reg["projects"]) <= 1:
        raise ValueError("至少保留一个项目，不能全部删除")
    if name not in list_projects():
        return False

    # 配置 + 预设
    import boundary
    cfg = project_config_dir(name)
    if os.path.isdir(cfg):
        try:
            boundary.safe_rmtree(cfg, purpose="删除项目配置")
        except Exception:
            pass

    # 产物（可选）
    if delete_output:
        out = project_output_dir(name)
        if os.path.isdir(out):
            try:
                boundary.safe_rmtree(out, purpose="删除项目产物")
            except Exception:
                pass

    reg["projects"] = [p for p in reg["projects"] if p["name"] != name]
    if reg.get("active") == name:
        reg["active"] = reg["projects"][0]["name"] if reg["projects"] else ""
    _save_registry(reg)
    return True


# ---------------------------------------------------------------------------
# 启动初始化
# ---------------------------------------------------------------------------

def init_active_project(settings_singleton) -> str:
    """
    启动时调用：保证至少有一个项目，并把 settings 单例指向激活项目的 ini。

    首次运行（没有注册表）时：
      · 若已存在全局 config/settings.ini（旧版单项目配置），把它作为
        第一个项目的内容导入（项目名取自其中的 project_name，否则 "Default"），
        这样老用户升级后配置不丢；
      · 否则直接建一个 "Default" 项目（纯 ASCII 名，落盘目录跨语言可访问）。
    返回激活项目名。
    """
    reg = _load_registry()

    if not reg["projects"]:
        # 从旧版全局 settings.ini 推断第一个项目名
        first = "Default"
        legacy_ini = paths.ini_path()   # config/settings.ini
        if os.path.isfile(legacy_ini):
            try:
                import configparser
                cp = configparser.ConfigParser()
                with open(legacy_ini, "r", encoding="utf-8") as f:
                    cp.read_file(f)
                if cp.has_option("PakTool2", "project_name"):
                    pn = cp.get("PakTool2", "project_name").strip()
                    if pn and pn != "HalfSwordUE5":
                        first = pn
            except Exception:
                pass
        add_project(first)
        first_safe = _safe_name(first)

        # 把旧配置复制进新项目（原文件保留作备份，不删）
        target_ini = project_ini_path(first)
        if os.path.isfile(legacy_ini) and not os.path.isfile(target_ini):
            try:
                import boundary
                boundary.safe_copy2(legacy_ini, target_ini, purpose="迁移旧配置")
            except Exception:
                pass

        # 迁移旧版全局打包预设（config/profiles/*）到新项目的 profiles
        legacy_profiles = paths.profiles_dir()
        first_prof = project_profiles_dir(first)
        if os.path.isdir(legacy_profiles):
            for entry in sorted(os.listdir(legacy_profiles)):
                src = os.path.join(legacy_profiles, entry)
                if os.path.isfile(src):
                    try:
                        import boundary
                        boundary.safe_move(src, os.path.join(first_prof, entry),
                                           purpose="迁移旧版打包预设")
                    except Exception:
                        pass

        # 迁移旧版全局产物（output/*，排除新项目自己的子目录）到 output/<first>/
        first_out = project_output_dir(first)
        if os.path.isdir(paths.OUTPUT_DIR):
            for entry in sorted(os.listdir(paths.OUTPUT_DIR)):
                if entry == first_safe:
                    continue
                src = os.path.join(paths.OUTPUT_DIR, entry)
                dst = os.path.join(first_out, entry)
                if os.path.exists(dst):
                    continue
                try:
                    import boundary
                    boundary.safe_move(src, dst, purpose="迁移旧版产物")
                except Exception:
                    pass

    active = get_active()
    if active:
        settings_singleton.reload(project_ini_path(active))
    return active
