# -*- coding: utf-8 -*-
r"""
check_write_gate.py —— R10 静态检查：扫描 app/*.py 里绕过 boundary 网关的写操作。

用法:
    python tools/check_write_gate.py            # 检查并打印报告（有违规时退出码 1）

规则：除 boundary.py 自身外，源码里不允许出现裸的
    shutil.copy2 / shutil.move / shutil.rmtree / os.remove / os.makedirs
    / open(<写模式>) / Path.write_text
写操作必须走 boundary.safe_* 网关。

白名单例外（有意保留，不算违规）:
    · progress_dialog.py 的「保存日志」open —— 用户在文件对话框里自选的目标位置
    · packer.py _reject 里的 os.remove 兜底 —— safe_remove 被拒时的回退，带日志
    · 注释/字符串里的写法（以 # 开头或包含中文说明）
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(HERE, "app")

# 允许裸写的例外：文件名 -> (行内容必须包含的标记)
EXEMPT_MARKERS = {
    # 用户自选保存位置，不是工具自身写点
    "progress_dialog.py": ["getSaveFileName"],
    # safe_remove 被拒时的兜底直删（带 debug_log）
    "packer.py": ["回退直接删除半成品"],
}

PATTERNS = [
    (re.compile(r"^\s*shutil\.(copy2|copy|move|rmtree)\("), "shutil 写操作"),
    (re.compile(r"^\s*os\.(remove|makedirs|renames?)\("), "os 写操作"),
    # (?<![\w.]) 排除 boundary.safe_open / self.safe_open 这类网关调用
    (re.compile(r"(?<![\w.])open\([^)]*['\"]([wax+])"), "open 写模式"),
    (re.compile(r"\.write_text\("), "Path.write_text"),
]


def check() -> int:
    violations = []
    for fn in sorted(os.listdir(APP)):
        if not fn.endswith(".py") or fn == "boundary.py":
            continue
        path = os.path.join(APP, fn)
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            hit = None
            for pat, label in PATTERNS:
                if pat.search(line):
                    hit = label
                    break
            if not hit:
                continue
            # 例外：±6 行内带白名单标记的写点（有意保留的兜底/用户自选目标）
            ctx = "".join(lines[max(0, i - 7): i + 6])
            if any(m in ctx for m in EXEMPT_MARKERS.get(fn, [])):
                continue
            violations.append((fn, i, hit, stripped[:100]))

    if not violations:
        print("OK: 所有写操作均已走 boundary.safe_* 网关（或属白名单例外）")
        return 0
    print(f"发现 {len(violations)} 处绕过网关的写操作：")
    for fn, i, label, text in violations:
        print(f"  {fn}:{i}  [{label}]  {text}")
    return 1


if __name__ == "__main__":
    sys.exit(check())
