#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
路径容错工具

打包和烘焙都要用，所以单独抽出来（原来这些函数写在 Main.py 里）。
用户可能填进来各种乱七八糟的东西（工程根、Content、Mods、已烘焙目录、
.uproject 文件、引擎根目录、Binaries\Win64、正斜杠、多余引号、
末尾反斜杠、大小写不对……），统一在这里兜住。
"""

import os


def clean_path(raw: str) -> str:
    """
    清洗用户输入的路径。

    处理：首尾空白 / 成对引号 / 正斜杠混写 / 末尾多余分隔符 / . 与 .. / 环境变量。
    """
    p = (raw or "").strip()
    # 去掉成对引号（从资源管理器"复制文件地址"粘贴时常带，含中文引号）
    quote_pairs = [('"', '"'), ("'", "'"), ("\u201c", "\u201d"),
                   ("\u2018", "\u2019"), ("\u300c", "\u300d")]
    while True:
        for lq, rq in quote_pairs:
            if len(p) >= 2 and p[0] == lq and p[-1] == rq:
                p = p[1:-1].strip()
                break
        else:
            break
    # 去掉首尾空白与不可见字符
    p = p.strip().strip("\u200b\ufeff \t\r\n")
    if not p:
        return ""
    try:
        p = os.path.expandvars(os.path.expanduser(p))
        # normpath：统一分隔符、吃掉末尾分隔符、展开 . 和 ..
        p = os.path.normpath(p)
        # 修正大小写，让回写到输入框的路径和磁盘上的写法一致
        p = realcase_path(p)
    except Exception:
        pass
    return p


def realcase_path(p: str) -> str:
    """
    把路径各段的大小写修正成磁盘上的真实写法。

    Windows 不区分大小写，content\\mods 一样能打开，但回写进输入框
    显示成小写会让人以为填错了，这里统一纠正。
    """
    try:
        p = os.path.normpath(p)
        drive, tail = os.path.splitdrive(p)
        # 盘符统一大写（m: -> M:）；UNC 路径不动，避免改坏服务器名
        if drive and len(drive) == 2 and drive[1] == ":":
            drive = drive.upper()
        parts = [seg for seg in tail.replace("/", os.sep).split(os.sep) if seg]
        cur = (drive + os.sep) if drive else ""
        for seg in parts:
            if not os.path.isdir(cur):
                cur = os.path.join(cur, seg)
                continue
            try:
                entries = os.listdir(cur)
            except Exception:
                cur = os.path.join(cur, seg)
                continue
            real = next((e for e in entries if e.lower() == seg.lower()), seg)
            cur = os.path.join(cur, real)
        return cur or p
    except Exception:
        return p


def find_subdir(parent: str, name: str) -> str:
    """大小写不敏感地查找子目录，找不到返回空串（兼容 content / MODS 这类写法）"""
    try:
        if not parent or not os.path.isdir(parent):
            return ""
        for entry in os.listdir(parent):
            if entry.lower() == name.lower() and os.path.isdir(os.path.join(parent, entry)):
                return os.path.join(parent, entry)
    except Exception:
        pass
    return ""


def find_file(parent: str, name: str) -> str:
    """大小写不敏感地查找文件，找不到返回空串"""
    try:
        if not parent or not os.path.isdir(parent):
            return ""
        for entry in os.listdir(parent):
            if entry.lower() == name.lower() and os.path.isfile(os.path.join(parent, entry)):
                return os.path.join(parent, entry)
    except Exception:
        pass
    return ""


def is_cooked_path(p: str) -> bool:
    """判断路径是否位于已烘焙(Cooked)输出目录内"""
    if not p:
        return False
    return "cooked" in [seg.lower() for seg in p.replace("/", os.sep).split(os.sep)]


# Cooked 输出里跟工程自身无关的目录，选 Content 根时必须排除。
# ★ Engine 这一层是必踩的坑：Saved\Cooked\Windows 下面同时会有
#     <工程名>\Content 和 Engine\Content，按字母序 Engine 排在前面，
#    一旦用 sorted() 取第一个就拿到了引擎产物，后面拼路径全部错位。
_COOKED_EXCLUDE = {"engine", "metadata", "shadercache", "localization"}


def guess_project_name(root: str) -> str:
    """从 .uproject 文件名推工程名（决定 Cooked 输出里那一层目录叫什么）"""
    if not root or not os.path.isdir(root):
        return ""
    cur = root
    for _ in range(3):
        try:
            for entry in sorted(os.listdir(cur)):
                if entry.lower().endswith(".uproject"):
                    return os.path.splitext(entry)[0]
        except Exception:
            pass
        parent = os.path.dirname(cur)
        if not parent or parent == cur:
            break
        cur = parent
    return ""


def _cooked_root(project_root: str) -> str:
    """定位 Saved\\Cooked 目录（project_root 可以是工程根，也可以是 Content）"""
    if not project_root:
        return ""
    base = project_root
    for _ in range(3):
        d = find_subdir(find_subdir(base, "Saved"), "Cooked")
        if d:
            return d
        parent = os.path.dirname(base)
        if not parent or parent == base:
            break
        base = parent
    return ""


def _platform_dirs(cooked: str) -> list:
    """列出平台目录，Windows 排前面"""
    try:
        names = [n for n in os.listdir(cooked)
                 if os.path.isdir(os.path.join(cooked, n))]
    except Exception:
        return []
    # Windows < WindowsEditor < WindowsServer < WindowsClient 之外的排后面
    def _rank(n: str) -> int:
        low = n.lower()
        if low == "windows":
            return 0
        if low.startswith("windows"):
            return 1
        return 2
    return [os.path.join(cooked, n)
            for n in sorted(names, key=lambda x: (_rank(x), x.lower()))]


def find_cooked_content_root(project_root: str, project_name: str = "") -> str:
    r"""
    定位已烘焙输出里的 **Content 目录**（高级模式要它）。

    有了这一层，任何 Content 下的相对路径（不管是不是 Mods）都能直接拼：
        <root>/<Content>/<rel>/xxx.uasset

    兼容两种层级：<平台>/Content 与 <平台>/<工程名>/Content。

    挑选优先级（数字越小越优先）：
        0  <平台>/<工程名>/Content        工程名 == .uproject 文件名，最准
        1  <平台>/<其它非引擎层>/Content  工程名没推断出来时的兜底
        2  <平台>/Content                 老版本 UE 的直挂形态
    平台目录优先取 Windows。找不到返回空串。
    """
    cooked = _cooked_root(project_root)
    if not cooked:
        return ""
    # 没传工程名就自己从 .uproject 推
    want = (project_name or guess_project_name(project_root) or "").lower()

    for pdir in _platform_dirs(cooked):
        found = []
        direct = find_subdir(pdir, "Content")
        if direct:
            found.append((2, direct))
        try:
            subs = sorted(os.listdir(pdir))
        except Exception:
            subs = []
        for sub in subs:
            if sub.lower() in _COOKED_EXCLUDE:
                continue
            nested = find_subdir(os.path.join(pdir, sub), "Content")
            if not nested:
                continue
            found.append((0 if sub.lower() == want else 1, nested))
        if found:
            found.sort(key=lambda x: x[0])
            return found[0][1]
    return ""


def find_cooked_mods(project_root: str, project_name: str = "") -> str:
    r"""
    在 工程根\\Saved\\Cooked\\<平台>\\...\\Content\\Mods 中定位已烘焙的 MOD 目录。

    同时兼容两种层级：<平台>/Content/Mods 与 <平台>/<工程名>/Content/Mods，
    平台目录优先取 Windows。跟 find_cooked_content_root 一样要避开 Engine 那层。
    """
    cooked = _cooked_root(project_root)
    if not cooked:
        return ""
    want = (project_name or guess_project_name(project_root) or "").lower()

    for pdir in _platform_dirs(cooked):
        found = []
        direct = find_subdir(find_subdir(pdir, "Content"), "Mods")
        if direct:
            found.append((2, direct))
        try:
            subs = sorted(os.listdir(pdir))
        except Exception:
            subs = []
        for sub in subs:
            if sub.lower() in _COOKED_EXCLUDE:
                continue
            nested = find_subdir(find_subdir(
                os.path.join(pdir, sub), "Content"), "Mods")
            if nested:
                found.append((0 if sub.lower() == want else 1, nested))
        if found:
            found.sort(key=lambda x: x[0])
            return found[0][1]
    return ""
