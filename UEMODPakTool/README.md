# PakTool2

UE5 游戏 MOD 的一体化工具：**扫描 → 局部烘焙 → 打包 → 安装**，一条链路走完。

基于 PyQt6 的图形界面，底层调用 UE 官方的 `UnrealEditor-Cmd.exe`（烘焙）与 `UnrealPak.exe`（打包）。

---

## 功能

| 功能 | 说明 |
|---|---|
| **MOD 扫描** | 读取 UE 工程 `Content\Mods` 下的 MOD 列表，带复选框 |
| **局部烘焙** | 只烘焙勾选的 MOD，走 `-cooksinglepackage -Map=<该MOD资产> -iterate`（UE5 加 `-DisableUnsolicitedPackages`），不碰其他内容 |
| **打包** | 支持两种模式：**分别打包**（每个 MOD 一个 pak）/ **合并包**（多个 MOD 打进同一个 pak） |
| **一键打包** | 普通/高级模式都有：局部烘焙 → 烤完自动接着打包，不用点两次；烘焙没成功就不打包 |
| **高级模式** | 自定义「打包配置」：指定 Content 下任意目录 / 资产，一键烘焙 + 打成一个 pak |
| **一键安装** | 把 pak 装进游戏 MOD 目录，可选**复制**（默认）或**剪切** |
| **命名保护** | pak 名撞上 `pakchunk<数字>-` 这类游戏原 pak 命名时弹窗拦截（高级模式不做检查） |
| **路径容错** | 路径填错层级 / 多打引号 / 斜杠方向不对 / 大小写错误，都能自动纠正 |

---

## 高级模式：自定义打包配置

普通模式只能按 `Content\Mods\<MOD名>` 这一层打包。高级模式放开限制：左边列表换成
「打包配置」列表，点右侧的**高级模式**按钮即可切换。

**一个打包配置 = 一个 pak**，配置里可以混着放目录和单个资产：

```
UI                                  # 整个目录
Mods/AnimationModule                # 整个 MOD 目录
/Game/UI/UI_Attention_NoGore1       # 单个资产（写 UE 包路径也行）
<工程名>\Content\Music\BGM.uasset    # 单个资产（写磁盘路径也行）
```

点**一键打包**后会依次完成：

1. 自动局部烘焙这些目录和资产；
2. 每个配置打成一个 pak（配置内的所有内容合并进同一个 pak）。

### 烘焙范围与防跑飞

默认走稳妥路线：**只烤你指定的目录**，资产则自动换成它所在的目录一起烤。
所以配置里写 `/Game/UI/UI_Attention_NoGore1`，实际烘焙范围是 `Content\UI\`。

> **为什么默认不用 `-map=` 精确烤单个资产**：`-map=` 只认 `.umap`。喂普通
> `.uasset` 进去，引擎不报错，而是退回默认 seed **把整个工程烤一遍**（真机实测
> 触发了 6481 个包的 cook）。这条实验路线仍保留，但需要手动打开：
> `settings.ini` 里 `precise_map_mode = 1`；打开后只有 `.umap` 走 `-map=`，
> 其余资产照样按目录烤。

两道保险：

- **沉默判定**：连续 N 秒（`precise_silence_timeout`，默认 30 秒）引擎一个字都没输出
  才认为卡死。不看总时长 —— 引擎加载本身就要几十秒，固定时长容易误判。
  另加总时长上限（`precise_max_timeout`，默认 600 秒）兜底。
- **全量烘焙兜底**（`cook_scope_guard`，默认开）：数引擎日志里 `Cooking /Game/xxx`
  的去重个数，超过本轮允许的上限（按源目录资产数自动估算）立刻杀掉进程并中止，
  不会让它在后台悄悄烤完整个工程再回报"成功"。

### ⚠️ pak 内路径保持原样

```
/Game/UI/UI_Attention_NoGore1.uasset
    -> ../../../<工程名>/Content/UI/UI_Attention_NoGore1.uasset
```

**包名只作为输出文件名，不参与 pak 内的目录结构。** 资产之间的引用是按原包路径存的，
一旦重挂到别的目录，引用就断了，加载会直接失败。想让资产出现在 `Mods\<新MOD名>\` 下，
只能在 UE 里移动资产，打包阶段做不到。

### 配置文件

存在 `packprofiles\<包名>.json`，只记 **Content 相对路径**（不存绝对路径），
换机器也能直接用；因为这个原因它已在 `.gitignore` 中排除。

```json
{
  "name": "MyUIPatch",
  "note": "改掉一个 UI 素材",
  "items": [
    {"type": "dir", "rel": "UI"},
    {"type": "asset", "rel": "Music/BGM"}
  ]
}
```

---

## 环境要求

- Python **3.9+**
- **PyQt6**

```bash
pip install PyQt6
```

---

## 使用方法

```bash
python Main.py
```

首次运行请先填写界面上方三个路径（**填一次就会被记住**）：

| 输入框 | 填什么 | 容错 |
|---|---|---|
| **扫描地址** | UE 工程路径 | 填工程根目录 / `Content` / `Mods` 都能认 |
| **引擎路径** | UE 引擎根目录 | 填引擎根 / `Binaries\Win64` / 直接到 exe 都能认 |
| **游戏MOD目录** | 游戏里装 MOD 的目录 | 形如 `...\Content\Paks\LogicMods` |

> **关于打包源**
> 真正的打包源是**已烘焙（Cooked）**的 `Saved\Cooked\Windows\<工程名>\Content\Mods` 目录，
> 它由程序从「扫描地址」自动推导，**不需要也不应该手动填写** —— 该目录在引擎烘焙时会被删除重建。

---

## 配置文件 `settings.ini`

**这个文件不会随仓库分发**（已在 `.gitignore` 中排除），因为它包含你本机的路径。

程序采用**惰性创建**：启动时只读不写；文件不存在就走内置默认值，不会主动生成。
只有当你改动过可记忆项并执行操作后才会生成。

仓库里附带了 `settings.example.ini` 模板，复制成 `settings.ini` 后按需填写即可：

```ini
[PakTool2]
engine_root =        ; UE 引擎根目录（局部烘焙用）
scan_path =          ; UE 工程路径
install_path =       ; 游戏 MOD 安装目录
cooked_mods_root =   ; 已烘焙的 Mods 目录，留空则自动推导
unreal_pak_path =    ; UnrealPak.exe 路径，留空则自动探测
project_name =       ; 目标游戏工程名（决定 pak 内顶层目录名）
last_merged_name =   ; 上次用的合并包文件名
profile_dir =        ; 高级模式「打包配置」目录，留空则用 packprofiles\
precise_silence_timeout = 30   ; 精确烘焙的沉默上限（秒）
precise_max_timeout = 600      ; 精确烘焙的总时长上限（秒）

[Detect]
game_pak_name_pattern = ^pakchunk\d+-
install_dir_candidates =
    <你的游戏目录>\Content\Paks\LogicMods
```

### 界面文案也能改

`[Texts]` 段可以覆盖界面上任何一条文字，例如：

```ini
[Texts]
btn.pack = 开始打包
label.scan = 工程路径:
```

所有可用 key 见 `texts.py` 里的 `TEXTS` 字典。

---

## ⚠️ 重要：关于 `UnrealPak.exe`

**打包必须使用 UE4 时代的那一份 `UnrealPak.exe`（2016 年，约 6 MB）。**

实测结论：

| 版本 | 产出的 pak 格式 | 游戏能否加载 |
|---|---|---|
| UE4 版（约 6 MB） | **version 3** | ✅ 能 |
| UE5 版（引擎自带，约 180 KB） | version 11 | ❌ 不能 |

所以**不要**改用引擎 `Engine\Binaries\Win64` 下的那份。程序在打包后会强制校验版本号，
发现空包或版本不是 3 会直接报错 —— 避免产出"看起来成功、实际是废包"的结果。

由于 `UnrealPak.exe` 属于 Epic Games 的引擎二进制文件，其再分发受 Unreal Engine EULA 约束，
**本仓库不包含该二进制文件**，只提供源码。来源、版本指纹与 EULA 说明见同目录
[`UnrealPak.NOTICE.txt`](UnrealPak.NOTICE.txt)。

首次使用时请自行准备一份 **UE4 时代的 `UnrealPak.exe`**（2016-06-28 / 6,102,528 字节 /
MD5 `48d4f25d459838f426ff2ec1d26f1ffd`），放到程序目录下，或在工具的「Pak 引擎」下拉框
选择「自定义」指定绝对路径；也可选「自动」让工具自行定位。缺少它时其余功能不受影响，
仅打包步骤会提示定位该文件。

---

## pak 内的目录结构

两种打包模式下结构一致，UE4SS 按 `Mods` 下的文件夹名识别每个 MOD：

```
../../../<工程名>/Content/Mods/<MOD名>/...
```

---

## 打包成独立 exe（可选）

如果不希望目标机器装 Python，可以用 PyInstaller：

```bash
Engine\.venv\Scripts\pip install pyinstaller
Engine\.venv\Scripts\pyinstaller --noconfirm --onedir --windowed ^
    --add-data "config;config" --add-data "app\bin;app\bin" ^
    --paths app UEMODPakTool\LauncherPackTool.py
```

建议 `--onedir`（启动比单文件快）。分发时把 `UEMODPakTool\config\`、
`UEMODPakTool\app\bin\UnrealPak.exe` 一起放进产物目录，
`runtime\` 和 `output\` 会自动重建。

---

## 目录结构

（程序本体在 `UEMODPakTool\` 下；运行环境 Python venv 在 `Engine\.venv\`；
根目录只有 `run.bat` 一个启动器。详见文末「目录结构」一节。）

---

## 运行

```
双击 run.bat          ← 无黑框，推荐
或  Engine\.venv\Scripts\python.exe UEMODPakTool\LauncherPackTool.py
```

启动器（`UEMODPakTool\LauncherPackTool.py`）只做四件事：挑解释器
（优先 `Engine\.venv`）、把 `app\` 加进 `sys.path`、建目录并迁移旧配置、
拉起 `app\Main.py`。业务代码一行都不在里面。

- **依赖**：Python 3.11+ 与 PyQt6。运行环境统一放在 `Engine\.venv\`，
  换了机器重建即可：`Engine\.venv\Scripts\python.exe -m venv Engine\.venv`
  然后 `Engine\.venv\Scripts\pip install PyQt6`
- 没有 `Engine\.venv` 时启动器直接用当前解释器（需 PATH 里有 PyQt6），不会报错。
- 隐藏控制台后，异常会写进 `UEMODPakTool\runtime\logs\crash-*.log`。

## 目录结构

```
PakTool2/
├── run.bat                 启动器（根目录，双击无黑框）
├── Engine/                 运行环境
│   └── .venv/              Python + PyQt6（按需自建，不上传）
└── UEMODPakTool/           ★ 程序本体
    ├── LauncherPackTool.py 启动器 .py（业务逻辑不在这里）
    ├── README.md
    ├── app/                全部代码
    │   ├── Main.py         入口 + 主窗口
    │   ├── advanced.py     高级模式：打包配置 + 烘焙/打包编排
    │   ├── ui_MainUi.py    主窗口 UI（由 untitled.ui 生成，已手工改造）
    │   ├── packer.py       打包引擎（ModPacker / BatchPacker / ContentPacker）
    │   ├── cooker.py       局部烘焙（-cooksinglepackage / 看门狗）
    │   ├── installer.py    一键安装面板
    │   ├── boundary.py     ★ 写操作护栏（白名单/黑名单/fail-closed）
    │   ├── paths.py        ★ 目录布局唯一来源（自动推导 ROOT）
    │   ├── settings.py     settings.ini 读写（惰性创建 + UTF-8）
    │   ├── texts.py        界面文案中心
    │   ├── pathutil.py     路径容错工具
    │   ├── mod_scanner.py  MOD 扫描
    │   ├── progress_dialog.py / ProgressDialog_ui.py  进度窗
    │   ├── untitled.ui / ProgressDialog.ui            界面与设计源
    │   └── bin/UnrealPak.exe  UE4 版 UnrealPak（打 version 3）
    ├── config/             可以改的东西
    │   ├── settings.ini    你的设置（不上传）
    │   ├── settings.example.ini 模板
    │   └── profiles/       高级模式的打包配置
    ├── runtime/            随时可删（temp/ + logs/）
    ├── output/             打出来的 pak
    ├── dev/                冒烟测试等开发脚本
    └── docs/               预览图 / 历史备份
```

**所有路径都从 `app\paths.py` 取**，不要再在别处写
`os.path.dirname(__file__)` —— 代码搬家时只有它需要改（已支持自动推导，
无论代码在 `UEMODPakTool\app\` 还是平铺在别处都能跟过来）。

---

## 开发说明

- 所有**路径**与**文案**都从 `config\settings.ini` 读取，源码中不硬编码任何具体值。
- 换机器 / 换游戏 / 换引擎时，改 ini 即可，不用改代码。
- 改完代码跑一遍回归：`python dev\_smoke_test.py`（不启动引擎，含一次真实打包）。

---

## 许可证

本仓库自有源码以 **Unlicense** 发布（等同于公有领域，可任意使用、修改、分发、商用，
无需署名）——详见仓库根目录 [`LICENSE`](../LICENSE)。

`UnrealPak.exe` 不属于本仓库，不受此许可证覆盖；它是 Epic Games 的二进制工具，
需按 [`UnrealPak.NOTICE.txt`](UnrealPak.NOTICE.txt) 自行获取并遵守 Unreal EULA。
