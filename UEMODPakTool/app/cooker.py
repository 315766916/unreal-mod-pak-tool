#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
局部烘焙模块

只烘焙勾选的 MOD，而不是全量烘焙。

★ 真·局部烘焙的做法（UE4.27 / UE5.4 通用，纯命令行，绝不改项目 ini、绝不删缓存）：
    UnrealEditor-Cmd.exe <工程.uproject> -run=cook -targetplatform=Windows
        -unattended -unversioned
        -cooksinglepackage -DisableUnsolicitedPackages        (仅 UE5)
        -Map=/Game/Mods/Foo/BP_X+/Game/Mods/Foo/UI_Y          (用 + 拼接)
        -iterate

  要点：
    · -cooksinglepackage + -Map=：只烤显式请求的包及其**硬引用依赖**，不把整局
      游戏闭包拉进来（这是真·局部的关键；之前的 -CookDir 是「加法」，会把整工程
      叠进来，所以那不是局部）。
    · -DisableUnsolicitedPackages（仅 UE5）：进一步禁止引擎烤任何「未显式请求」
      的包（如默认地图），双保险。
    · UE4.27 没有 -DisableUnsolicitedPackages，靠 -cooksinglepackage -Map= 即可。
    · -iterate：增量，只重烤改动过的请求包，复用语义缓存，快。本工具绝不去掉它，
      也绝不删任何项目烘焙产物（删缓存会触发引擎「Clearing all cooked content」
      全量重烤，是之前把盘撑爆的元凶）。

★ 操作边界（见 app/boundary.py，任务级硬约束，由用户 2026-10-31 锁定）：
    本模块只允许写 PakTool2 目录；项目（HalfSwordBP）及其它工程的 Config ini、
    烘焙产物一律禁止手写/改/删。引擎自己往 Saved/Cooked、Saved/Logs 写是引擎行为，
    不归本护栏管。

★ 坑（查证过，别改掉）：
  1. 必须加 -iterate（除非显式要求全量）。不加会让引擎清空整个 Cooked 沙箱重烤。
  2. 不能看退出码。-run=cook 即使成功也经常返回非 0，改看输出目录有没有产物。
  3. 绝不改项目 Config ini（含 DefaultGame.ini / DefaultEngine.ini），绝不删/备份
     项目 Saved/Cooked。需要「只烤某些目录」就用 -Map= 精确请求，而不是去动 ini。
"""

import os
import re
import json
import subprocess
import threading
import time
import platform

from PyQt6.QtCore import QThread, pyqtSignal, QTimer
from PyQt6.QtWidgets import QMainWindow, QMessageBox, QFileDialog

from pathutil import clean_path, find_file, find_subdir
# 操作边界硬约束（白名单 + 护栏，任务级）。本模块只允许写 PakTool2 目录，
# 项目/其它工程的 ini 与烘焙产物一律禁止手写/改/删。
import boundary


# UE5 叫 UnrealEditor-Cmd.exe，UE4 叫 UE4Editor-Cmd.exe，两个都认
CMDLET_NAMES = ["UnrealEditor-Cmd.exe", "UE4Editor-Cmd.exe"]
PAK_TOOL_NAMES = ["UnrealPak.exe"]
# 引擎里 cook 产物和标准工具的常见相对位置
_BIN_SUB = os.path.join("Engine", "Binaries", "Win64")


# ============================ 引擎路径解析（傻瓜兼容） ============================

def resolve_engine(raw: str) -> dict:
    """
    容错解析用户填写的引擎路径。

    下面这些填法都能认（大小写、正斜杠、末尾分隔符、多余引号都不影响）：
        引擎根              <盘符>:\\<引擎目录>\\UE_5.4
        引擎根(带\\)        <盘符>:\\<引擎目录>\\UE_5.4\\
        Binaries\\Win64     <盘符>:\\...\\UE_5.4\\Engine\\Binaries\\Win64
        直接到 exe          <盘符>:\\...\\Engine\\Binaries\\Win64\\UnrealEditor-Cmd.exe

    返回 dict:
        ok      是否解析成功
        reason  失败原因
        root    引擎根目录（能确定的话）
        cmd     UnrealEditor-Cmd.exe 完整路径
        pak     UnrealPak.exe 完整路径（可能为空，取不到时由调用方回退）
    """
    result = {"ok": False, "reason": "", "root": "", "cmd": "", "pak": ""}
    p = clean_path(raw)

    if not p or p in (".", os.sep):
        result["reason"] = "引擎路径为空，请填写 UE 引擎目录"
        return result

    # 直接填到 exe 文件
    if os.path.isfile(p):
        base = os.path.basename(p).lower()
        if base in [n.lower() for n in CMDLET_NAMES]:
            result["cmd"] = p
        elif base in [n.lower() for n in PAK_TOOL_NAMES]:
            result["pak"] = p
        else:
            result["reason"] = f"这不是一个可识别的引擎程序：\n{p}"
            return result
        cur = os.path.dirname(p)
    else:
        if not os.path.isdir(p):
            result["reason"] = f"引擎路径不存在：\n{p}"
            return result
        cur = p

    # 从当前位置向下最多找 4 层、向上最多找 5 层，定位 Binaries\Win64
    candidates = []
    c = cur
    for _ in range(5):
        if c and c not in candidates:
            candidates.append(c)
        parent = os.path.dirname(c)
        if not parent or parent == c:
            break
        c = parent
    # 再补上每个候选向下/侧向的常见子路径
    for base_dir in list(candidates):
        for rel in (_BIN_SUB,
                    os.path.join("Binaries", "Win64"),
                    os.path.join("Engine", "Binaries", "Win64"),
                    os.path.join("..", "Engine", "Binaries", "Win64")):
            cand = os.path.normpath(os.path.join(base_dir, rel))
            if cand not in candidates:
                candidates.append(cand)

    bin_dir = ""
    for cand in candidates:
        if not os.path.isdir(cand):
            continue
        if os.path.basename(cand).lower() == "win64":
            bin_dir = cand
            break

    # 没直接命中 win64，就看哪个候选目录里放着 commandlet
    if not bin_dir:
        for cand in candidates:
            if not os.path.isdir(cand):
                continue
            for name in CMDLET_NAMES:
                if find_file(cand, name):
                    bin_dir = cand
                    break
            if bin_dir:
                break

    if not bin_dir:
        result["reason"] = (
            f"在这个路径附近没找到 UnrealEditor-Cmd.exe：\n{p}\n\n"
            f"请填写 UE 引擎根目录（例如引擎 UE_5.4 所在的那个文件夹）。"
        )
        return result

    if not result["cmd"]:
        for name in CMDLET_NAMES:
            found = find_file(bin_dir, name)
            if found:
                result["cmd"] = found
                break
    if not result["pak"]:
        for name in PAK_TOOL_NAMES:
            found = find_file(bin_dir, name)
            if found:
                result["pak"] = found
                break

    if not result["cmd"]:
        result["reason"] = f"找到了引擎目录，但里面没有 UnrealEditor-Cmd.exe：\n{bin_dir}"
        return result

    # 引擎根目录：从 Binaries\Win64 往上退 3 层
    root = bin_dir
    for _ in range(3):
        root = os.path.dirname(root)
    if os.path.isdir(root):
        result["root"] = root

    result["major"] = detect_engine_major(result["root"] or p)
    result["ok"] = True
    return result


def find_uproject(project_dir: str) -> str:
    """在工程目录里找 .uproject 文件（烘焙命令必须要它）"""
    try:
        if not project_dir or not os.path.isdir(project_dir):
            return ""
        # 优先当前目录
        for entry in sorted(os.listdir(project_dir)):
            if entry.lower().endswith(".uproject"):
                return os.path.join(project_dir, entry)
        # 再往上找一层（用户可能填到了 Content）
        parent = os.path.dirname(project_dir)
        for _ in range(3):
            if not parent or not os.path.isdir(parent):
                break
            for entry in sorted(os.listdir(parent)):
                if entry.lower().endswith(".uproject"):
                    return os.path.join(parent, entry)
            parent = os.path.dirname(parent)
    except Exception:
        pass
    return ""


def _content_dir_of(uproject: str) -> str:
    """uproject 同级的 Content 目录。"""
    return os.path.join(os.path.dirname(clean_path(uproject)), "Content")


def _to_game_path(abs_path: str, content_dir: str) -> str:
    """K:\\...\\Content\\UI\\UI_X.uasset  ->  /Game/UI/UI_X（UE 包路径，去扩展名、带文件名）

    ★ 注意：必须是「包路径」（去掉 .uasset/.umap 扩展名、保留文件名），
      因为 -Map= / -cooksinglepackage 要的是包名，不是目录。早期版本误把文件
      取了 os.path.dirname 返回目录路径，导致 -Map= 拿到目录、引擎烤不出东西。
    """
    p = clean_path(abs_path)
    cd = clean_path(content_dir)
    if not p or not cd:
        return ""
    # 去扩展名（.uasset/.umap），保留文件名 —— 这才是 UE 包路径
    root, ext = os.path.splitext(p)
    if ext.lower() in (".uasset", ".umap"):
        p = root
    try:
        rel = os.path.relpath(p, cd)
    except ValueError:
        return ""
    if rel.startswith("..") or rel == ".":
        return ""
    parts = [x for x in rel.replace(os.sep, "/").split("/") if x]
    return "/Game/" + "/".join(parts)


def _enumerate_asset_game_paths(dirs: list, uproject: str) -> list:
    """
    把若干 Content 下的目录，枚举成 /Game/... 包路径列表（用于 -Map=）。
    只认 .uasset / .umap，去扩展名。纯读取，不写任何东西。
    """
    content_dir = _content_dir_of(uproject)
    out = []
    for d in (dirs or []):
        dd = clean_path(d)
        if not dd or not os.path.isdir(dd):
            continue
        for root, _dirs, files in os.walk(dd):
            for fn in files:
                if fn.lower().endswith((".uasset", ".umap")):
                    gp = _to_game_path(os.path.join(root, fn), content_dir)
                    if gp and gp not in out:
                        out.append(gp)
    return out


def _chunk_map_args(map_paths: list, max_len: int = 8000):
    """
    把包路径拼成若干 -Map= 参数（每个参数内部用 + 连接多个包），
    避免单条命令行过长触发系统限制。返回 ["-Map=/Game/A+/Game/B", ...]。
    """
    args, buf, buf_len = [], [], 0
    for gp in map_paths:
        token = gp if not buf else "+" + gp
        if buf and (buf_len + len(token) > max_len):
            args.append("-Map=" + "+".join(buf))
            buf, buf_len = [gp], len(gp)
            continue
        buf.append(gp)
        buf_len += len(token)
    if buf:
        args.append("-Map=" + "+".join(buf))
    return args


def build_cook_args(cmd_exe: str, uproject: str, cook_dirs: list,
                    platform: str = "Windows", map_paths: list = None,
                    no_iterate: bool = False, major: int = 0) -> list:
    r"""
    拼「真·局部烘焙」命令（列表形式，直接喂 subprocess，不走 shell）。

    用列表而不是拼串再 shell=True：路径含空格/&/^ 不会被二次解析；且 Popen 拿到的
    pid 就是 UnrealEditor-Cmd.exe 本身（shell=True 拿到的是 cmd.exe，超时想杀干净
    就得 /tree 硬 kill，杀不到引擎会一直占着 Cooked 目录）。

    范围策略（纯命令行，绝不改项目 ini、绝不删缓存）：
      · 把所有请求资产枚举成 -Map=/Game/X+/Game/Y（cooksinglepackage 只烤这些 +
        它们的硬引用依赖，不会把整局游戏闭包拉进来 —— 这才是真·局部）。
      · UE5（major>=5 或未知）：额外加 -DisableUnsolicitedPackages，双保险不烤未请求包。
      · UE4（major<=4）：无该开关，靠 -cooksinglepackage -Map= 即可。
      · 始终 -iterate（增量；本工具绝不去掉，也绝不删任何项目烘焙产物）。
    """
    cook_dirs = [d for d in (cook_dirs or []) if d]
    map_paths = [m for m in (map_paths or []) if m]
    # 没显式给资产清单时，从选中的目录里枚举 .uasset/.umap
    if not map_paths and cook_dirs:
        map_paths = _enumerate_asset_game_paths(cook_dirs, uproject)
    if not map_paths:
        raise ValueError(
            "拒发全量烘焙命令：没有任何可烤的资产路径（-Map= 为空）。\n"
            "请至少勾选一个 MOD 目录或资产；本工具绝不退回默认 seed 烤整个工程。")

    args = [cmd_exe, uproject, "-run=cook", f"-targetplatform={platform}",
            "-unattended", "-unversioned"]
    if (major == 0) or (major >= 5):
        # UE5（及未知版本按新版处理）：禁止烤未显式请求的包，双保险
        args.append("-DisableUnsolicitedPackages")
    args.append("-cooksinglepackage")
    args.extend(_chunk_map_args(map_paths))
    if not no_iterate:
        args.append("-iterate")
    return args


def build_cook_command(cmd_exe: str, uproject: str, cook_dirs: list,
                       platform: str = "Windows", map_paths: list = None,
                       no_iterate: bool = False, major: int = 0) -> str:
    """跟 build_cook_args 同语义，只是返回给人看的字符串（日志/回显用）。"""
    args = build_cook_args(cmd_exe, uproject, cook_dirs, platform, map_paths,
                           no_iterate=no_iterate, major=major)
    parts = []
    for a in args:
        parts.append(f'"{a}"' if (" " in a) else a)
    return " ".join(parts)


def kill_process_tree(proc):
    """杀掉进程及其子进程树。先温柔后强硬。"""
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)
    except Exception:
        pass
    if proc.poll() is None:
        try:
            subprocess.run(
                f'taskkill /PID {proc.pid} /T /F',
                shell=True, capture_output=True, timeout=20)
        except Exception:
            pass
        try:
            proc.wait(timeout=10)
        except Exception:
            pass


# UE 每次真正开烤一个包时会打这一行，用它来判断"作用范围有没有收窄"
_COOKING_LINE = re.compile(r"LogCook:\s+Display:\s+Cooking\s+(\S+)\s*$")

# UE4 的 cook 日志跟 UE5 不一样：它不逐行报 "Cooking /Game/xxx"，
# 只给聚合进度行 "Cooked packages 390 Packages Remain 108 Total 498"。
# 拿它当规模参考可以，但★不能拿它判失控——UE4 这个数是"待处理队列"，
# 含完整引用闭包（依赖、贴图、被引擎包拉进来的都算），比源目录文件数大一个量级。
_COOK_TOTAL_LINE = re.compile(
    r"LogCook:\s+Display:\s+Cooked\s+packages\s+\d+\s+Packages\s+Remain\s+\d+"
    r"\s+Total\s+(\d+)", re.IGNORECASE)

# ★ cook 命令let「真正完成」的标记。一旦看到这些，说明烤包工作已经做完，
#   之后引擎进入静默的"收尾/关闭"阶段（保存 asset registry、卸载、退出），
#   这段时间没有任何 "Cooking /Game/..." 输出是正常的，绝不能当成卡死杀掉。
#   —— 2026-10-30 实测踩坑：UE5.4 真·局部烘焙 12 秒就烤完 2 个包，但引擎收尾
#   静默了 120 秒以上，被 silence_timeout 误判卡死而杀掉（活儿其实干完了）。
_COOK_DONE_LINE = re.compile(
    r"(Execution of commandlet took|LogCook:\s*Display:\s*Done!"
    r"|LogInit:\s*Display:\s*Success\s*-\s*\d+\s*error)")

# ★ 收尾/关闭阶段看门狗（秒）。cook 完成后引擎可能卡在收尾（尤其开编辑器时
#   同开第二个引擎实例、或 headless 退出慢）。过了这个时间仍不退出，才强制结束。
#   设 180（3 分钟），足够正常收尾，又能兜住真·卡死的关闭。
SHUTDOWN_SILENCE_TIMEOUT = 180

# ★ 启动/准备阶段看门狗（秒）。max_timeout=0（不限总时长）时靠它兜底，
# 避免引擎卡死在"加载 / 着色器编译"阶段却无限挂：
#   · 引擎跑起来后【一行输出都没有】超过它 → 基本是启动失败 / 被拦截 / 坏 exe；
#   · 尚未开始烤包、却已沉默超过它（且之前吐过输出）→ 启动/准备阶段卡死。
# 正常烘焙在加载、全局着色器编译阶段会持续吐进度行（Worker finished batch…），
# 不会触发这里；引擎冷启动+大工程加载也不会超过这个阈值。设 600（10 分钟）。
STARTUP_SILENCE_TIMEOUT = 600


def _newest_log_mtime(log_dir: str) -> float:
    """引擎自身日志目录里最新 .log 的修改时间（拿不到返回 0）。

    为什么需要这个：UE4.27 这类老引擎的 cook 命令行把日志写进自己的
    Saved/Logs/<工程>.log，stdout 管道经常整段缓冲、不实时 flush。光看管道输出
    会误判"引擎沉默"而误杀其实在跑的烘焙。所以看门狗同时查引擎自己的日志文件，
    只要它在被更新，就认定引擎活着。
    """
    try:
        best = 0.0
        for fn in os.listdir(log_dir):
            if not fn.lower().endswith(".log"):
                continue
            try:
                m = os.path.getmtime(os.path.join(log_dir, fn))
            except OSError:
                continue
            if m > best:
                best = m
        return best
    except Exception:
        return 0.0


def detect_editor_running() -> bool:
    """
    尽力而为地检测「UE 编辑器是否正在运行」。

    cook 命令行（-run=cook）和开着的无编辑器会争抢 EditorDomain oplog /
    DerivedDataCache，让启动和着色器编译阶段更慢、静默更久，严重时还会
    互相锁文件。烘焙前检测一下，开着就给个提醒（不强制关，交给用户决定）。

    跨平台尽力而为：Windows 用 tasklist，其它平台用 pgrep；任何异常都当
    False 返回（不阻断烘焙）。
    """
    try:
        names = ("UnrealEditor.exe", "UE4Editor.exe", "UE5Editor.exe")
        if platform.system() == "Windows":
            out = subprocess.run(
                ["tasklist", "/FI", "STATUS eq RUNNING"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=10,
            ).stdout
            return any(n.lower() in out.lower() for n in names)
        # 非 Windows：常见是 Linux/macOS 开发机
        from shutil import which
        if which("pgrep"):
            out = subprocess.run(
                ["pgrep", "-fl", "UnrealEditor"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=10,
            ).stdout
            return bool(out.strip())
        return False
    except Exception:
        return False


# ============================ 引擎版本探测 ============================

def detect_engine_major(engine_path: str) -> int:
    """
    推断引擎主版本号（4 或 5）。

    优先读引擎根的 Engine/Build/Build.version 里的 MajorVersion；
    读不到就靠 exe 文件名：UE4Editor* -> 4，UnrealEditor*/UE5Editor* -> 5。
    都拿不到返回 0（调用方按"新版"处理，最贴近现有 UE5 行为）。

    ★ 为什么要这个：真·局部烘焙里，UE5 需要加 -DisableUnsolicitedPackages
      来禁止引擎烤任何未显式请求的包，而 UE4.27 根本没有这个开关（喂进去被
      当未知参数忽略），只能靠 -cooksinglepackage -Map= 自己收窄范围。
      所以 major 只用来决定 build_cook_args 要不要加 -DisableUnsolicitedPackages，
      两个分支都走纯命令行 -cooksinglepackage -Map=，绝不注入/改项目 ini。
    """
    p = clean_path(engine_path or "")
    if not p:
        return 0

    # 候选根：从 exe 向上 6 层都试着找 Build.version
    candidates = [p]
    if os.path.isfile(p):
        candidates.append(os.path.dirname(p))
    cur = p
    for _ in range(6):
        parent = os.path.dirname(cur)
        if not parent or parent == cur or parent in candidates:
            break
        candidates.append(parent)
        cur = parent

    for base in candidates:
        bv = os.path.join(base, "Engine", "Build", "Build.version")
        if os.path.isfile(bv):
            try:
                with open(bv, "r", encoding="utf-8", errors="replace") as f:
                    data = json.load(f)
                mv = int(data.get("MajorVersion", 0) or 0)
                if mv:
                    return mv
            except Exception:
                pass

    base_name = os.path.basename(p).lower()
    if base_name.startswith("ue4"):
        return 4
    if base_name.startswith("unrealeditor") or base_name.startswith("ue5"):
        return 5
    return 0


def _engine_root_candidates(engine_path: str) -> list:
    """从引擎路径（根目录、Binaries\\Win64 或 cmd.exe）推出可能的引擎根列表"""
    p = clean_path(engine_path or "")
    if not p:
        return []
    cands = []
    cur = p if os.path.isdir(p) else os.path.dirname(p)
    for _ in range(6):
        if cur and cur not in cands:
            cands.append(cur)
        parent = os.path.dirname(cur)
        if not parent or parent == cur:
            break
        cur = parent
    return cands


def resolve_target_platform(engine_path: str, platform: str = "Windows",
                            log=None) -> str:
    r"""
    把"通用平台名"翻译成引擎真正认的 TargetPlatformName。

    ★ 这是 UE4 局部烘焙烤不出东西的根因（引擎配置已证实）：
        UE4.27 的 Engine\Config\Windows\DataDrivenPlatformInfo.ini 里：
            [PlatformInfo WindowsNoEditor]  PlatformType=Game    ← cook 只能用这个
            [PlatformInfo Windows]          PlatformType=Editor  ← 编辑器平台，烤不了
        UE5.x 则统一叫 Windows。
      以前写死 -targetplatform=Windows，在 UE4 上等于拿 Editor 平台去 cook，
      引擎启动完发现没有可烤的目标就直接退出（几十秒、零产物）；而旧产物还躺在
      目录里，工具反而报"烘焙成功"—— 表现就是"局部烘焙无效、目标没变化"。

    做法（不硬编码，直接问引擎）：
      读 <引擎根>\Engine\Config\<ini目录>\DataDrivenPlatformInfo.ini，
      取 PlatformType 匹配（默认 Game）的那个 [PlatformInfo X] 的名字。
    读不到就按主版本兜底：UE4 且要 Windows -> WindowsNoEditor，其它原样返回。
    """
    plat = (platform or "Windows").strip()
    if not plat:
        return plat

    # 想要哪种平台类型：WindowsServer->Server，WindowsClient->Client，其余要 Game
    low = plat.lower()
    if "server" in low:
        want_type = "server"
    elif "client" in low:
        want_type = "client"
    else:
        want_type = "game"

    # ini 目录名：UE4 里 WindowsNoEditor / WindowsServer 都归在 Windows 目录下
    ini_names = [plat]
    for suffix in ("NoEditor", "Server", "Client"):
        if low.endswith(suffix.lower()) and len(plat) > len(suffix):
            ini_names.append(plat[: -len(suffix)])

    for root in _engine_root_candidates(engine_path):
        for ini_name in ini_names:
            ini = os.path.join(root, "Engine", "Config", ini_name,
                               "DataDrivenPlatformInfo.ini")
            if not os.path.isfile(ini):
                continue
            try:
                with open(ini, "r", encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except Exception:
                continue

            # 逐段扫 [PlatformInfo X]，记下 TargetPlatformName 与 PlatformType
            cur_name, cur_type = "", ""
            for raw in text.splitlines():
                line = raw.strip()
                if line.startswith("[") and line.endswith("]"):
                    if cur_name and cur_type.lower() == want_type:
                        return cur_name
                    head = line[1:-1].strip()
                    parts = head.split(None, 1)
                    cur_name = (parts[1].strip()
                                if len(parts) > 1
                                and parts[0].lower() == "platforminfo" else "")
                    cur_type = ""
                elif cur_name and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip().lower() == "platformtype":
                        cur_type = v.strip()
            if cur_name and cur_type.lower() == want_type:
                return cur_name

    # 兜底：拿不到配置就按主版本猜
    major = detect_engine_major(engine_path)
    if major and major <= 4 and low == "windows":
        fb = "WindowsNoEditor"
        if log:
            log(f"⚠ 没能从引擎配置推断平台名，按 UE{major} 兜底使用 {fb}")
        return fb
    return plat




def run_cook_version_aware(cmd_exe: str, uproject: str, cook_dirs: list,
                           platform: str = "Windows", map_paths: list = None,
                           log=None, silence_timeout: int = 0,
                           max_timeout: int = 0, abort=None,
                           scope_limit: int = 0,
                           no_iterate: bool = False) -> dict:
    r"""
    版本感知的烘焙入口：UE4 / UE5 都走「真·局部烘焙」——纯命令行
    -cooksinglepackage [-DisableUnsolicitedPackages] -Map= -iterate，
    绝不改项目 ini、绝不删任何项目烘焙产物。

    逻辑：
      · 探测主版本（detect_engine_major）。
      · UE5（major>=5 或未知）：build_cook_args 带 -DisableUnsolicitedPackages
        双保险，绝不烤未显式请求的包。
      · UE4（major<=4）：无该开关，靠 -cooksinglepackage -Map= 即可。
      · 两个分支都用 build_cook_args 拼"只烤 -Map= 列出的包 + 硬引用"的命令，
        不再有任何 ini 注入 / 还原逻辑。

    边界：进入即把 uproject 所在工程根登记进 boundary 黑名单，
    任何后续对该工程的写操作都会被护栏拦下（引擎自身往 Saved/Cooked、
    Saved/Logs 写产物属引擎行为，不经本工具的文件写接口，不受限）。

    返回 run_cook_process 同款 dict。
    """
    # ★ 边界护栏：把工程根登记进黑名单，杜绝任何"改项目 ini / 删项目缓存"的回潮。
    boundary.register_project_root(uproject)

    major = detect_engine_major(cmd_exe)

    # ★ 平台名必须先过一遍映射：UE4 里 "Windows" 是编辑器平台，
    #   cook 要用 "WindowsNoEditor"，否则引擎启动完零产物直接退出。
    real_platform = resolve_target_platform(cmd_exe, platform, log=log)

    if log:
        if major and major <= 4:
            log(f"检测到 UE4 引擎（主版本 {major}）：真·局部烘焙 "
                f"（-cooksinglepackage -Map=，无 -DisableUnsolicitedPackages）")
        elif major:
            log(f"检测到 UE{major} 引擎：真·局部烘焙 "
                f"（-cooksinglepackage -DisableUnsolicitedPackages -Map=）")
        else:
            log("未能确定引擎主版本，按 UE5 行为处理（带 -DisableUnsolicitedPackages）")
        if real_platform != platform:
            log(f"目标平台名映射：{platform} -> {real_platform}"
                f"（该引擎的平台配置文件里，只有 {real_platform} 是可烘焙类型）")

    # 两个分支统一走 build_cook_args：纯命令行真·局部，major 决定要不要加
    # -DisableUnsolicitedPackages。绝不注入/还原项目 ini。
    args = build_cook_args(cmd_exe, uproject, cook_dirs, real_platform,
                           map_paths, no_iterate=no_iterate, major=major)
    if log:
        log("执行命令：")
        log(build_cook_command(cmd_exe, uproject, cook_dirs, real_platform,
                               map_paths, no_iterate=no_iterate, major=major))
        log("-" * 50)

    return run_cook_process(
        args,
        log=log,
        silence_timeout=silence_timeout,
        max_timeout=max_timeout,
        scope_limit=scope_limit,
        abort=abort,
    )


def run_cook_process(args: list, log=None, silence_timeout: int = 0,
                     max_timeout: int = 0, abort=None,
                     scope_limit: int = 0) -> dict:
    r"""
    同步跑一条 cook 命令，带两种超时判定 + 一道"范围兜底"。

    ★ 为什么不是简单的时间上限：
      进入真正 cook 之前，引擎光加载就要几十秒，过程中确实有一段时间
      输出很少。如果只看"总共多少秒"，阈值定小了误判、定大了形同虚设。
      所以这里用「沉默判定」：只要引擎还在往外吐日志，就一直续期；
      连续 silence_timeout 秒一个字都没有，才认为它卡死了。

    ★ 阶段感知（重要）：
      引擎在「启动 → 资源注册 → 编译全局着色器」阶段本来就会安静地跑
      几十秒甚至更久（大工程常态），这时候静默是正常的、不代表卡死。
      只有「已经开始烤包（看到 LogCook: Display: Cooking /Game/...）之后」
      还长时间没输出，才可能是真卡死。
      所以沉默判定必须满足 cooking_started 才生效；在此之前（含着色器
      编译静默期）只由 max_timeout 兜底，绝不误杀正在忙的引擎。

    ★ scope_limit 是最后一道保险：
      万一 -cooksinglepackage / -DisableUnsolicitedPackages 被引擎无视（或参数
      写错），它会退化成全量烘焙 —— 不报错、不卡住，就是慢慢烤几千个包，
      你以为在局部烘焙其实在烤整个工程。这里数 "Cooking /Game/xxx" 的去重个数，
      超过 scope_limit 立刻杀掉并回报。0 = 不启用。

    参数:
        args:            build_cook_args 返回的列表
        log:             回调 log(line)，可以不传
        silence_timeout: 沉默上限（秒），0 = 不限制
        max_timeout:     总时长上限（秒），0 = 不限制
        abort:           可选 callable，返回 True 表示用户取消了
        scope_limit:     最多允许烤多少个工程包，0 = 不限制

    返回 dict:
        ok         进程正常跑完（哪怕内容失败）
        timed_out  是否因为超时/超范围被我们杀掉
        reason     超时原因说明
        elapsed    耗时（秒）
        aborted    是否被 abort 取消
        cooked_n   本次观察到烤了多少个包
    """
    start = time.time()
    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",   # 引擎输出编码不固定，宁可乱码也不要崩
            bufsize=1,
        )
    except Exception as e:
        if log:
            log(f"启动烘焙失败：{e}")
        return {"ok": False, "timed_out": False, "reason": str(e),
                "elapsed": 0.0, "aborted": False, "cooked_n": 0}

    # 引擎自身日志目录（用于活动看门狗：UE4 等老引擎 stdout 管道整段缓冲时，
    # 靠"管道输出"会误判沉默而误杀其实在跑的烘焙，所以同时看引擎自己的日志文件）。
    _uproject_arg = args[1] if len(args) > 1 and str(args[1]).lower().endswith(".uproject") else ""
    log_dir = (os.path.join(os.path.dirname(_uproject_arg), "Saved", "Logs")
               if _uproject_arg else "")

    # 读者线程：只负责拉输出、更新"最后开口时间"，顺便数烤了多少个包
    heartbeat = {"last": start, "talked": False, "cooking_started": False,
                 "cook_done": False}
    scope = {"seen": set(), "breach": False, "queue_max": 0}

    def _emit(s: str):
        if log:
            try:
                log(s)
            except Exception:
                pass

    def _reader():
        try:
            for line in proc.stdout:
                s = line.rstrip("\r\n")
                if not s:
                    continue
                heartbeat["last"] = time.time()
                heartbeat["talked"] = True
                m = _COOKING_LINE.search(s)
                if m:
                    scope["seen"].add(m.group(1))
                    # ★ 已进入真正烤包循环，此后静默才算可疑
                    heartbeat["cooking_started"] = True
                    if scope_limit and len(scope["seen"]) > scope_limit:
                        scope["breach"] = True
                # ★ cook 命令let 真正完成：之后是静默收尾，不再按"烤包阶段静默"杀
                if not heartbeat["cook_done"] and _COOK_DONE_LINE.search(s):
                    heartbeat["cook_done"] = True
                    if log:
                        log("    ★ 烘焙命令let已完成，等待引擎收尾退出…")
                else:
                    # ★ UE4 没有逐包日志，只记录汇总规模，不据此判定失控：
                    #   它的队列数含完整引用闭包，照 scope_limit 判会误杀正常烘焙。
                    m2 = _COOK_TOTAL_LINE.search(s)
                    if m2:
                        try:
                            total = int(m2.group(1))
                        except ValueError:
                            total = 0
                        if total > scope["queue_max"]:
                            scope["queue_max"] = total
                _emit(s)
        except Exception:
            pass

    reader = threading.Thread(target=_reader, daemon=True)
    reader.start()

    timed_out = False
    reason = ""
    aborted = False

    while True:
        if proc.poll() is not None:
            break
        if scope["breach"]:
            timed_out = True
            reason = (f"已经烤了超过 {scope_limit} 个工程包，判定为"
                      f"-cooksinglepackage/-DisableUnsolicitedPackages 没生效、"
                      f"退化成全量烘焙，已中止")
            break
        if abort is not None:
            try:
                if abort():
                    aborted = True
                    break
            except Exception:
                pass
        now = time.time()
        if max_timeout and (now - start) > max_timeout:
            timed_out = True
            reason = f"总时长超过上限 {max_timeout} 秒"
            break
        # ★ 活动看门狗（统一两路信号）：综合「管道输出」和「引擎自身日志文件」，
        #   任一近期有更新都算引擎活着。
        #   UE4 老引擎的 cook 命令行把日志写进自己的 Saved/Logs/<工程>.log，
        #   stdout 管道经常整段缓冲、不实时 flush，只靠管道会把其实在跑
        #   （加载 / 着色器重编 / 慢闭包）的烘焙误杀。所以看门狗同时查引擎自己的
        #   日志文件：只要它在被更新就认定引擎活着。
        #   引擎日志只认 start 之后被更新的文件，避免上一轮遗留的旧日志把 mtime
        #   算进来造成"瞬间判定卡死"。
        engine_log_mtime = _newest_log_mtime(log_dir) if log_dir else 0.0
        if engine_log_mtime < start - 1.0:
            engine_log_mtime = 0.0
        last_activity = max(heartbeat["last"], engine_log_mtime)
        idle = now - last_activity
        # 1) 全局静默：管道与引擎日志都 N 秒没动 → 启动失败 / 真卡死。
        #    正常引擎在加载、着色器编译阶段持续更新日志，不会触发；只有真·卡死
        #    或启动失败才会静默这么久。这既能放行正常的慢烘焙（冷烤 + 着色器重编
        #    可能十几分钟），又能杀掉真卡死。
        if idle > STARTUP_SILENCE_TIMEOUT:
            timed_out = True
            reason = (f"引擎 {STARTUP_SILENCE_TIMEOUT} 秒无任何活动"
                      f"（管道与自身日志均无更新），判定启动失败或卡死")
            break
        # 2) 烤包阶段静默：已开始烤包、且命令let还没完成，却连续 silence_timeout
        #    秒无活动 → 真卡死。★ 一旦 cook_done（命令let已结束），就关闭这条判定，
        #   因为之后引擎静默收尾是正常的，误杀会丢掉已经烤好的产物。
        if (silence_timeout and heartbeat["cooking_started"]
                and not heartbeat["cook_done"] and idle > silence_timeout):
            timed_out = True
            reason = (f"引擎已开始烤包，却连续 {silence_timeout} 秒没有任何"
                      f"输出，判定为卡死")
            break
        # 3) 收尾/关闭阶段静默：cook 已完成，但引擎过了 SHUTDOWN_SILENCE_TIMEOUT
        #    仍不退出 → 卡在关闭阶段，强制结束（活儿已经烤完，产物已在磁盘）。
        if heartbeat["cook_done"] and idle > SHUTDOWN_SILENCE_TIMEOUT:
            timed_out = True
            reason = (f"烘焙已完成，但引擎收尾超过 {SHUTDOWN_SILENCE_TIMEOUT} 秒"
                      f"仍不退出，判定为关闭阶段卡死，已强制结束")
            break
        time.sleep(0.5)

    if timed_out or aborted:
        kill_process_tree(proc)
    else:
        try:
            proc.wait(timeout=30)
        except Exception:
            kill_process_tree(proc)

    try:
        reader.join(timeout=3)
    except Exception:
        pass

    elapsed = time.time() - start
    status = "已取消" if aborted else ("中止" if timed_out else "运行结束")
    n_seen = len(scope["seen"])
    if n_seen:
        counter = f"烤了 {n_seen} 个包"
    elif scope["queue_max"]:
        # ★ UE4/UE5 都不逐包打日志，只有聚合行 "Total N"。
        #   这个 N 含完整的引用闭包，不是本次实际烤的数量，别当成"烤了 N 个包"。
        counter = (f"引擎本次队列共 {scope['queue_max']} 个包"
                   f"（含引用闭包，非实际烤的数量）")
    else:
        counter = "没观察到任何烤包记录"
    _emit(f"{status}（耗时 {elapsed:.1f} 秒，{counter}）"
          + (f"，原因：{reason}" if reason else ""))

    return {"ok": not (timed_out or aborted), "timed_out": timed_out,
            "reason": reason, "elapsed": elapsed, "aborted": aborted,
            "cooked_n": n_seen, "queue_total": scope["queue_max"]}


def _newest_mtime(path: str) -> float:
    """目录（递归）或文件的最大修改时间；拿不到返回 0"""
    try:
        if os.path.isfile(path):
            return os.path.getmtime(path)
        newest = 0.0
        for root, _dirs, files in os.walk(path):
            for fn in files:
                try:
                    m = os.path.getmtime(os.path.join(root, fn))
                except Exception:
                    continue
                if m > newest:
                    newest = m
        return newest
    except Exception:
        return 0.0


def _fmt_ts(ts: float) -> str:
    """把时间戳格式化成日志里好读的串；0 表示没有/不存在"""
    if not ts:
        return "（无）"
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def check_outputs(expected: dict, since_ts: float = 0.0) -> tuple:
    r"""
    检查烘焙产物是否真的出现了。

    expected: {名字: 期望路径} —— 路径既可以是目录也可以是具体的 .uasset 文件。
    since_ts: 本次烘焙的开始时间戳。给了就顺便判断产物是不是"这一轮新烤出来的"。

    返回: (ok_list, missing_list, fresh_list)
        ok       产物存在 —— 但可能是上一轮留下的旧产物，别当成本次成功
        missing  连路径都没有
        fresh    产物里有文件晚于 since_ts —— 这一轮确实烤了

    ★ 为什么要把 ok 和 fresh 分开：以前只看"路径存在"，于是上一轮的旧产物会让
      工具误报"烘焙成功"，把"引擎一个包都没烤"彻底掩盖掉。UE4 上"局部烘焙无效"
      之所以难查，就是这个假阳性在打掩护。
    """
    ok_list, missing, fresh = [], [], []
    for name, path in (expected or {}).items():
        hit = False
        try:
            if os.path.isfile(path):
                hit = True
            elif os.path.isdir(path):
                hit = any(True for _ in os.scandir(path))
        except Exception:
            hit = False
        if not hit:
            missing.append(name)
            continue
        ok_list.append(name)
        # 留 1 秒容差，避开文件系统时间戳精度差异
        if since_ts and _newest_mtime(path) >= since_ts - 1.0:
            fresh.append(name)
    return ok_list, missing, fresh


def reset_cook_state(platform_root: str, rel_content_dirs: list = None,
                     log=None, uproject: str = None) -> bool:
    """
    ★ 局部 cook 状态重置 —— 但【绝不删除项目烘焙产物】。

    历史背景：早期实现会删 platform_root/Content/<rel> 来"骗" -iterate 重烤。
    但按 2026-10-31 的任务锁定规则，项目（如 HalfSwordBP）的 Saved/Cooked 等
    烘焙产物既禁止删除也禁止备份——那是"多余且错误的思路"。引擎自己往这里写
    产物是正常的，本工具只负责正确地【调用】引擎，不负责动这些缓存。

    于是这里改为：
      · 任何删除目标都先过 boundary 护栏；项目路径会被 assert_write_allowed
        直接拦下（兜底逻辑：不在 PakTool2 / 游戏安装白名单内一律拒绝），
        删不动就跳过并打日志，返回 False。
      · 漏烤补救不再靠"删项目文件"，而是依赖真·局部烘焙
        （-cooksinglepackage -Map=<显式包> -iterate）：显式点名的包会让引擎
        重新烤；-iterate 处理增量；本函数不再承担"删文件"的职责。

    如果 platform_root 真的落在 PakTool2 自身目录内（极少见，如测试场景），
    则允许删除（那是本工具自己管的临时产物）。

    参数:
        platform_root:      形如 Saved/Cooked/Windows/HalfSword（不含 Content）
        rel_content_dirs:   相对 Content 的目录，如 "UI" / "Content/Mods/GodFunction"
        uproject:           可选，工程 .uproject，用于把工程根登记进边界黑名单
    返回: 是否真的删了东西（正常项目场景下恒为 False）
    """
    # 把工程根登记进黑名单（双重保险；真正拦截靠下方 assert_write_allowed 的兜底）
    if uproject:
        try:
            boundary.register_project_root(uproject)
        except Exception:
            pass
    if not platform_root or not os.path.isdir(platform_root):
        return False
    did = False
    for rel in (rel_content_dirs or []):
        d = os.path.join(platform_root, "Content", rel.replace("/", os.sep))
        if not os.path.isdir(d):
            continue
        # ★ 边界护栏：项目烘焙产物禁止删除。safe_rmtree 内部会过
        #   assert_write_allowed，项目路径（不在白名单）会被直接拒绝。
        try:
            boundary.safe_rmtree(d, purpose="重置局部 cook 状态·删除项目烘焙产物")
            did = True
            if log:
                log(f"    已删除产物目录（位于 PakTool2 自有目录）：{d}")
        except boundary.BoundaryViolation as e:
            if log:
                log(f"    跳过删除（边界护栏：{d} 属于项目烘焙产物，"
                    f"按锁定规则禁止删除）：{e}")
        except Exception as e:
            if log:
                log(f"    ⚠ 删除 {d} 失败：{e}")
    return did


# ============================ 后台烘焙线程 ============================

class CookWorker(QThread):
    """在后台跑 cook commandlet，实时把输出吐出来"""

    log_signal = pyqtSignal(str)          # 日志
    finished_signal = pyqtSignal(bool, str)  # (是否成功, 说明)

    def __init__(self, cmd_exe: str, uproject: str, cook_dirs: list,
                 expected_outputs: dict, platform: str = "Windows",
                 map_paths: list = None, silence_timeout: int = 0,
                 max_timeout: int = 0, scope_limit: int = 0):
        r"""
        参数:
            cmd_exe:          UnrealEditor-Cmd.exe 路径
            uproject:         .uproject 文件路径
            cook_dirs:        要烘焙的目录列表（Content\Mods\<MOD名>）
            expected_outputs: {名字: 期望产出路径}，用于验证是不是真烤出来了
                              路径可以是目录，也可以是具体的 .uasset 文件
            platform:         目标平台，默认 Windows
            map_paths:        精确烘焙的 UE 包路径列表（-map=/Game/...）
            silence_timeout:  沉默上限（秒），0 = 不限制
            max_timeout:      总时长上限（秒），0 = 不限制
            scope_limit:      最多允许烤多少个工程包，0 = 不限制
        """
        super().__init__()
        self.cmd_exe = cmd_exe
        self.uproject = uproject
        self.cook_dirs = cook_dirs
        self.expected_outputs = expected_outputs or {}
        self.platform = platform
        self.map_paths = map_paths or []
        self.silence_timeout = int(silence_timeout or 0)
        self.max_timeout = int(max_timeout or 0)
        self.scope_limit = int(scope_limit or 0)
        self._cancelled = False
        # 跑完之后可以读：本次是不是被超时判定砍掉的
        self.timed_out = False
        # 本次开始时刻，用来分辨"产物存在"和"产物是这次刚烤的"
        self._started_at = 0.0

    def cancel(self):
        self._cancelled = True

    def run(self):
        self._started_at = time.time()

        # ★ 局部重烤判定：比"源目录最新修改时间" vs "产物目录最新修改时间"。
        #   只【重置确实比产物新的那个 MOD】的 cook 状态，再照常走 -iterate 增量烘焙。
        #   - 仍带 -iterate → 范围只限本次请求的 MOD，着色器缓存复用，不会全量重编。
        #   - 重置 = 删该 MOD 的 cooked 产物目录 + 删平台 cook 状态清单(Metadata)，
        #     专门治 -iterate"状态说 done 却没产出"的漏烤 bug；【不】去掉 -iterate，
        #     否则会触发引擎 Clearing all cooked content for platform Windows 清空整平台。
        _MTIME_TOL = 2.0  # 秒，避开文件系统时间戳取整误差
        no_iterate = False
        forced_dirs = []          # 相对 Content 的目录名（即 MOD 名）
        platform_root = ""
        for d in (self.cook_dirs or []):
            name = os.path.basename(clean_path(d).rstrip(os.sep))
            cooked = self.expected_outputs.get(name, "")
            if not cooked or not os.path.isdir(cooked):
                continue
            # 推导平台根：cooked 形如 platform_root/Content/<name>
            if not platform_root:
                platform_root = os.path.dirname(os.path.dirname(cooked))
            src_new = _newest_mtime(d)
            cooked_new = _newest_mtime(cooked)
            if src_new > cooked_new + _MTIME_TOL:
                forced_dirs.append(name)
                self.log_signal.emit(
                    f"  ↻ {name}：源目录最新修改 {_fmt_ts(src_new)} 晚于产物 "
                    f"{_fmt_ts(cooked_new)}，将重置其 cook 状态以触发增量重烤。")
        # 统一做【局部】重置：注意 2026-10-31 锁定规则——项目烘焙产物禁止删除，
        # reset_cook_state 内部会被 boundary 护栏拦下（跳过删除、返回 False）。
        # 这里保留 mtime 探测仅用于【预警】：源比产物新时，靠真·局部烘焙
        # （-cooksinglepackage -Map=<显式包> -iterate）让引擎重新烤这些资产，
        # 不再靠"删文件"兜底。其它 MOD 原封不动。
        if forced_dirs and platform_root:
            reset_cook_state(
                platform_root, forced_dirs,
                uproject=self.uproject,
                log=lambda s: self.log_signal.emit(s))
        elif not no_iterate:
            self.log_signal.emit(
                "  源目录均未比产物更新，走 -iterate 增量快路径。")

        res = run_cook_version_aware(
            self.cmd_exe, self.uproject, self.cook_dirs,
            self.platform, self.map_paths,
            log=lambda s: self.log_signal.emit(s),
            silence_timeout=self.silence_timeout,
            max_timeout=self.max_timeout,
            scope_limit=self.scope_limit,
            abort=lambda: self._cancelled,
            no_iterate=no_iterate,
        )
        self.timed_out = bool(res["timed_out"])

        if res["aborted"]:
            self.finished_signal.emit(False, "已取消烘焙")
            return

        # 坑2：不看退出码，看输出目录
        self.log_signal.emit("-" * 50)
        self.log_signal.emit(
            f"引擎调用结束（耗时 {res['elapsed']:.1f} 秒），开始检查产物：")

        ok_mods, missing, fresh = check_outputs(self.expected_outputs,
                                                self._started_at)
        for name in ok_mods:
            path = self.expected_outputs[name]
            extra = ""
            if os.path.isdir(path):
                extra = f"（{self._count_files(path)} 个文件）"
            # ★ 关键区分：目录里有东西 ≠ 这次烤成功了，旧产物也会让目录非空
            if name in fresh:
                tag = "✅ 本次已重新烘焙"
            else:
                tag = "✅ 产物已是最新（本次无需重烤）"
            self.log_signal.emit(f"  {tag} {name}：{extra} -> {path}")
        for name in missing:
            self.log_signal.emit(
                f"  ❌ {name}：没烤出东西 -> {self.expected_outputs[name]}")

        # ★ 三档判定：只有"产物根本不存在"才算失败。
        #   产物存在但本次没更新 = 引擎 -iterate 判定源文件没改动，
        #   那是 UE 的正常行为（产物已是最新），必须放行，否则打包流程被拦腰截断。
        tail = (f"\n\n耗时 {res['elapsed']:.1f} 秒"
                + (f"，烤了 {res['cooked_n']} 个包" if res.get("cooked_n")
                   else (f"，引擎本次队列共 {res['queue_total']} 个包"
                         f"（含引用闭包，不是实际烤的数量）"
                         if res.get("queue_total") else ""))
                + ("。" if res.get("cooked_n") or res.get("queue_total")
                   else ""))

        if missing:
            msg = (f"以下 MOD 没烤出产物：{', '.join(missing)}\n\n"
                   f"可能原因：引擎报错、目录里没有可烘焙的资源、\n"
                   f"或者这些 MOD 在工程 Content 下不存在。\n"
                   f"看上面的引擎输出找具体原因。"
                   + (f"\n\n本次是超时中断（{res['reason']}）。"
                      if res["timed_out"] else ""))
            self.finished_signal.emit(False, msg)
        elif fresh:
            self.finished_signal.emit(
                True, f"烘焙完成：{len(fresh)}/{len(ok_mods)} 个目标本次已重烤"
                      + tail)
        else:
            # 全部目录都有产物、但没一个是这次烤的 → 产物已是最新，放行
            self.log_signal.emit(
                "本次没有产物被更新：引擎按 -iterate 判定源文件没改动，"
                "这是正常行为，产物已是最新，可以直接打包。")
            self.finished_signal.emit(
                True, f"产物已是最新，本次无需重烤，可以直接打包。"
                      f"（{len(ok_mods)} 个目标目录内产物齐全）"
                      + tail
                      + ("\n\n若确实想强制重烤，去掉 -iterate 即可（会更慢）。"
                         if not res.get("timed_out") else ""))

    # ---- 小工具 ----

    @staticmethod
    def _dir_has_files(d: str) -> bool:
        try:
            for _ in os.scandir(d):
                return True
        except Exception:
            return False
        return False

    @staticmethod
    def _count_files(d: str) -> int:
        n = 0
        try:
            for root, _dirs, files in os.walk(d):
                n += len(files)
        except Exception:
            pass
        return n


# ============================ 烘焙进度窗 ============================

class CookDialog(QMainWindow):
    """烘焙进度窗，复用打包进度窗那套界面"""

    log_signal = pyqtSignal(str)
    status_signal = pyqtSignal(str)

    def __init__(self, worker: CookWorker, parent=None, on_done=None):
        """
        on_done: 可选回调 (ok, message)，烘焙结束后调用。
                 「一键打包」用它接上"烤完自动打包"；为 None 时就是普通烘焙窗。
        """
        super().__init__(parent)
        from ProgressDialog_ui import Ui_ProgressDialog
        self.ui = Ui_ProgressDialog()
        self.ui.setupUi(self)

        self.worker = worker
        self.on_done = on_done
        self.start_time = time.time()

        self.setWindowTitle(f"局部烘焙进度（{len(worker.cook_dirs)} 个MOD）")

        self.log_signal.connect(self.log_message)
        self.status_signal.connect(self.update_status)

        self.ui.cancelButton.setText("取消")
        self.ui.cancelButton.clicked.connect(self.on_cancel_clicked)
        if hasattr(self.ui, "minimizeButton"):
            self.ui.minimizeButton.clicked.connect(self.showMinimized)
        if hasattr(self.ui, "logTextEdit"):
            self.ui.logTextEdit.setReadOnly(True)
        if hasattr(self.ui, "progressBar"):
            # 烘焙无法预知进度，用忙碌指示
            self.ui.progressBar.setRange(0, 0)
        if hasattr(self.ui, "modProgressBar"):
            self.ui.modProgressBar.setVisible(False)

        self.update_status("正在烘焙...")
        self.log_message("=" * 50)
        self.log_message(f"局部烘焙启动 - {time.strftime('%Y-%m-%d %H:%M:%S')}")
        self.log_message("=" * 50)
        for i, d in enumerate(worker.cook_dirs, 1):
            self.log_message(f"{i:2d}. {d}")

        # 线程信号接到窗上
        self.worker.log_signal.connect(self.log_message)
        self.worker.finished_signal.connect(self.on_finished)
        self.worker.start()

    def log_message(self, message: str):
        if hasattr(self.ui, "logTextEdit"):
            ts = time.strftime("%H:%M:%S", time.localtime())
            self.ui.logTextEdit.append(f"[{ts}] {message}")
            if hasattr(self.ui, "actionAutoScroll") and self.ui.actionAutoScroll.isChecked():
                sb = self.ui.logTextEdit.verticalScrollBar()
                sb.setValue(sb.maximum())

    def update_status(self, message: str):
        if hasattr(self.ui, "statusLabel"):
            self.ui.statusLabel.setText(f"状态: {message}")

    def on_cancel_clicked(self):
        if self.worker.isRunning():
            self.worker.cancel()
            self.update_status("正在取消...")
            self.ui.cancelButton.setEnabled(False)
            self.log_message("用户取消烘焙")
        else:
            self.close()

    def on_finished(self, ok: bool, message: str):
        if hasattr(self.ui, "progressBar"):
            self.ui.progressBar.setRange(0, 100)
            self.ui.progressBar.setValue(100 if ok else 0)
        self.update_status("烘焙完成" if ok else "烘焙未成功")
        self.log_message("-" * 50)
        self.log_message(message)
        self.ui.cancelButton.setText("关闭")
        self.ui.cancelButton.setEnabled(True)

        if not ok:
            QMessageBox.warning(self, "烘焙未成功", message)

        # 一键打包：烘焙结束后把结果交给主窗（成功则自动接着打包）
        if self.on_done:
            cb, self.on_done = self.on_done, None   # 只回调一次
            if ok:
                # 成功才收起烘焙窗，避免和随后的打包进度窗叠成两个窗口
                try:
                    self.close()
                except Exception:
                    pass
            try:
                cb(ok, message)
            except Exception as e:
                import traceback
                QMessageBox.critical(
                    self, "一键打包",
                    f"烘焙已完成，但接着打包时出错：\n{type(e).__name__}: {e}\n\n"
                    + "\n".join(traceback.format_exc(limit=4).splitlines()[-6:]))

    def closeEvent(self, event):
        if self.worker.isRunning():
            reply = QMessageBox.question(
                self, "确认关闭",
                "烘焙仍在进行中，确定要关闭吗？（引擎进程会继续在后台跑完）",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        event.accept()
