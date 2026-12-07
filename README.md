# Unreal MOD Pak Tool（虚幻引擎 MOD 打包工具）

这个包是我使用workbuddy Hy4AI生成的，进行了数月的调整和使用实践，如有任何需求，自行任意修改，只希望不要用于商业发布，其它再无所求。

## 【来自AI的交接内容】

### 1. 这个工具做什么

这是一个面向 UE4 / UE5 游戏 MOD 的本地打包工具，主流程是：

**扫描 MOD → 局部烘焙 → 打包 pak → 安装到游戏目录**

它不是一个通用游戏启动器，也不负责从零制作 MOD。它解决的是「已经有工程和资产，如何稳定地烤出来、打成 pak、装进游戏」这一段流程。

主要能力：

- 扫描工程 `Content\Mods` 下的 MOD 列表；
- 只烘焙勾选的 MOD，避免整工程重烤；
- 分别打包 / 合并包两种模式；
- 一键「烘焙 + 打包」，以及「打包并安装测试」；
- 高级模式支持自定义 Content 目录或资产路径；
- 一键复制或剪切 pak 到游戏 `Content\Paks\LogicMods`；
- 检查 pak 版本，拦截废包和空包；
- 检测源资产比产物更新时自动重烤，避免装进旧 MOD。

### 2. 压缩包怎么用

Windows 免安装版：

1. 解压压缩包；
2. 进入 `PakTool` 目录；
3. 双击 `PakTool.exe`；
4. 首次运行时填写三个路径：
   - 扫描地址：UE 工程根目录；
   - 引擎路径：UE 引擎根目录；
   - 游戏 MOD 目录：通常是游戏 `Content\Paks\LogicMods`。
5. 勾选 MOD，点「一键打包」或「打包安装测试」。

压缩包内已经带有 Python 运行时、PyQt6 和 UE4 版 `UnrealPak.exe`，正常不需要再安装 Python 或依赖。

### 3. 压缩包里有什么

- `PakTool.exe`：程序入口，双击启动；
- `_internal\`：Python 运行时、PyQt6、Qt 插件和依赖；
- `UnrealPak.exe`：UE4 时代版本，用于产出 pak version 3；
- `UEMODPakTool\config\settings.example.ini`：配置模板；
- `UEMODPakTool\app\`：程序逻辑，源码仓库中也有一份；
- `output\`：默认打包产物目录；
- `runtime\`：日志和临时文件目录。

首次运行会生成 `config`、`runtime`、`output`。这些目录都在 `UEMODPakTool` 旁边，不会写到系统目录，也不会写进临时解压目录。

### 4. 关键设计决策

- **路径唯一来源**：`app\paths.py` 是目录布局的唯一来源。EXE 版本启动时会注入 `PAKTOOL_ROOT`，确保配置和输出都落在 exe 旁边。
- **默认项目名 ASCII 化**：新配置默认项目叫 `Default`，默认产物目录是 `output\Default`。用户输入中文项目名时，注册表可保留显示名，但落盘目录会清洗成 ASCII，避免跨语言系统打不开中文路径。
- ** pak 版本强校验**：只接受 version 3。UE5 引擎自带的 `UnrealPak.exe` 产 version 11，游戏加载不了，不要混用。
- **局部烘焙优先**：默认只烤目标目录，避免误触整工程重烤；高级模式也有烘焙范围保护。
- **过期检测**：如果源资产 mtime 比产物新，会先自动重烤；重烤失败就停止，不用旧产物继续打包。
- **写操作护栏**：`app\boundary.py` 是写网关，限制可写范围，避免误删或误写到工程外。

### 5. 源码结构

仓库源码主体在 `UEMODPakTool\app\`：

- `Main.py`：主窗口和主要交互；
- `advanced.py`：高级模式、打包配置、烘焙与打包编排；
- `paths.py`：目录布局；
- `settings.py`：配置读写；
- `texts.py`：界面文案；
- `cooker.py`：局部烘焙；
- `packer.py`：pak 打包；
- `installer.py`：安装到游戏目录；
- `boundary.py`：路径与写操作护栏；
- `projects.py`：多项目配置和输出目录；
- `mod_scanner.py`：MOD 扫描；
- `pathutil.py`：路径容错。

源码仓库本身不包含 `UnrealPak.exe` 和 Python 运行时；EXE 发布包里才带这些运行依赖。

### 6. 已知边界

- 这个工具不制作 MOD 内容，只处理工程里的现成资产。
- 如果机器上有旧配置，旧项目名仍可能沿用旧目录；全新配置一定会用英文 `Default`。
- `UnrealPak.exe` 属于 Epic Games，使用与再分发受 Unreal Engine EULA 约束；详见 `UEMODPakTool\UnrealPak.NOTICE.txt`。
- 源码自有部分使用 Unlicense，详见仓库根目录 `LICENSE`。
- 作者原话中的「不要用于商业发布」是作者个人请求；法律许可范围请以 `LICENSE` 和第三方组件说明为准。

### 7. 出问题先看哪里

- 程序崩溃日志：`UEMODPakTool\runtime\logs\crash-*.log`；
- 烘焙日志：`UEMODPakTool\runtime\logs\`；
- pak 打不出来：先确认 `UnrealPak.exe` 是 UE4 版，不是 UE5 自带那份；
- 装进去没生效：确认游戏 MOD 目录是 `Content\Paks\LogicMods`，并确认 pak 文件名没有撞上游戏原始 pak 命名；
- 打包安装测试装到旧内容：检查源资产时间、烘焙日志，以及过期检测是否触发了重烤。
