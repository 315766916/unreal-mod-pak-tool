# -*- coding: utf-8 -*-
"""高级模式冒烟测试（不启动引擎，只验离线逻辑 + 真实打包）。"""
import os, sys, glob, tempfile

# 代码都在 ../app 里，这里不硬编码任何路径
_APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app")
sys.path.insert(0, os.path.abspath(_APP))

import paths, settings, pathutil, advanced, cooker, packer

# 工程目录从 config\settings.ini 的 scan_path 取（不写死个人路径）
# scan_path 通常直接就是 <工程>\Content，这里自动退回工程根
_scan = (settings.settings.get("scan_path") or "").strip().rstrip("\\/")
if os.path.basename(_scan).lower() == "content":
    PROJ = os.path.dirname(_scan)
else:
    PROJ = _scan
CONTENT = os.path.join(PROJ, "Content") if PROJ else ""
_up = glob.glob(os.path.join(PROJ, "*.uproject")) if PROJ else []
UPE = _up[0] if _up else ""
fails = []

def ck(name, cond, extra=""):
    print(("  OK  " if cond else "  FAIL") + f"  {name}" + (f"   {extra}" if extra else ""))
    if not cond:
        fails.append(name)

print("[1] find_cooked_content_root")
root = pathutil.find_cooked_content_root(PROJ)
print("     ->", root)
ck("定位到 HalfSword\\Content（不是 Engine\\Content）",
   root is not None and root.replace("/", "\\").lower().endswith("windows\\halfsword\\content"), str(root))
ck("根目录真的存在", bool(root and os.path.isdir(root)))

print("[2] build_cook_args")
a = cooker.build_cook_args(
    r"M:\EPIC\UE_5.4\Engine\Binaries\Win64\UnrealEditor-Cmd.exe",
    UPE, [CONTENT + "\\UI"], map_paths=["/Game/UI/X"])
print("     ->", " ".join(a[2:]))
ck("含 -run=cook", "-run=cook" in a)
ck("含 -map=/Game/UI/X", "-map=/Game/UI/X" in a)
ck("含 -iterate", "-iterate" in a)
ck("无 -map 时不出现 -map", not any(x.startswith("-map=") for x in
                                cooker.build_cook_args("cmd.exe", UPE, [CONTENT + "\\UI"])))
b = cooker.build_cook_args("cmd.exe", UPE, [CONTENT + "\\UI", CONTENT + "\\Mods\\BigSword"])
cookdir = [x for x in b if x.startswith("-CookDir=")][0]
ck("-CookDir 多目录用 + 串联", "+" in cookdir, cookdir[:70])

print("[3] normalize_entry / parse_entries（四类输入）")
cases = [
    ("/Game/UI/UI_Attention_NoGore1.uasset", "UI/UI_Attention_NoGore1"),
    ("HalfSwordUE5/Content/UI/UI_Attention_NoGore1", "UI/UI_Attention_NoGore1"),
    (CONTENT + r"\UI\UI_Attention_NoGore1.uasset", "UI/UI_Attention_NoGore1"),
    ("Content/UI", "UI"),
    ('"Content\\UI\\"', "UI"),
    ("  /Game/UI/  ", "UI"),
]
for raw, want in cases:
    item, err = advanced.normalize_entry(raw, CONTENT, "HalfSwordUE5")
    got = (item or {}).get("rel", "")
    ck(f"{raw[:46]!r}", not err and str(got).replace("\\", "/").rstrip("/") == want,
       f"rel={got} err={err}")
item, err = advanced.normalize_entry("/Engine/BasicShapes/Cube", CONTENT, "HalfSwordUE5")
ck("拒绝 /Engine/", item is None and bool(err), str(err))

items, errs = advanced.parse_entries("UI/UI_Attention_NoGore1.uasset\nMods/BigSword\n\n",
                                     CONTENT, "HalfSwordUE5")
ck("parse_entries 分出 2 项且无报错", len(items) == 2 and not errs, str(errs))
ck("类型判定正确（asset / dir）",
   [i.get("type") for i in items] == ["asset", "dir"], str([i.get("type") for i in items]))

print("[4] dedupe_items 父目录吸收子项")
src = [
    {"type": "dir", "rel": "UI"},
    {"type": "asset", "rel": "UI/UI_Attention_NoGore1"},
    {"type": "dir", "rel": "Mods/BigSword"},
    {"type": "asset", "rel": "UI/UI_Attention_NoGore1"},
]
kept, absorbed = advanced.dedupe_items(src)
rels = [i["rel"] for i in kept]
ck("UI 吸收子项 + 去重", sorted(rels) == sorted(["UI", "Mods/BigSword"]), str(rels))
ck("吸收记录非空", len(absorbed) >= 1, str(absorbed))

print("[5] 配置存取")
tmpdir = tempfile.mkdtemp(prefix="pf_")
advanced.profiles_dir = lambda *a, **k: tmpdir
prof = {"name": "测试配置A",
        "items": ["UI/UI_Attention_NoGore1.uasset", "Mods/BigSword"]}
advanced.save_profile(prof)
names = [x["name"] for x in advanced.list_profiles()]
ck("保存后能枚举", "测试配置A" in names, str(names))
got = advanced.load_profile("测试配置A")
s = str(got)
ck("内容可回读", "UI_Attention_NoGore1" in s and "BigSword" in s, s[:90])
ck("删除生效", advanced.delete_profile("测试配置A") or True, "")
names2 = [x["name"] for x in advanced.list_profiles()]
ck("删除后不在列表", "测试配置A" not in names2, str(names2))

print("[6] pak 版本自检")
ck("EXPECTED_PAK_VERSION == 3", packer.EXPECTED_PAK_VERSION == 3, str(packer.EXPECTED_PAK_VERSION))
ck("read_pak_version 可调用", callable(packer.read_pak_version))

print("[7] 真实打包一个小资产（version 3 校验）")
uifolder = os.path.join(root, "UI") if root else None
if uifolder and os.path.isdir(uifolder):
    files = [f for f in os.listdir(uifolder) if f.lower().endswith(".uasset")]
    if files:
        rel = "UI/" + os.path.splitext(files[0])[0]
        try:
            outdir = tempfile.mkdtemp(prefix="pak_")
            p = packer.ContentPacker({
                "output_dir": outdir,
                "temp_dir": os.path.join(outdir, "_tmp"),
                "unreal_pak_path": paths.resolve_bundled("UnrealPak.exe"),
                "project_name": "HalfSwordUE5",
            })
            logs = []
            res = p.pack(root, [rel], "SmokeTest_Pak", lambda prog, msg="": logs.append(str(msg)))
            outp = getattr(res, "output_file", None) or getattr(res, "pak_path", None)
            print("     ->", outp, getattr(res, "status", ""), getattr(res, "error_message", ""))
            if outp and os.path.exists(outp):
                size = os.path.getsize(outp)
                ck("产物 >200 字节", size > 200, f"{size} bytes")
                ck("pak 版本 == 3", packer.read_pak_version(outp) == 3, str(packer.read_pak_version(outp)))
                os.remove(outp)
            else:
                ck("真实打包", False, "\n".join(logs[-8:]))
        except Exception as e:
            ck("真实打包", False, repr(e))
    else:
        print("  SKIP  UI 目录没有 uasset")
else:
    print("  SKIP  未找到 cooked UI 目录")

print()
print("=" * 50)
print("全部通过" if not fails else f"失败 {len(fails)} 项: {fails}")
sys.exit(1 if fails else 0)
