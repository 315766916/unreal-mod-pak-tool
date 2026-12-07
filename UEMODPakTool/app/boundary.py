# -*- coding: utf-8 -*-
r"""
boundary.py —— PakTool2 操作边界硬约束（任务级，持久化在代码里，不依赖对话上下文）

★ 本文件是「白名单 + 护栏」的唯一权威实现。只要本模块被 import，下列约束就在
  运行时强制生效：本工具的代码一旦试图在「项目 / 其它工程」上写或删，直接抛
  BoundaryViolation 卡死，而不是偷偷把整工程烤了或把配置改坏。

  这层护栏是为了扛住两类事件：对话上下文被压缩、以及切换模型——这两种情况下
  「我（agent）记不记得规则」不可靠，但代码里的拦截不会失效。

═══════════════════════════════════════════════════════════════════════════
  用户于 2026-10-31 锁定的操作边界（持续到本任务完成删除）：
  1. 唯一可写 / 改 / 删 / 执行的目录：PakTool2 根目录及其子目录。
  2. 项目（如 HalfSwordBP）及其它工程（如 K:\dumpProjectBoundary\MODMake）：
       · 允许：调用引擎工具（UnrealEditor-Cmd.exe / UnrealPak.exe）、阅读、查看、
               把东西复制进 PakTool2。
       · 禁止：任何手写 / 修改 / 创建 / 删除 / 备份，尤其是：
           - 改项目的 Config/*.ini（含 DefaultGame.ini / DefaultEngine.ini）
           - 删 / 备份项目的 Saved/Cooked 等任何烘焙产物
           - 在项目或其它工程目录里建 / 改任何文件
  3. 引擎被调用后，自己往项目 Saved/Cooked、Saved/Logs 写烘焙产物，是引擎行为，
     不是本工具手写，允许（不归本护栏管）。
  4. 游戏安装目录（MOD 最终落地的 LogicMods）是工具的合法输出目标，允许写。
  5. 绝不创建 steam_appid.txt 或任何类似文件。
═══════════════════════════════════════════════════════════════════════════

  白名单策略：本工具能写的目标只有两类——PakTool2 根（已构建产物 / 配置 / 临时 /
  日志 / 输出）和游戏安装根（运行时注册）。除此之外，任何写 / 删一律拒绝。
  黑名单策略：任何被 register_project_root 登记过的工程根，本工具一律禁止手写，
  作为兜底（即使未来有人把删除逻辑加回来，safe_rmtree 也会先拦一道）。
"""

import os
import shutil

try:
    # PROJECT_ROOT 是工程总目录（PakTool2），比代码根 UEMODPakTool 高一层，
    # 这样才能同时覆盖 UEMODPakTool/、output/、Engine/ 等。
    from paths import PROJECT_ROOT as PAKTOOL2_ROOT
except Exception:  # 极端情况下 paths 不可 import 时，退化到「app 的祖父目录」
    _here = os.path.dirname(os.path.abspath(__file__))
    _code_root = os.path.dirname(_here) if os.path.basename(_here).lower() in ("app", "src") else _here
    PAKTOOL2_ROOT = os.path.dirname(_code_root)


# 白名单：允许本工具手写的根。PakTool2 根必在；游戏安装根运行时注册。
_ALLOWED_WRITE_ROOTS = [os.path.abspath(os.path.realpath(PAKTOOL2_ROOT))]

# 白名单补充：游戏安装目录（installer 写 MOD 的目标），运行时由 register_* 填充。
_GAME_INSTALL_ROOTS = []

# 黑名单：任何项目 / 其它工程的禁写根，运行时把 uproject 所在工程根注进来。
_PROJECT_OFFLIMITS = set()


class BoundaryViolation(Exception):
    """试图在项目 / 其它工程上越界写 / 删时抛出。"""


def looks_like_project(path: str) -> bool:
    """从路径自身向上查工程特征，命中任一即认为是 UE 工程根/子目录。

    ★ 不依赖「烘焙时是否已经 register_project_root」：首跑、未烘焙时黑名单为空，
      这里也必须能识别工程，防止把工程目录注册成游戏安装根（R05）。
    """
    if not path:
        return False
    p = os.path.abspath(os.path.realpath(path))
    if os.path.isfile(p):
        p = os.path.dirname(p)
    for _ in range(8):
        if os.path.isfile(os.path.join(p, os.path.basename(p) + ".uproject")):
            return True
        try:
            names = set(os.listdir(p))
        except OSError:
            names = set()
        if any(n.lower().endswith(".uproject") for n in names):
            return True
        if {"Content", "Saved"}.issubset({n.lower() for n in names}):
            return True
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return False


def register_project_hint(path: str):
    """把路径自身的工程特征登记进黑名单（启动时预注册，R05-B）。"""
    if not path or not looks_like_project(path):
        return
    p = os.path.abspath(os.path.realpath(path))
    if os.path.isfile(p):
        p = os.path.dirname(p)
    for _ in range(8):
        try:
            names = {n.lower() for n in os.listdir(p)}
        except OSError:
            names = set()
        if any(n.endswith(".uproject") for n in names):
            register_project_root(p)
            return
        if {"content", "saved"}.issubset(names):
            register_project_root(p)
            return
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent


def register_project_root(uproject_or_dir: str):
    """把一个工程根加入禁写黑名单（运行时调用，如拿到 uproject 路径时）。"""
    if not uproject_or_dir:
        return
    p = os.path.abspath(os.path.realpath(uproject_or_dir))
    if os.path.isfile(p):
        p = os.path.dirname(p)
    _PROJECT_OFFLIMITS.add(p)
    # 撤销误加：一旦确定某根是工程，先前注册过的游戏安装根立即失效（R05-C）。
    for gr in list(_GAME_INSTALL_ROOTS):
        if _under(gr, [p]):
            _GAME_INSTALL_ROOTS.remove(gr)


def is_project_root(path: str) -> bool:
    """path 是否落在已注册的工程/项目禁写根内（含根本身）。"""
    if not path:
        return False
    return _under(path, list(_PROJECT_OFFLIMITS))


def register_game_install_root(path: str):
    """把游戏安装根加入白名单（installer 初始化时调用）。

    ★ 安全：绝不能把 UE 工程根加进白名单 —— 白名单优先于黑名单，
      一旦误加，assert_write_allowed 就会放行对工程的写入（锁定规则禁止）。
      这里检测到工程根直接抛 BoundaryViolation，让调用方拒绝安装。

    R11（时空 2026-12-07 拍板）：注册前向上探测 —— 沿途任何一层发现 *.uproject
    直接拒绝（是 UE 工程）；并且必须在某一层祖先里找到 Engine\\Binaries 目录
    （真·游戏安装根的特征），找不到也拒绝 —— 防止把任意随便的目录注册成可写根。
    """
    if not path:
        return
    ap = os.path.abspath(os.path.realpath(path))
    # 自查工程特征 + 已登记黑名单，双重拒绝；不再依赖「烘焙时填充黑名单」。
    if looks_like_project(ap) or is_project_root(ap):
        raise BoundaryViolation(
            f"拒绝把工程目录注册成游戏安装目录（锁定规则禁止写工程）：{path}。\n"
            f"请把安装目录指向游戏的 Content\\Paks\\LogicMods。")
    _assert_game_install(ap, path)
    # 幂等：重复注册（每次回滚都会调）不重复追加，避免列表无限膨胀。
    if not any(os.path.normcase(x) == os.path.normcase(ap)
               for x in _GAME_INSTALL_ROOTS):
        _GAME_INSTALL_ROOTS.append(ap)


def _assert_game_install(ap: str, origin: str):
    """R11：沿祖先向上探测（最多 12 层）——

    · 任何一层目录含 *.uproject → 是 UE 工程根，拒绝；
    · 必须在某层祖先含 Engine\\Binaries 子目录 → 才承认是游戏安装根；
    · 两样都没命中（到盘根）→ 拒绝。
    """
    p = ap
    for _ in range(12):
        try:
            names = os.listdir(p)
        except OSError:
            names = []
        if any(n.lower().endswith(".uproject") for n in names):
            raise BoundaryViolation(
                f"拒绝注册：目标沿途发现 UE 工程（*.uproject），这是工程不是游戏目录：\n"
                f"{origin}\n（探测到 {p}）")
        if os.path.isdir(os.path.join(p, "Engine", "Binaries")):
            return
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    raise BoundaryViolation(
        f"拒绝注册：目标不像游戏安装目录（沿途没找到 Engine\\Binaries）：\n"
        f"{origin}\n游戏安装目录应形如 \\<游戏>\\Content\\Paks\\LogicMods，"
        f"其上层必有 \\<游戏>\\Engine\\Binaries。")


def check_game_install(path: str) -> tuple:
    """R11 公开探测入口：返回 (是否游戏安装目录, 拒绝原因)。

    供「配置编辑」阶段校验自动安装位置用（不产生注册副作用，真正注册
    仍发生在安装/回滚时的 register_game_install_root）。
    """
    try:
        if not path:
            return False, "路径为空"
        _assert_game_install(os.path.abspath(os.path.realpath(path)), path)
        return True, ""
    except BoundaryViolation as e:
        return False, str(e)


def is_writable_target(path: str) -> bool:
    """R13：单一「目标可写」判定，全工具只此一处。

    对已存在的文件用 'r+b' 试打开 —— 比 os.access(st_mode) 更贴近真实 ACL
    （Windows 管理员/组策略下 os.access 可能虚报 True）。不存在的目标不算只读，
    交给后续创建流程去判断。
    """
    try:
        if not os.path.exists(path):
            return True
        if not os.path.isfile(path):
            return os.access(path, os.W_OK)
        with open(path, "r+b"):
            pass
        return True
    except OSError:
        return False


def _under(path: str, roots) -> bool:
    ap = os.path.abspath(os.path.realpath(path))
    for r in roots:
        r = os.path.abspath(os.path.realpath(r))
        if ap == r or ap.startswith(r + os.sep):
            return True
    return False


def assert_write_allowed(path: str, purpose: str = ""):
    """
    本工具要写 / 删 path 前必须过这一关。越界直接抛 BoundaryViolation。

    返回 None 表示放行；抛异常表示被锁定规则拦下。
    """
    # ★ 黑名单优先（R05-C）：即使目标同时落在白名单里，工程根也一律拒绝。
    if _PROJECT_OFFLIMITS and _under(path, list(_PROJECT_OFFLIMITS)):
        raise BoundaryViolation(
            f"越界写/删被拒绝（任务锁定规则）：{path}\n"
            f"本项目只允许写 PakTool2 目录，禁止手写/改/删项目或其它工程文件。"
            + (f"\n{purpose}" if purpose else ""))
    if _under(path, _ALLOWED_WRITE_ROOTS) or _under(path, _GAME_INSTALL_ROOTS):
        return
    # 兜底：既不在白名单也不在黑名单（例如临时传入的奇怪路径），一律拒绝，宁可不跑。
    raise BoundaryViolation(
        f"写/删目标不在白名单内被拒绝：{path}\n"
        f"只允许写 PakTool2 目录（及已注册的游戏安装目录）。"
        + (f"\n{purpose}" if purpose else ""))


def safe_remove(path: str, purpose: str = ""):
    """os.remove 的安全版：先过边界检查。"""
    assert_write_allowed(path, purpose)
    os.remove(path)


def safe_rmtree(path: str, purpose: str = ""):
    """shutil.rmtree 的安全版：先过边界检查（用于拦住任何对项目烘焙产物的删除）。"""
    assert_write_allowed(path, purpose)
    shutil.rmtree(path, ignore_errors=False)


def safe_open(path: str, mode: str = "r", *args, **kwargs):
    """open 的安全版：写模式先过边界检查。"""
    write_mode = ("w" in mode) or ("a" in mode) or ("x" in mode) or ("+" in mode)
    if write_mode:
        assert_write_allowed(path, "open(写)")
    return open(path, mode, *args, **kwargs)


# ★ 单一网关（R23）：工具里所有「拷贝 / 移动 / 建目录」统一从这里走。
#   调用方不需要记住先 register 再 assert，网关自己保证写前过边界。
def safe_makedirs(path: str, exist_ok: bool = True, purpose: str = ""):
    assert_write_allowed(path, purpose or "创建目录")
    os.makedirs(path, exist_ok=exist_ok)


def safe_copy2(src: str, dst: str, purpose: str = ""):
    assert_write_allowed(dst, purpose or "复制文件")
    shutil.copy2(src, dst)


def safe_move(src: str, dst: str, purpose: str = ""):
    assert_write_allowed(src, purpose or "移动来源")
    assert_write_allowed(dst, purpose or "移动目标")
    shutil.move(src, dst)
