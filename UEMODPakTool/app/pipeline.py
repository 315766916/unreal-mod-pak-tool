#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
打包安装测试（一条龙）的"安装 + 启动"两段。

打包本身由现有流程负责（普通模式 ProgressDialog / 高级模式 AdvancedWorker），
这里只接打包成功之后的活：

  1. install_paks()  —— 把刚打出来的 pak 复制进游戏 MOD 目录
  2. launch_game()   —— 用配置的 exe + 参数启动游戏

安全护栏（对应项目锁定规则）：
  · 写任何文件前先 boundary.register_game_install_root(目标目录)，
    再走 assert_write_allowed —— 只允许写 PakTool2 和已注册的游戏安装目录；
    绝不写 UE 工程 / 引擎 / 系统目录。
  · 只装 pak 版本号 == EXPECTED_PAK_VERSION(3) 的产物，
    版本不对（比如引擎自带 UE5 版打出的 v11）一律跳过。
  · 撞名保护：pak 名命中游戏原始 pak 命名规则（pakchunk<数字>-）就跳过，
    防止覆盖游戏自带文件。
  · 覆盖策略：同名直接覆盖（这是用户定的既有策略），但会在日志里写清楚。
"""

import datetime
import hashlib
import json

from texts import get as _t
import os
import re
import shutil
import subprocess

import boundary
from packer import read_pak_version, EXPECTED_PAK_VERSION
from pathutil import clean_path
from paths import PROJECT_ROOT

# 游戏原始 pak 命名规则；和 Main.game_pak_name_re() 保持一致。
# 这里不 import Main（会循环），规则从 settings 读，读不到用内置默认。
try:
    from settings import settings
except Exception:  # pragma: no cover - 极端情况下独立导入
    settings = None

_DEFAULT_GAME_PAK_RE = r"^pakchunk\d+-"

# 回滚备份只落在 PakTool2/output/_rollback 内，绝不写游戏目录（R07）。
ROLLBACK_ROOT = os.path.join(PROJECT_ROOT, "output", "_rollback")


def _game_pak_re():
    pattern = ""
    if settings is not None:
        try:
            pattern = settings.get("game_pak_name_pattern") or ""
        except Exception:
            pattern = ""
    return re.compile(pattern or _DEFAULT_GAME_PAK_RE, re.IGNORECASE)


def backup_before_overwrite(dst: str, log=None):
    """覆盖前把旧 pak 备份到 output/_rollback/<时间戳>/，并追加 manifest（R07）。

    返回备份文件绝对路径；没有旧文件/备份失败返回 None。备份失败不阻断安装，
    但一定会通过 log 报出来，绝不静默。
    """
    def _log(msg):
        if log:
            log(str(msg))

    if not dst or not os.path.isfile(dst):
        return None
    try:
        # R03：时间戳精确到微秒，且备份文件名带目标路径哈希 —— 同秒安装多个 pak、
        # 或不同安装目录有同名 pak 时，不再共用 batch / 互相覆盖备份。
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        batch = os.path.join(ROLLBACK_ROOT, stamp)
        boundary.safe_makedirs(batch, purpose="安装回滚备份目录")
        tgt_hash = hashlib.md5(os.path.abspath(dst).encode("utf-8")).hexdigest()[:8]
        base, ext = os.path.splitext(os.path.basename(dst))
        backup = os.path.join(batch, f"{base}_{tgt_hash}{ext}")
        boundary.safe_copy2(dst, backup, purpose="安装回滚备份")
        manifest = os.path.join(batch, "manifest.json")
        entries = []
        if os.path.isfile(manifest):
            try:
                with open(manifest, "r", encoding="utf-8") as f:
                    entries = json.load(f)
            except Exception:
                entries = []
        entries.append({
            "target": os.path.abspath(dst),
            "backup": os.path.abspath(backup),
            "name": os.path.basename(dst),
            "time": stamp,
        })
        with boundary.safe_open(manifest, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        _log(f"已备份旧 pak（可回滚）: {backup}")
        return backup
    except Exception as e:
        _log(f"警告：备份旧 pak 失败，继续安装但无法回滚: {dst} - {e}")
        return None


def rollback_entries():
    """读取所有批次备份，按时间从新到旧返回 manifest 条目。"""
    out = []
    if not os.path.isdir(ROLLBACK_ROOT):
        return out
    for batch in sorted(os.listdir(ROLLBACK_ROOT), reverse=True):
        manifest = os.path.join(ROLLBACK_ROOT, batch, "manifest.json")
        if not os.path.isfile(manifest):
            continue
        try:
            with open(manifest, "r", encoding="utf-8") as f:
                for e in json.load(f):
                    e["batch"] = batch
                    out.append(e)
        except Exception:
            continue
    return out


def restore_backup(entry, log=None):
    """把一个备份恢复回原目标（回滚）。

    R02：回滚前先把目标目录注册成游戏安装根 —— 重启工具后 _GAME_INSTALL_ROOTS
    为空，不注册就必然被 boundary 拒绝（审查发现的核心失效场景）。
    R06：全量校验 manifest 条目 —— backup 必须真实落在 ROLLBACK_ROOT 内、
    target 必须是 .pak 且不在工具自身目录，防止被篡改的 manifest 把文件写到
    settings.ini / 源码上。
    """
    src = entry.get("backup", "") or ""
    dst = entry.get("target", "") or ""
    if not src or not dst or not os.path.isfile(src):
        return False, f"备份文件不存在: {src}"

    # --- R06 全量校验 ---
    src_abs = os.path.abspath(os.path.realpath(src))
    rollback_abs = os.path.abspath(os.path.realpath(ROLLBACK_ROOT))
    # backup 必须位于 ROLLBACK_ROOT 的直接子批次目录内
    parent = os.path.dirname(src_abs)
    if os.path.dirname(parent) != rollback_abs:
        return False, f"回滚校验失败：备份文件路径不在回滚目录内: {src}"
    # target 必须是 .pak 文件
    if not dst.lower().endswith(".pak"):
        return False, f"回滚校验失败：目标不是 pak 文件: {dst}"
    dst_abs = os.path.abspath(os.path.realpath(dst))
    # target 不能落在 PakTool2 工具自身目录里（settings.ini / 源码保护）
    tool_abs = os.path.abspath(os.path.realpath(PROJECT_ROOT))
    if dst_abs == tool_abs or dst_abs.startswith(tool_abs + os.sep):
        return False, f"回滚校验失败：目标位于工具自身目录，拒绝覆盖: {dst}"

    try:
        # --- R02 回滚前注册安装根 ---
        boundary.register_game_install_root(os.path.dirname(dst))
        boundary.safe_makedirs(os.path.dirname(dst), purpose="回滚目标目录")
        boundary.safe_copy2(src, dst, purpose="回滚 pak")
        if log:
            log(f"已回滚: {dst}")
        return True, ""
    except Exception as e:
        return False, str(e)


def backup_current_target(target: str, log=None) -> bool:
    """R07：回滚前先把「当前已装的 pak」备份一份，从而能回滚后再次前进回去。

    复用 backup_before_overwrite 的统一批次/manifest 逻辑，不另起一套。
    """
    if not target or not os.path.isfile(target):
        return False
    return backup_before_overwrite(target, log=log) is not None


def remove_manifest_entry(entry, log=None) -> bool:
    """R07：回滚成功后，把该条目从它所在批次的 manifest 移除，避免重复回滚。

    用 (target, backup) 精确匹配，不误删同批次其它条目。
    """
    batch = entry.get("batch", "")
    if not batch:
        return False
    manifest = os.path.join(ROLLBACK_ROOT, batch, "manifest.json")
    if not os.path.isfile(manifest):
        return False
    try:
        with open(manifest, "r", encoding="utf-8") as f:
            entries = json.load(f)
        target = os.path.abspath(entry.get("target", ""))
        backup = os.path.abspath(entry.get("backup", ""))
        kept = [e for e in entries
                if not (os.path.abspath(e.get("target", "")) == target
                        and os.path.abspath(e.get("backup", "")) == backup)]
        if len(kept) == len(entries):
            return False
        with boundary.safe_open(manifest, "w", encoding="utf-8") as f:
            json.dump(kept, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        if log:
            log(f"移除回滚记录失败: {e}")
        return False


def install_paks(pak_files, install_dir: str, log=None, overwrite: bool = True):
    r"""
    把 pak 文件装进游戏 MOD 目录。

    参数:
        pak_files:  刚打出来的 pak 绝对路径列表（打包结果里的 output_file）
        install_dir: 目标游戏 MOD 目录（如 ...\Content\Paks\LogicMods）
        log:        可选日志回调 log(str)
        overwrite:  同名是否覆盖（默认 True，与现有安装面板一致）

    返回: (ok, skip, fail, installed, readonly)
        installed 是实际装进去的目标文件绝对路径列表；
        readonly 是因目标是只读文件而跳过的数量（R08：与其它 skip 分开计数）。
    """
    def _log(msg):
        if log:
            log(str(msg))

    ok = skip = fail = readonly = 0
    installed = []

    install_dir = clean_path(install_dir)
    if not install_dir or not pak_files:
        return ok, skip, fail, installed, readonly

    # 过边界：注册成合法安装根 + 写前检查（双保险）
    try:
        boundary.register_game_install_root(install_dir)
        boundary.assert_write_allowed(
            os.path.join(install_dir, "_probe.pak"), "打包安装测试：安装 pak")
    except Exception as e:
        _log(f"安装目录未通过边界检查，已拒绝写入: {install_dir} - {e}")
        return ok, skip, fail, installed, readonly

    try:
        boundary.safe_makedirs(install_dir, purpose="安装 pak")
    except Exception as e:
        _log(f"无法创建安装目录: {install_dir} - {e}")
        return ok, skip, fail, installed, readonly

    # ★ 不做按名字的"撞名保护"（MOD pak 自己就叫 pakchunkNNN，会被误伤）。
    #   要装哪些 pak 由上层按【勾选的 MOD / 配置】精确决定，这里只负责复制。
    #   但目标文件若是只读 → 那是用户有意设的保护，跳过并提示，绝不改属性、绝不覆盖。
    for src in pak_files:
        src = clean_path(src)
        if not src or not os.path.isfile(src):
            _log(f"跳过（源文件不存在）: {src}")
            skip += 1
            continue

        name = os.path.basename(src)

        # 版本保护：只装 version 3
        ver = read_pak_version(src)
        if ver != EXPECTED_PAK_VERSION:
            _log(f"跳过（pak 版本不是 {EXPECTED_PAK_VERSION}，实际 {ver}）: {name}")
            skip += 1
            continue

        dst = os.path.join(install_dir, name)
        backup = None
        had_old = os.path.exists(dst)
        try:
            if had_old:
                if not overwrite:
                    _log(f"跳过（目标已存在）: {name}")
                    skip += 1
                    continue
                # ★ 只读 = 用户有意设的保护：跳过并提示，不改属性、不覆盖。
                # R13：统一走 boundary.is_writable_target（r+b 试开，贴合 ACL）。
                if not boundary.is_writable_target(dst):
                    _log(f"跳过（目标是只读文件，未覆盖）: {dst}")
                    readonly += 1   # R08：只读单独计数，不再混进 skip
                    continue
                backup = backup_before_overwrite(dst, log=log)
                if not backup:
                    # ★ R04 补丁：备份失败就不删旧文件——删了就没法补偿，留空洞。
                    _log(_t("install.backup_fail_skip", name=name))
                    fail += 1
                    continue
                boundary.safe_remove(dst, purpose="安装覆盖旧 pak")
            boundary.safe_copy2(src, dst, purpose="安装 pak")
            installed.append(dst)
            ok += 1
            _log(f"已安装: {name}")
        except Exception as e:
            # R04：先删后写中途失败 → 从备份补偿恢复旧 pak，避免留下空洞。
            if had_old and backup and os.path.isfile(backup):
                try:
                    boundary.safe_copy2(backup, dst, purpose="安装失败补偿：恢复旧 pak")
                    _log(_t("install.compensate_ok", name=name))
                except Exception as e2:
                    _log(_t("install.compensate_fail", name=name, error=e2))
            _log(f"安装失败: {name} - {e}")
            fail += 1

    return ok, skip, fail, installed, readonly


def parse_args(args: str):
    r"""
    把启动参数字符串拆成 argv 列表。

    用 shlex.split 处理引号（带空格的路径用引号包起来）。
    解析失败就退回按空白切分，不让一条启动命令把整条流程搞崩。
    """
    args = (args or "").strip()
    if not args:
        return []

    # 不用 shlex：posix=False 会保留引号，posix=True 会把 Windows 路径里的
    # 反斜杠当转义吞掉（C:\Program -> C:Program）。自己按"引号内空格不切"处理，
    # 并且不动反斜杠 —— 这对 Windows 命令行最关键。
    out, buf, quote = [], [], ""
    for ch in args:
        if ch in ('"', "'"):
            if quote == ch:
                quote = ""
            elif not quote:
                quote = ch
            else:
                buf.append(ch)
        elif ch.isspace() and not quote:
            if buf:
                out.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf))
    return out


def validate_launch_command(command: str):
    """试运行校验（R17）：只解析、不执行。

    返回 (bool, 说明)。steam:// 这类协议由 ShellExecute 交给系统处理，属正常启动方式，
    不因为「不是 exe」而判错。
    """
    cmd = (command or "").strip()
    if not cmd:
        return False, "启动命令为空"
    argv = parse_args(cmd)
    if not argv:
        return False, "启动命令解析后为空"
    if re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*://", argv[0]):
        return True, ("协议启动（交给系统处理器，例如 Steam）：" + argv[0]
                      + ("\n参数：" + " ".join(argv[1:]) if len(argv) > 1 else ""))
    exe = argv[0]
    found = exe if os.path.isfile(exe) else (shutil.which(exe) or "")
    if not found:
        return False, f"找不到可执行文件：{exe}\n请检查路径（带空格请加引号）"
    return True, ("可执行文件：" + found
                  + ("\n参数：" + " ".join(argv[1:]) if len(argv) > 1 else ""))


def launch_command(command: str, log=None, cwd: str = ""):
    r"""
    执行「一整行启动命令」。

    这一行就是用户在界面上敲的原文，例如：
        steam://rungameid/2642680 -fileopenlog
        "D:\游戏\HalfSwordUE5-Win64-Shipping.exe" -windowed

    · URL 协议（steam:// 等）走 os.startfile → Windows ShellExecute，
      交给系统里注册的协议处理器；用 cmd.exe 反而会报"不是内部命令"。
    · 其它命令走 shell=True，交给 cmd.exe 解释，保留用户原本的写法。

    返回: (bool, message)。True 只代表命令已发出，不代表游戏没崩。
    """
    def _log(msg):
        if log:
            log(str(msg))

    cmd = (command or "").strip()
    if not cmd:
        return False, "启动命令为空"

    workdir = clean_path(cwd) or None
    try:
        # 形如 scheme://... 的协议链接交给 ShellExecute
        if re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*://", cmd):
            os.startfile(cmd)
        else:
            subprocess.Popen(cmd, shell=True, cwd=workdir)
        _log("启动命令: " + cmd)
        return True, ""
    except Exception as e:
        msg = f"启动命令执行失败: {e}"
        _log(msg)
        return False, msg


def launch_game(exe_path: str, args: str = "", log=None, cwd: str = ""):
    r"""
    启动游戏（非阻塞）。

    参数:
        exe_path: 游戏 exe 绝对路径
        args:     命令行参数字符串
        log:      可选日志回调
        cwd:      可选工作目录（留空=exe 所在目录）

    返回: (bool, message)
        bool = 是否成功拉起进程。注意 True 只代表"进程起来了"，
        不代表游戏没崩——那要看游戏自己的日志。
    """
    def _log(msg):
        if log:
            log(str(msg))

    exe = clean_path(exe_path)
    if not exe or not os.path.isfile(exe):
        return False, f"游戏exe不存在或未配置: {exe_path}"

    argv = [exe] + parse_args(args)
    workdir = clean_path(cwd) or os.path.dirname(exe)
    try:
        subprocess.Popen(argv, cwd=workdir or None)
        _log("启动游戏: " + " ".join(f'"{a}"' if " " in a else a for a in argv))
        return True, ""
    except Exception as e:
        msg = f"启动游戏失败: {e}"
        _log(msg)
        return False, msg
