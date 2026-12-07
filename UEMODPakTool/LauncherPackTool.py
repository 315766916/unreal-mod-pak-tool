#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
PakTool 启动器 —— UEMODPakTool\ 目录下唯一的一个 .py。

它只干五件事，业务逻辑一行都不许写在这里：

    1. 选解释器：优先用 Engine\.venv\Scripts\python(w).exe，没有就用当前这个
    2. 把 app\ 塞进 sys.path（代码在子目录里，不加就 import 不到）
    3. 建目录 + 迁移旧版平铺布局的配置（幂等）
    4. 挂崩溃钩子，异常写进 runtime\logs\crash-*.log
    5. 拉起 app\Main.py 的 main()

用法：
    双击 启动.bat（无黑框）
    或命令行  python LauncherPackTool.py [--console]

环境变量：
    PAKTOOL_ROOT      覆盖工作根目录（测试用）
    PAKTOOL_NO_VENV   设为 1 时忽略 .venv，直接用当前解释器
"""

import os
import sys
import subprocess

# 本启动器位于 <工程>/UEMODPakTool/LauncherPackTool.py
#   ROOT         = UEMODPakTool/           （程序根；paths.py 也会推导到这里）
#   PROJECT_ROOT = 上一层（PakTool2/）       （放 Engine/ 运行环境 + 根 run.bat）
ROOT = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(ROOT)
APP_DIR = os.path.join(ROOT, "app")

# 运行环境（Python 解释器 + PyQt6 等第三方库）统一放在 Engine/.venv
ENGINE_DIR = os.path.join(PROJECT_ROOT, "Engine")
VENV_DIR = os.path.join(ENGINE_DIR, ".venv")


# ---------------------------------------------------------------------------
# 1. 解释器选择
# ---------------------------------------------------------------------------

def _venv_python(want_gui: bool) -> str:
    """
    返回 .venv 里该用的解释器；没有 venv 就返回空串。

    want_gui=True 优先 pythonw.exe（不弹控制台），找不到再退 python.exe。
    """
    scripts = os.path.join(VENV_DIR, "Scripts")
    names = ("pythonw.exe", "python.exe") if want_gui else ("python.exe",)
    for name in names:
        p = os.path.join(scripts, name)
        if os.path.isfile(p):
            return p
    return ""


def _in_venv(exe: str) -> bool:
    try:
        venv = os.path.normcase(os.path.abspath(VENV_DIR)) + os.sep
        return os.path.normcase(os.path.abspath(exe)).startswith(venv)
    except Exception:
        return False


def ensure_interpreter() -> None:
    """
    如果存在 .venv 而当前不是它，就用 venv 里的解释器重启自己。

    ★ 为什么要重启而不是直接改 sys.path：
      PyQt6 带一堆原生 DLL 和 plugins\\platforms\\*.dll，靠改 path 硬塞
      很容易出现"import 成功但窗口起不来"。进程重启最干净。
    """
    if os.environ.get("PAKTOOL_NO_VENV", "").strip() in ("1", "true", "yes"):
        return
    if not os.path.isdir(VENV_DIR):
        return
    if _in_venv(sys.executable):
        return

    exe = _venv_python(want_gui=True)
    if not exe:
        return

    # 用 pythonw 重启后就没有控制台了，日志全靠 GUI 和 runtime\logs
    script = os.path.abspath(__file__)
    try:
        subprocess.Popen([exe, script, "--from-venv"] + sys.argv[1:],
                         cwd=ROOT, close_fds=True)
        sys.exit(0)
    except Exception:
        # 重启失败就老老实实用当前解释器，别把程序搞死
        pass


# ---------------------------------------------------------------------------
# 2~5. 准备环境并启动
# ---------------------------------------------------------------------------

def bootstrap() -> dict:
    """准备 sys.path / 目录 / 迁移，返回布局摘要"""
    if APP_DIR not in sys.path:
        sys.path.insert(0, APP_DIR)

    import paths  # noqa: E402  （必须在 sys.path 注入之后）

    info = paths.ensure_layout()
    moved = paths.migrate_legacy(log=lambda s: print(s, flush=True))
    info["migrated"] = moved
    return info


def install_crash_hook(log_dir: str) -> None:
    """GUI 里抛异常不会有人看见 —— 落一份到 runtime\\logs，方便事后翻"""
    import datetime
    import traceback

    def _hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            os.makedirs(log_dir, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            path = os.path.join(log_dir, f"crash-{stamp}.log")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            print(f"\n[崩溃] 详情已写入 {path}\n{text}", file=sys.stderr)
        except Exception:
            print(text, file=sys.stderr)

    sys.excepthook = _hook


def main() -> None:
    if "--from-venv" not in sys.argv:
        ensure_interpreter()

    info = bootstrap()
    install_crash_hook(info["runtime"] and os.path.join(info["runtime"], "logs"))

    print("=" * 56)
    print(f"PakTool 启动")
    print(f"  根目录 : {info['root']}")
    print(f"  代码   : {info['app']}")
    print(f"  配置   : {info['config']}")
    print(f"  产物   : {info['output']}")
    print(f"  解释器 : {sys.executable}")
    if info["migrated"]:
        print(f"  已迁移 : {', '.join(info['migrated'])}")
    print("=" * 56)

    from Main import main as app_main  # noqa: E402
    app_main()


if __name__ == "__main__":
    main()
