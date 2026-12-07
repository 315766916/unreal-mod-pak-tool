#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
界面文案中心

所有面向用户显示的文字都放在这里，代码里不再零散地写死中文字符串。
这样要改说法 / 做多语言，只动这一个文件即可。

★ 覆盖机制：
  settings.ini 里的 [Texts] 段可以按 key 覆盖这里任何一条，例如：

      [Texts]
      btn.pack = 开始打包

  没写进去的 key 就用下面的默认值。也就是说 settings.ini 是可选的，
  删掉它程序照常能跑（这也是它不被上传到 GitHub 的前提）。

★ 占位符：
  值里可以带 {name} 这样的占位符，用 get(key, name=...) 填充。
  占位符填不上时保留原样，不会抛异常。

★ 示例路径：
  提示文字里需要举例的地方，统一用 <...> 这种占位写法，
  不写任何真实路径 —— 避免把个人目录结构泄露到公开仓库里。
"""

# ---------------------------------------------------------------------------
# 默认文案
# ---------------------------------------------------------------------------

TEXTS = {
    # ---------------- 窗口 / 标签 ----------------
    "app.title": "MOD批量打包工具",
    "label.project": "目标工程名:",
    "label.engine": "引擎路径:",
    # 注意：这里指"游戏里装 MOD 的目录"，不是本工具自己的安装位置
    "label.install": "游戏MOD目录:",
    "label.scan": "扫描地址:",
    "label.uepath": "ue项目路径:",
    # 顶部项目栏
    "label.project_bar": "项目:",

    # ---------------- 必填项 / 按钮门控（2026-12-07 截图反馈）----------------
    "ui.required.hint": "带红色 * 的是必填项；信息不全时相关按钮会灰色锁定，填齐后自动解锁。",
    "ui.locked.missing": "信息不全，暂时不能点：\n缺少 {fields}",
    "ui.locked.busy": "正在执行打包 / 烘焙任务，结束后自动解锁。",
    "ui.locked.scanning": "正在扫描 MOD 列表，结束后自动解锁。",
    "group.actions": "操作",
    "tip.validate_ue": "校验「ue项目路径」是不是一个有效的 UE 工程（能找到 .uproject 和 Content）。",
    "tip.refresh_mods": "重新扫描「ue项目路径」下的 Mods 目录，刷新左边的 MOD 列表。",

    # ---------------- 按钮 ----------------
    "btn.browse": "浏览",
    "btn.validate": "验证UE项目路径",
    "btn.refresh": "更新MOD列表",
    "btn.reload": "刷新",
    "btn.cancel": "取消",
    "btn.select_all": "全选",
    "btn.invert": "反选",
    "btn.cleantemp": "清理临时文件",
    "btn.merge": "合并包",
    "btn.cook": "局部烘焙",
    "btn.pack": "仅打包",
    # 普通模式 / 高级模式共用的「一键打包」：烘焙 + 打包 一条龙
    "btn.oneclick": "一键打包",
    "btn.pipeline": "打包安装测试",
    "btn.install_panel": "安装面板",
    "btn.add_project": "＋ 添加",
    "btn.del_project": "－ 删除",

    # ---------------- 悬停提示 ----------------
    "tip.project": (
        "目标游戏工程名：也就是你要把 MOD 打进的那款游戏的工程名，\n"
        "它决定 pak 包内部的顶层目录名。\n"
        "pak 内的路径形如：../../../<工程名>/Content/Mods/<MOD名>/...\n"
        "这个名字必须和目标游戏完全一致，填错的话 pak 挂不上，\n"
        "MOD 在游戏里会完全不生效（文件打进去了但游戏找不到）。\n"
        "怎么看：打开游戏安装目录，形如 ...\\<工程名>\\Content\\Paks，\n"
        "里面那个和 Content 同级的文件夹名就是工程名。\n"
        "改了会被记住，下次打开还在。"
    ),
    "tip.engine": (
        "UE 引擎安装目录，局部烘焙要用它里面的 UnrealEditor-Cmd.exe。\n"
        "填下面任意一种都能认（不用精确到哪一层）：\n"
        "  · 引擎根目录      <盘符>:\\...\\UE_5.4\n"
        "  · 引擎根目录(带\\) <盘符>:\\...\\UE_5.4\\\n"
        "  · Binaries\\Win64  <盘符>:\\...\\UE_5.4\\Engine\\Binaries\\Win64\n"
        "  · 直接到 exe      <盘符>:\\...\\Engine\\Binaries\\Win64\\UnrealEditor-Cmd.exe\n"
        "大小写、正斜杠/反斜杠、末尾多余的分隔符、复制来的引号，都无所谓。\n\n"
        "注意：这个引擎路径只给「局部烘焙」用。打包用的是 UE4 版 UnrealPak.exe，\n"
        "不能用引擎自带的那份（它会打出游戏读不了的 pak）。\n"
        "改了会被记住，下次打开还在。"
    ),
    "label.launch_cmd": "启动命令:",
    "ph.launch_cmd": (
        "整行 cmd，例如 steam://rungameid/2642680 -fileopenlog\n"
        "或 D:\\游戏\\HalfSwordUE5-Win64-Shipping.exe -windowed"
    ),
    "tip.launch_cmd": (
        "一整行命令，「启动」按钮和「打包安装测试」最后一步都执行它。\n"
        "支持 exe 全路径带参数，也支持 steam:// 这类协议链接。\n"
        "例：steam://rungameid/2642680 -fileopenlog\n"
        "留空则只打包安装、不启动游戏。改了会被记住。"
    ),
    "btn.install_only": "一键安装",
    "tip.install_only": (
        "只安装、不打包、不启动：把【勾选的 MOD / 打包配置】对应的 pak\n"
        "装进游戏 MOD 目录，没勾选的一律不装。\n"
        "普通模式装到「游戏MOD目录」；高级模式按每条配置填的「安装位置」。\n"
        "pak 名要和 MOD / 配置名一致（打包时的名字）。"
    ),
    "btn.launch": "启动",
    "tip.launch": (
        "只执行上面那一行「启动命令」，不打包也不安装。\n"
        "启动命令留空时什么都不做。"
    ),
    "tip.pipeline": (
        "一条龙：打包 → 把刚打出的 pak 装进游戏 → 启动游戏。\n"
        "普通模式装到上面的「游戏MOD目录」；\n"
        "高级模式每个打包配置可以单独指定安装位置。\n"
        "任何一步失败都会停在这里，不会拿旧产物凑数。"
    ),
    "tip.install": (
        "游戏的 MOD 目录，一键安装会把 pak 放进这里。\n"
        "形如：...\\<工程名>\\Content\\Paks\\LogicMods\n"
        "怎么看：游戏安装目录下找到 Content\\Paks，里面放 MOD 的那个文件夹就是。\n\n"
        "注意：这是游戏那边的目录，不是本工具的，本工具无需安装。\n"
        "改了会被记住，下次打开还在。"
    ),
    "tip.scan": (
        "UE 工程路径，填下面任意一种都能认（不用精确到哪一层）：\n"
        "  · 工程根目录      <工程目录>\n"
        "  · Content 目录    <工程目录>\\Content\n"
        "  · Mods 目录       <工程目录>\\Content\\Mods\n"
        "  · 已烘焙目录      <工程目录>\\Saved\\Cooked\\Windows\\...\\Content\\Mods\n"
        "  · .uproject 文件  <工程目录>\\<工程名>.uproject\n"
        "大小写、正斜杠/反斜杠、末尾多余的分隔符、复制来的引号，都无所谓。\n"
        "输完点一下别处会自动帮你补全成规范路径。\n\n"
        "它只用来列出 MOD 名单；真正的打包源是已烘焙(Cooked)的 Mods 目录，\n"
        "由程序自动定位，不用填（那个目录烘焙时会被引擎删掉重建）。"
    ),
    "tip.merge": (
        "勾选：所有选中的 MOD 合并打包进同一个 pak 文件；\n"
        "不勾选：每个 MOD 分别打包成各自的 pak 文件。\n"
        "两种情况下 pak 内的目录结构一致：../../../<工程名>/Content/Mods/<MOD名>/\n"
        "★ 合并包名请在下方输入框填写，填一次就一直保留，打包时不再弹窗问名字。"
    ),
    "tip.cook": (
        "只烘焙勾选的 MOD，不碰其他内容（走 -cooksinglepackage -Map= -iterate）。\n"
        "烘焙完成后，右边的「仅打包」就能直接用这些产物。\n\n"
        "注意：烘焙前请先保存工程，引擎读的是磁盘上的资源。"
    ),
    "tip.oneclick": (
        "一键完成：先局部烘焙勾选的 MOD，烤完自动接着打包成 pak。\n"
        "等价于依次点「局部烘焙」和「仅打包」，只是不用点两次。\n\n"
        "烘焙没成功就不会继续打包（避免把旧产物打进 pak，"
        "打出来的包看着正常、进游戏却不生效）。"
    ),
    "tip.install_panel": (
        "打开安装面板：勾选 pak，装进上面的「安装目录」。\n"
        "可以选择复制（保留源文件，默认）或剪切（源文件被移走）。\n"
        "已存在的同名文件会直接覆盖，安装前会列出被覆盖的文件让你确认一次。"
    ),

    # ---------------- 输入框占位提示 ----------------
    "ph.project": "目标游戏工程名",
    "ph.engine": "UE 引擎目录（填到哪层都行）",
    "ph.install": "游戏 MOD 目录，例如 ...\\Content\\Paks\\LogicMods",
    "ph.scan": "UE 工程路径（填到哪层都行）",

    # ---------------- 合并包命名（R16：界面可配置并保留，不再弹窗） ----------------
    "merge.title": "合并包",
    "merge.prompt": "合并后的 PAK 文件名（不含扩展名）：",
    "merge.cancelled": "已取消合并打包",
    "ph.merged_name": "合并包名（默认 MergedMods，不含 .pak）",
    "tip.merged_name": (
        "合并包的文件名，不含 .pak 扩展名。\n"
        "在这里改一次就一直保留，之后点「仅打包 / 一键打包」不会再弹窗问名字。\n"
        "留空则使用 MergedMods；如果名字撞上游戏原始 pak 规则仍会提示改名。"
    ),
    "pack.merge_name": "合并包文件名: {name}（来自界面配置，不再弹窗）",

    # ---------------- pak 命名保护 ----------------
    "namecheck.title": "pak 名称有风险",
    "namecheck.text": (
        "「{name}」和游戏原始 pak 的命名规则一样。\n\n"
        "安装时它会覆盖游戏自带的文件，可能导致游戏损坏。"
    ),
    "namecheck.rename_hint": "建议换一个名字，比如 MOD_{name}",
    "namecheck.norename_hint": (
        "这个 MOD 文件夹本身就叫这个名字。\n"
        "要彻底避免风险，请先在 UE 工程里把 MOD 文件夹改名。"
    ),
    "namecheck.btn_rename": "重命名",
    "namecheck.btn_force": "仍然打包",
    "namecheck.btn_cancel": "取消",
    "namecheck.rename_title": "重命名 pak",
    "namecheck.rename_prompt": "新的 PAK 文件名（不含扩展名）：",
    "namecheck.renamed": "pak 已重命名: {old} -> {new}",
    "namecheck.forced": "警告：用户坚持使用风险命名 {name}",
    "namecheck.cancelled": "已取消打包",

    # ---------------- 路径解析 ----------------
    "path.empty": "路径为空，请填写 UE 工程目录",
    "path.notexist": "路径不存在：{path}",
    "path.invalid_title": "路径无效",
    "path.invalid_log": "路径无效: {reason}",
    "path.no_cooked": (
        "没能找到已烘焙(Cooked)的 Mods 目录。\n"
        "请填写 UE 工程目录，\n"
        "并确认已经在引擎里执行过烘焙(Cook)。"
    ),
    "path.fallback_reason": (
        "从你填的路径里没能找到已烘焙(Cooked)的 Mods 目录，\n"
        "已回退到默认打包源：\n{path}"
    ),
    "path.fallback_title": "注意：未能定位烘焙目录",
    "path.fallback_ask": (
        "如果这不是你要的工程，请先取消，填写正确的 UE 工程目录，\n"
        "并确认已在引擎里烘焙(Cook)过。\n\n"
        "仍要继续打包吗？"
    ),
    "path.fallback_used": "警告：使用兜底打包源 {path}",
    "path.autofix": "已自动补全路径：{old}  ->  {new}",
    "path.engine_empty": "引擎路径为空，请填写 UE 引擎目录",
    "path.engine_invalid_title": "引擎路径无效",
    "path.engine_invalid_log": "引擎路径无效: {reason}",
    "path.engine_notexist": "引擎路径不存在：\n{path}",
    "path.engine_nocmd": (
        "在这个路径附近没找到 UnrealEditor-Cmd.exe：\n{path}\n\n"
        "请填写 UE 引擎目录。"
    ),
    "path.engine_noexe": "找到了引擎目录，但里面没有 UnrealEditor-Cmd.exe：\n{path}",
    "path.engine_notrecognised": "这不是一个可识别的引擎程序：\n{path}",

    # ---------------- 通用 ----------------
    "msg.tip": "提示",
    "msg.warning": "警告",
    "msg.error": "错误",
    "msg.success": "成功",
    "msg.ok_save": "确定",
    "btn.close_short": "关闭",

    # ---------------- 打包安装测试（一条龙） ----------------
    "pipeline.start": "打包安装测试：开始（打包 → 安装 → 启动游戏）",
    "pipeline.cook_skip": "打包安装测试：跳过烘焙，直接打包已烘焙产物",
    "pipeline.pack_done": "打包成功，准备安装 {count} 个 pak",
    "pipeline.pack_failed": "打包失败/被取消，已跳过安装和启动（不会装旧产物）",
    "pipeline.no_pak": "没有可安装的 pak，已跳过安装和启动",
    "pipeline.install_title": "安装到游戏",
    "pipeline.install_into": "安装到: {path}",
    "pipeline.install_ok": "已安装: {name}",
    "pipeline.install_skip_version": "跳过（pak 版本不是 {expect}）: {name}",
    "pipeline.install_skip_name": "跳过（pak 名有撞车风险）: {name}",
    "pipeline.install_fail": "安装失败: {name} - {error}",
    "pipeline.install_summary": "安装完成：成功 {ok} 个，跳过 {skip} 个，失败 {fail} 个",
    "pipeline.install_none": "没有任何 pak 装进游戏，已跳过启动",
    "pipeline.no_exe": "没配置启动命令，安装完成，未启动游戏",
    "pipeline.launch": "启动游戏: {cmd}",
    "pipeline.launch_fail": "启动游戏失败: {error}",
    "pipeline.done": "打包安装测试全部完成",
    # 打包安装测试：点击后只弹这一个汇总确认框，确认后一路跑到底、自动关进度窗
    "pipeline.confirm_title": "打包安装测试 · 确认",
    "pipeline.confirm": (
        "即将依次执行：打包 → 安装 → 启动游戏。\n"
        "本次会用到下面的内容，确认后直接开始，中途不再逐项弹窗。\n\n"
        "{body}\n"
        "确认开始吗？"
    ),
    "pipeline.confirm_mode": "模式：{mode}",
    "pipeline.confirm_targets": "打包对象（{count} 个）：{mods}",
    "pipeline.confirm_merged": "合并为 1 个 pak：{name}",
    "pipeline.confirm_project": "目标工程名：{project}",
    "pipeline.confirm_install": "安装目录：{dirs}",
    "pipeline.confirm_overwrite": "其中将覆盖 {overwrite} 个同名文件（旧文件已自动备份，可回滚）。",
    "pipeline.confirm_readonly": "只读目标 {readonly} 个，会跳过并提示。",
    "pipeline.confirm_launch": "完成后启动：{cmd}",
    "pipeline.confirm_nolaunch": "启动命令为空，只打包安装、不启动游戏。",
    "pipeline.confirm_chunk0": "注意：配置 {name} 命中 chunk0 命名，将覆盖游戏原 pak。",
    "pipeline.confirm_cancelled": "已取消打包安装测试。",

    # ---- 一键安装 / 启动（独立按钮）----
    "install_only.start": "一键安装：只装勾选的 MOD / 配置对应的 pak",
    "install_only.no_pak": "没有可安装的 pak（勾选的 MOD / 配置还没打包），先点「仅打包」或「一键打包」",
    "install_only.none_selected": "没有勾选任何 MOD / 打包配置，一键安装已取消",
    "install_only.missing": "这些已勾选项还没打出 pak，已跳过: {mods}",
    "install_only.stale": "这些 pak 不是本次会话产物（可能是旧包），已跳过: {mods}。请先重新打包再安装。",
    "install_only.no_dir": "没填「游戏MOD目录」，无法安装",
    "install_only.found": "找到 {count} 个 pak，开始安装",
    "install_only.done": "一键安装完成",
    "launch.no_cmd": "「启动命令」是空的，什么都不做",
    "launch.cmd": "执行启动命令: {cmd}",
    "launch.fail": "启动失败: {error}",
    "launch.done": "启动命令已执行",
    "pipeline.cfg_no_install_dir": (
        "配置「{name}」没填自动安装位置，已跳过它的 pak 安装。\n"
        "请在「编辑打包配置」里填上「安装位置」。"
    ),
    "pipeline.adv_install_dir_hint": (
        "这个配置打包后要自动装到哪个目录（打包安装测试用）。\n"
        "形如：...\\<工程名>\\Content\\Paks\\LogicMods\n"
        "留空则这条配置在「打包安装测试」里不自动安装。"
    ),

    # ===================================================================
    # 高级模式
    # ===================================================================

    # ---------------- 按钮 / 悬停 ----------------
    "btn.advanced": "高级模式",
    "btn.simple": "普通模式",
    "btn.add_cfg": "添加打包配置",
    "btn.edit_cfg": "编辑",
    "btn.del_cfg": "删除",
    "tip.advanced": (
        "切换到高级模式：左边的 MOD 列表换成「打包配置」列表。\n\n"
        "打包配置里可以指定 Content 下任意目录或任意资产，\n"
        "点「一键打包」会自动先局部烘焙它们，再打成一个 pak。\n\n"
        "pak 内的路径保持资产在 Content 下的原始相对结构：\n"
        "    /Game/UI/UI_Atta.uasset -> ../../../<工程名>/Content/UI/UI_Atta.uasset\n"
        "包名只决定输出的文件名，不参与包内路径 —— \n"
        "资产之间的引用是按原路径存的，重挂目录会导致加载失败。"
    ),
    "tip.add_cfg": (
        "新建一个打包配置：填包名 + 若干目录/资产（换行隔开），\n"
        "保存后会出现在左边的列表里，可以随时勾选打包。"
    ),

    # ---------------- 添加 / 编辑对话框 ----------------
    "adv.add_title": "新建打包配置",
    "adv.edit_title": "编辑打包配置",
    "adv.group_name": "包名",
    "adv.group_name_hint": (
        "只作为输出的 pak 文件名，不影响 pak 内的目录结构。\n"
        "包内路径始终按资产在 Content 下的原始相对位置存放。"
    ),
    "adv.name_label": "包名:",
    "adv.name_ph": "例如 MyUIPatch",
    "adv.name_tip": "输出的 pak 就叫这个名字（不含 .pak）。不能包含 \\ / : * ? \" < > |",
    "adv.group_items": "要打进这个 pak 的内容（每行一个，目录或资产都行）",
    "adv.items_comment_hint": (
        "★ # 注释：这一行第一个 # 开始，后面整段都当注释、忽略掉。\n"
        "   · 行首写 #  = 这一行暂时不打包（内容保留，删掉 # 就恢复）\n"
        "   · 行尾写 #  = 只当备注，# 前面的路径照常打包\n"
        "   例：#UI/UI_Cards.uasset   ←跳过    |    "
        "UI/UI_WIN.uasset  #暂时不要   ←照常打包"
    ),
    "adv.items_ph": (
        "每行一个，可以是目录也可以是单个资产。例如：\n"
        "UI\n"
        "Mods/AnimationModule\n"
        "/Game/UI/UI_Attention_NoGore1\n"
        "<工程名>\\Content\\UI\\UI_Attention_NoGore1.uasset\n"
        "# 行首=暂时跳过；# 放在行尾=备注，照常打包"
    ),
    "adv.items_tip": (
        "三种写法都认：\n"
        "  · 磁盘路径   <工程>\\Content\\UI\\xxx.uasset\n"
        "  · UE 包路径  /Game/UI/xxx\n"
        "  · Content 相对路径  UI\\xxx\n"
        "资产要连它的 .uexp / .ubulk 一起处理，写不写扩展名都可以。\n"
        "同一个配置里，父目录会覆盖它下面的子项（不会重复打包）。\n"
        "# 注释：第一个 # 起当注释忽略——行首=暂时不打包，行尾=备注不影响打包。"
    ),
    "adv.note_label": "备注:",
    "adv.install_dir_label": "安装位置:",
    "adv.install_dir_ph": "留空 = 打包安装测试时不自动安装",
    "adv.install_dir_browse": "选择自动安装位置（游戏 MOD 目录）",
    "adv.btn_pick_asset": "选资产…（可多选）",
    "adv.btn_pick_dir": "选目录…（可多选）",
    "adv.pick_asset_title": "选择要打进 pak 的资产（可多选）",
    "adv.pick_dir_title": "选择要打进 pak 的目录（可 Ctrl/Shift 多选）",

    # ---------------- 输入校验 ----------------
    "adv.err_empty_line": "空行（已忽略）",
    "adv.err_no_name": "请先填包名。",
    "adv.err_no_items": "至少要有一样东西：一个目录或一个资产。",
    "adv.err_name_exists": "已经有一个叫「{name}」的配置了，换一个名字吧。",
    "adv.err_name_invalid": (
        "包名「{name}」里有 Windows 文件名不允许的字符。\n\n"
        "要用「{fixed}」吗？"
    ),
    "adv.err_outside": (
        "不在这个工程的 Content 目录下：\n{raw}\n\n"
        "高级模式只能打包工程 Content 里的东西。"
    ),
    "adv.err_content_root": (
        "不能是整个 Content 根目录：{raw}\n\n"
        "那等于把整个工程都烤一遍，请填更具体的子目录或资产。"
    ),
    "adv.err_engine_asset": "引擎自带资产（/Engine/...）不能打进 MOD：{raw}",
    "adv.err_dotdot": "路径里不允许有 .. 段（会越出 Content 范围）：{rel}",
    "adv.err_install_rel": "「安装位置」必须填写绝对路径（如 K:\\Games\\...\\LogicMods）：{path}",
    "adv.err_install_notdir": "「安装位置」不是已存在的目录：{path}",
    "adv.err_install_out": "「安装位置」不像游戏安装目录，已拒绝：{path}\n{error}",
    "pack.err_merged_name": "合并包名不能包含路径分隔符（/ 或 \\），已取消：{name}",
    "pipeline.err_merged_name": "合并包名「{name}」包含路径分隔符（/ 或 \\），请先在输入框里改正再开始。",
    "adv.err_not_asset": "{rel}：这不是 UE 资产文件（只认 uasset/uexp/ubulk/ufont）。",
    "adv.err_not_found": "{rel}：在工程 Content 下找不到。",
    "adv.parse_fail_title": "有内容没认出来",
    "adv.parse_fail": "有 {count} 行填得不对，请改好再保存：",
    "adv.err_more": "  … 还有 {count} 行",
    "adv.absorbed": (
        "有 {count} 项被它们的父目录覆盖了，已经自动去掉（避免重复）："
    ),

    # ---------------- 列表 ----------------
    "adv.list_empty": "还没有打包配置，点下面的「添加打包配置」新建一个。",
    "adv.list_tip": (
        "打包配置列表。勾选一个或多个，点右边的「仅打包」会：\n"
        "  1. 自动局部烘焙这些配置里指定的目录和资产\n"
        "  2. 每个配置打成一个 pak\n"
        "pak 输出到程序目录，产出的包可以直接用「安装面板」装进游戏。"
    ),
    "adv.profile_item": "{name}    （{count} 项）",
    "adv.profile_item_note": "{name}    （{count} 项）  {note}",
    "adv.del_confirm_title": "删除配置",
    "adv.del_confirm": "确定要删除打包配置「{name}」吗？\n\n只删配置文件，不动你工程里的内容。",
    "adv.saved": "配置已保存：{path}",
    "adv.load_fail": "读取打包配置失败：{error}",
    "adv.select_one_to_edit": "先勾选一个配置再点编辑。",
    "adv.select_one_to_delete": "先勾选要删除的配置。",
    "adv.mode_switched": "已切换到{mode}",

    # 高级模式下右侧两个按钮的说法会跟着变
    "adv.btn_cook_only": "仅烘焙",
    "adv.tip_cook_only": (
        "只烘焙勾选的打包配置里指定的目录和资产，不打包。\n"
        "（-cooksinglepackage -Map= + -iterate；资产烤不出来会自动降级为烤整个目录）"
    ),
    "adv.btn_pack": "一键打包",
    "adv.tip_pack": (
        "一键完成：局部烘焙勾选配置里的目录和资产 → 每个配置打成一个 pak。\n"
        "资产会先尝试精确烘焙（-map=），烤不出来或卡住时\n"
        "自动降级为烤它所在的整个目录。\n\n"
        "★ 高级模式不做 pak 命名检查 —— 因为这种包本来就可能要用\n"
        "  和游戏原件一样的名字去替换它。"
    ),
    "adv.btn_pack_only": "仅打包",
    "adv.tip_pack_only": (
        "优先直接用已烘焙产物打包；有项目还没烤过，会自动从 Content 补烤再打。\n"
        "（不会再因为『没烤过』直接报错。想强制整批重烤请用「一键打包」。）"
    ),
    "adv.skip_cook": "已烘焙产物齐全：跳过烘焙，直接打包",
    "adv.autocook": "有 {count} 项还没烘焙，自动从 Content 补烤后再打包…",
    "adv.stale_cook": (
        "检测到 {count} 项的源文件比已烘焙产物新（产物已过期），"
        "自动重烤后再打包…"
    ),

    # ---------------- 流程日志 ----------------
    "adv.dialog_title": "高级模式：烘焙 + 打包（{count} 个配置）",
    "adv.status_preparing": "准备中",
    "adv.status_cooking": "正在烘焙（{stage}）",
    "adv.status_cooked": "烘焙完成",
    "adv.status_done": "完成",
    "adv.status_fail": "未成功",
    "adv.status_prefix": "状态",
    "adv.status_cancelling": "正在取消",
    "adv.packing": "打包 {i}/{total}: {name}",

    "adv.start": "高级模式启动，选中 {count} 个打包配置",
    "adv.project_file": "工程文件: {path}",
    "adv.content_dir": "工程 Content: {path}",
    "adv.cooked_root": "已烘焙产物: {path}",
    "adv.summary": "合计 {dirs} 个目录 + {assets} 个资产（去重后）",
    "adv.absorbed_log": "以下 {count} 项被父目录覆盖，已忽略：",
    "adv.no_items": "这些配置里没有任何项目，先编辑添加内容。",

    "adv.cook_stage": "烘焙第 {stage} 遍",
    "adv.cook_done_reason": "引擎调用结束（{msg}）",
    "adv.cook_scope": "本次烘焙范围：{count} 个目录",
    "adv.scope_limit": "全量烘焙兜底：本次最多允许烤 {limit} 个包，超了立刻中止",
    "adv.cook_aborted": "烘焙已被提前中止（超时或超范围），不会再拿半成品去打包。",
    "adv.rebake_force": (
        "  ↻ 第一遍增量烘焙漏烤了 {count} 项（UE 的 -iterate 会信任自己保存的 cook "
        "状态、状态说已烤过就跳过，哪怕磁盘上那个文件其实没产出）。\n"
        "     现在对本次选定的目录做【局部重置】（只删这些目录的 cooked 产物 + 删平台 "
        "cook 状态清单），然后仍带 -iterate 重烤它们——范围只限你选的目录，"
        "绝不触发引擎清空整平台缓存，其它 MOD 的产物原封不动。"
    ),
    "adv.err_no_cookdir": "没有可烘焙的目录也没有 -Map= 包，已中止 —— 否则引擎会把整个工程烤一遍。",
    "adv.nothing_to_cook": "没有需要烘焙的内容，已中止。",
    "adv.precise_maps": "精确烘焙：{n} 张地图走 -map=",
    "adv.precise_dirs": "精确烘焙：{n} 个普通资产不支持 -map=，改为烤它们所在的 {dirs} 个目录",
    "adv.precise_missing": "精确烘焙（-map=）没烤出 {count} 项，准备降级为烤整个目录：",
    "adv.degrade": "降级：把 {count} 项资产改为烤它们所在的 {dirs} 个目录",
    "adv.degrade_root": (
        "    ⚠ {rel} 就在 Content 根目录下，\n"
        "      降级等于把整个 Content 烤一遍，太重了 —— 跳过它，\n"
        "      请手动把它所在的子目录加进配置。"
    ),
    "adv.cook_missing": "有 {count} 项始终没烤出来：",
    "adv.cook_fail": "这些项目没烤出来：{items}\n\n看上面的引擎输出找原因。",
    "adv.cook_ok": "✅ 所有项目都烤出来了，开始打包…",
    "adv.cooked_only_done": "烘焙完成（未执行打包）。",

    "adv.pack_start": "打包「{name}」（{count} 项）…",
    "adv.pack_ok": "✅ {name} 完成 -> {file}（{size}）",
    "adv.pack_fail": "❌ {name} 打包失败：{error}",
    "adv.all_done": (
        "全部完成：成功 {ok} 个，失败 {fail} 个（共 {total} 个配置）\n"
        "所有产物都是 version {version}，可以直接安装。"
    ),
    "adv.cancelled": "已取消",
    "adv.cancel_log": "用户取消操作",
    "adv.done_title": "完成",
    "adv.fail_title": "未成功",
    "adv.confirm_close_title": "确认关闭",
    "adv.confirm_close": (
        "流程还在进行中，确定要关闭吗？\n"
        "（引擎进程会继续在后台跑完）"
    ),

    # ---------------- 主流程提示 ----------------
    "adv.none_selected": "请先勾选至少一个打包配置。",
    "adv.no_cooked_root": (
        "没能找到已烘焙(Cooked)的 Content 目录。\n\n"
        "请先填好 UE 工程路径，并确认已经烘焙过一次；\n"
        "或者直接点「一键打包」，它会先自动烘焙。"
    ),
    "adv.no_content_dir": (
        "没能定位到工程的 Content 目录。\n\n"
        "请先把「扫描地址」指向 UE 工程。"
    ),
    "adv.no_engine": "局部烘焙需要引擎，请先填写引擎路径。",

    # ---------------- 列表操作 ----------------
    "select_all.done": "已全选所有MOD",
    "invert.done": "已反选所有MOD",

    # ---------------- 打包流程 ----------------
    "pack.no_list": "错误：MOD列表控件未初始化",
    "pack.none_selected": "请至少选择一个MOD！",
    "pack.none_selected_log": "错误：未选择任何MOD，请先勾选需要打包的MOD",
    "pack.start": "开始打包，选中 {count} 个MOD: {mods}",
    "pack.scan_dir": "扫描地址: {path}",
    "pack.target": "目标工程名: {project} | 打包源(已烘焙): {source}",
    "pack.merge_mode": "合并包模式：{count} 个MOD -> {name}.pak",
    "pack.merge_path": "pak 内路径: ../../../{project}/Content/Mods/<各MOD名>/",
    "pack.split_mode": "分别打包模式：每个MOD一个 pak",
    "pack.split_path": "pak 内路径: ../../../{project}/Content/Mods/<MOD名>/",
    "pack.autocook": (
        "检测到 {mods} 还没烘焙 —— 先从 Content 烤一遍，烤完自动继续打包…"
    ),
    "pack.autocook_fail": (
        "补烤后这些项目仍没出现在已烘焙产物里，已停止打包：\n  {mods}\n"
        "请检查引擎日志 / 引擎路径，或在引擎里手动烘焙后再试。"
    ),
    "pack.stale_cook": (
        "检测到这些 MOD 的源文件比已烘焙产物新（打包会拿到旧内容）：\n  {mods}\n"
        "先重新烘焙，烤完自动继续打包…"
    ),
    "pack.stale_cook_fail": (
        "重烤后这些 MOD 的产物仍比源文件旧（引擎增量烘焙跳过了更新）：\n  {mods}\n"
        "为避免打进旧内容已停止打包。请在引擎里手动重烤这些 MOD 后再试。"
    ),

    # ---------------- 烘焙流程 ----------------
    "cook.none_selected": "请先勾选要烘焙的MOD！",
    "cook.no_uproject_title": "找不到工程文件",
    "cook.mods_missing_title": "MOD 目录不存在",
    "cook.no_uproject": (
        "在这个工程目录下没找到 .uproject 文件：\n{path}\n\n"
        "烘焙需要它，请检查 UE 工程路径是否填对。"
    ),
    "cook.mods_missing": (
        "这些 MOD 在工程 Content\\Mods 下找不到：\n{mods}\n\n"
        "请先在 UE 工程里创建它们，或点「更新MOD列表」刷新。"
    ),
    "cook.start": "开始局部烘焙，{count} 个MOD: {mods}",
    "cook.project_file": "工程文件: {path}",
    "cook.target": "烘焙目标: {path}",

    # ---------------- 一键打包（烘焙 → 打包） ----------------
    "oneclick.start": "一键打包：先烘焙 {count} 个MOD，烤完自动打包",
    "oneclick.cook_done": "一键打包：烘焙完成，接着打包…",
    "oneclick.cook_fail": "一键打包：烘焙没成功，已跳过打包（避免把旧产物打进 pak）",
    "oneclick.cook_cancel": "一键打包：烘焙被取消，已跳过打包",
    "oneclick.cook_no_output": (
        "烘焙结束但磁盘上没找到产物，已跳过打包。\n"
        "请检查引擎路径是否正确、看引擎日志有没有报错。"
    ),

    # ---------------- 安装面板 ----------------
    "install.title": "安装面板",
    "install.src_label": "来源目录:",
    "install.src_tip": "列出这个目录里的 .pak。默认就是打包器产出的目录。",
    "install.list_tip": "勾选要安装的 pak。带 ⚠ 的是版本不对的包，装了游戏也读不了。",
    "install.dst_label": "安装目录:",
    "install.dst_tip": "游戏的 MOD 目录，形如 ...\\<工程名>\\Content\\Paks\\LogicMods",
    "install.group_src": "可安装的 pak",
    "install.group_mode": "方式",
    "install.mode_copy": "复制（保留源文件）",
    "install.mode_move": "剪切（源文件会被移走）",
    "install.copy_tip": "把 pak 复制一份到安装目录，PakTool2 里的原文件还在。",
    "install.move_tip": "把 pak 移动过去，PakTool2 里的原文件会消失。",
    "install.log_label": "日志:",
    "install.btn_install": "安装",
    "install.btn_close": "关闭",
    "install.browse_src": "选择 pak 所在目录",
    "install.browse_dst": "选择安装目录（游戏的 Paks 目录）",
    "install.browse_engine": "选择 UE 引擎目录",
    "install.autodetect": "自动识别安装目录: {path}",
    "install.none_selected": "请先勾选要安装的 pak",
    "install.no_dst": "请先设置安装目录",
    "install.cancelled": "已取消安装",
    "install.no_dir_title": "未设置安装目录",
    "install.no_dir": (
        "请先在上方「安装目录」里填游戏的 MOD 目录，\n"
        "形如 ...\\<工程名>\\Content\\Paks\\LogicMods"
    ),
    "install.overwrite_title": "确认安装",
    "install.overwrite_ask": "准备{action} {count} 个 pak 到：\n{path}",
    "install.overwrite_warn": (
        "⚠ 其中有 {count} 个会覆盖已存在的文件：\n{list}"
    ),
    "install.overwrite_more": "  … 还有 {count} 个",
    "install.overwrite_continue": "继续吗？",
    "install.ok": "✓ {action} {name}",
    "install.fail": "✗ 失败 {name}: {error}",
    "install.done": "安装完成：成功 {ok} 个，失败 {fail} 个",
    "install.done_title": "完成",
    "install.done_msg": "{action}完成\n\n成功 {ok} 个，失败 {fail} 个\n目标：{path}",
    "install.action_copy": "复制",
    "install.action_move": "剪切",
    "install.invalid_src": "来源目录无效: {path}",
    "install.read_fail": "读取目录失败: {error}",
    "install.found": "来源目录: {path} —— 找到 {count} 个 pak",
    "install.dir_missing_title": "目录不存在",
    "install.dir_missing": "安装目录不存在：\n{path}\n\n要创建它吗？",
    "install.created": "已创建目录: {path}",
    "install.create_fail_title": "错误",
    "install.create_fail": "创建目录失败：\n{error}",
    "install.dst_set": "安装目录: {path}",
    "install.bad_version": "  v{ver} ⚠版本不对，装了也读不了",
    "install.unknown_version": "  ??? 读不出版本，可能不是有效 pak",

    # ---------------- 临时目录清理 ----------------
    "temp.start": "开始清理临时目录: {path}",
    "temp.cleaning_title": "清理中",
    "temp.not_exist": "临时目录不存在，无需清理:\n{path}",
    "temp.not_exist_log": "临时目录不存在: {path}",
    "temp.confirm_title": "确认清理",
    "temp.confirm": (
        "此操作将永久删除临时目录及其所有内容：\n{path}\n\n是否继续？"),
    "temp.cancelled": "用户取消了清理操作",
    "temp.progress": "正在清理临时文件...",
    "temp.done_log": "成功清理临时目录: {path}",
    "temp.done_title": "完成",
    "temp.done": "临时目录已清理完毕:\n{path}",
    "temp.fail": "清理临时目录失败: {error}",

    # ---------------- MOD 扫描 ----------------
    "scan.start": "扫描MOD",
    "scan.empty": "路径不能为空",
    "scan.hint": "请点击'更新MOD列表'按钮加载MOD",
    "scan.scan_dir_log": "扫描目录(MOD列表): {path}",
    "scan.valid_detail": (
        "扫描目录（列出MOD）：\n{scan}\n\n"
        "打包源（已烘焙）：\n{source}"),
    "scan.dir_log": "扫描目录: {path}",
    "scan.source_log": "打包源(已烘焙): {path}",
    "scan.scanning_btn": "扫描中...",
    "scan.scanning_item": "正在扫描MOD文件夹，请稍候...",
    "scan.no_mods": "未找到任何MOD文件夹",
    "scan.found": "找到 {count} 个MOD",
    "scan.dir_not_exist": "路径不存在:\n{path}",
    "scan.valid": "路径有效:\n{path}",

    # ---------------- 其他 ----------------
    "app.started": "Mod 打包工具已启动",
    "install.dir_selected": "已选择安装目录: {path}",
    "engine.picked": "已选择引擎路径: {path}",
    "engine.autofix": "引擎路径已补全：{old}  ->  {new}",
    "path.picked": "已选择路径: {path}",
    "msg.valid_title": "路径有效",
    "scan.error_title": "扫描错误",
    "scan.error": "扫描MOD时出错:\n{error}",
    "scan.error_log": "扫描错误: {error}",
    "pack.src_missing": "源路径不存在：\n{path}",
    "pack.exe_missing": "UnrealPak.exe 不存在：\n{path}",
    "pack.launching": "启动打包进度窗口...",
    "pack.dlg_fail_title": "错误",
    "pack.dlg_fail": "无法启动进度窗口：{error}",
    "pack.dlg_fail_log": "启动进度窗口失败：{error}",
    "pack.cancelled_fallback": "用户取消：打包源为兜底路径",
    "settings.saved": "设置已保存到 {path}",
    "settings.save_fail": "保存设置失败: {error}",
    "unrealpak.warn_fallback": (
        "警告：未找到 UE4 版 UnrealPak.exe，改用引擎自带版本。"),
    "unrealpak.warn_version": (
        "      引擎版产出 pak 为 version 11 格式，游戏可能加载失败！"),

    # ---------------- 多项目 ----------------
    "tip.project_bar": (
        "当前操作的 MOD 项目。切换会载入该项目独立的配置与产物目录；\n"
        "「＋ 添加」新建一个完全独立的项目，「－ 删除」移除当前项目。"),
    "tip.add_project": "新建一个完全独立的 MOD 项目（自有配置、打包预设、产物目录）。",
    "tip.del_project": "删除当前项目。删除前会询问是否连该项目的打包产物一起删除。",
    "project.add_title": "新建项目",
    "project.add_prompt": "输入新项目名称（将作为其独立配置 / 产物目录名）：",
    "project.add_empty": "项目名称不能为空。",
    "project.add_exists": "已存在同名项目：「{name}」。",
    "project.add_ok": "已新建项目「{name}」，并已切换到它。",
    "project.del_title": "删除项目",
    "project.del_text": (
        "确定要删除当前项目「{name}」吗？\n"
        "其独立配置与打包预设将被移除，此操作不可撤销。"),
    "project.del_last": "至少保留一个项目，不能全部删除。",
    "project.del_output_checkbox": "同时删除该项目的打包产物（output/{name}）",
    "project.del_ok": "已删除项目「{name}」。",
    "project.del_output_ok": "已删除项目「{name}」及其产物。",
    "project.switch": "已切换到项目「{name}」，配置与产物目录已更新。",
    "project.switch_same": "已在项目「{name}」，无需切换。",
    "project.switch_fail": "切换项目失败：{error}",

    # ---------------- 2026-12-07 决策落地新增 ----------------
    "label.pak_exe": "Pak引擎:",
    "tip.pak_exe": (
        "选择打包用的 UnrealPak.exe。\n"
        "  · 自动回退（默认）：优先 UE4 版，找不到才退到引擎自带\n"
        "  · UE4 专用：只用 UE4 版（约 6MB，产出 version 3）\n"
        "  · 引擎自带：产出 version 11，游戏加载不了，仅知情排障用\n"
        "  · 自定义：只用 unreal_pak_path 指定的那一份\n"
        "选错版本会被打包器的事后校验拦下，但会白跑一轮。"),
    "pak.mode_auto": "Pak 引擎：自动回退（UE4 优先，缺失才用引擎自带）",
    "pak.mode_ue4": "Pak 引擎：UE4 专用",
    "pak.mode_engine": "Pak 引擎：引擎自带（v11，知情使用）",
    "pak.mode_custom": "Pak 引擎：自定义路径",
    "pak.mode_invalid": "警告：pak_exe_mode 配置无效（{mode}），已按自动回退处理。",

    "btn.output": "打开输出目录",
    "tip.output": "打开当前项目的打包产物目录（output/<项目名>），查看刚打出的 pak。",
    "btn.rollback": "回滚窗口",
    "tip.rollback": (
        "打开回滚窗口：从 output/_rollback 的备份里勾选若干条，\n"
        "批量恢复到各自原来的位置（覆盖当前 pak）。"),
    "rollback.title": "回滚窗口",
    "rollback.empty": "还没有可回滚的备份（安装覆盖同名 pak 时会自动备份）。",
    "rollback.hint": (
        "下面是安装时被覆盖、已自动备份的旧 pak。勾选要恢复的条目后点「回滚选中项」，\n"
        "会把备份文件复制回它原来的位置（覆盖当前文件）；不勾不会动。"
    ),
    "rollback.select_all": "全选",
    "rollback.invert": "反选",
    "rollback.do": "回滚选中项",
    "rollback.cancel": "关闭",
    "rollback.col.name": "文件名",
    "rollback.col.batch": "备份批次",
    "rollback.col.target": "原位置（恢复到此处）",
    "rollback.col.size": "备份大小",
    "rollback.col.backup": "备份文件",
    "rollback.time": "备份时间",
    "rollback.none_checked": "没有勾选任何条目。",
    "rollback.ask": (
        "确定把勾选的 {count} 个 pak 恢复到各自原位置吗？\n"
        "当前位于原位置的文件会被备份覆盖。"),
    "rollback.done": "回滚成功 {ok} 个，失败 {fail} 个。\n{detail}",
    "rollback.partial_done": "已回滚 {ok} 个（回滚前已备份当前 pak，可再次回滚前进）。窗口保留剩余条目。",
    "rollback.fail": "回滚失败：{error}",
    "rollback.item_done": "已回滚：{target}",
    "rollback.item_fail": "失败：{name} - {error}",

    "btn.dryrun": "校验",
    "tip.dryrun": (
        "只校验这一行启动命令（解析参数、检查 exe / 协议），不真的启动游戏。\n"
        "steam:// 这类协议是正常启动方式，不算错误。"),
    "dryrun.ok": "启动命令校验通过：\n{detail}",
    "dryrun.fail": "启动命令校验失败：\n{detail}",
    "launch.ask": "即将执行启动命令：\n\n{cmd}\n\n确认执行吗？",
    "launch.user_cancel": "已取消启动。",

    "install.ask_title": "安装确认",
    "install.ask": (
        "即将安装 {count} 个 pak 到：\n{dirs}\n\n"
        "将覆盖 {overwrite} 个同名文件（旧文件已备份到 output/_rollback）。\n"
        "只读目标 {readonly} 个，会跳过并提示。\n\n确认安装吗？"),
    "install.partial_title": "安装未全部成功",
    "install.partial_ask": (
        "安装成功 {ok} 个，跳过 {skip} 个，失败 {fail} 个。\n\n"
        "仍然要启动游戏吗？失败项可能导致测试结果不可信。"),
    "install.readonly_skip": "跳过（目标是只读文件，未覆盖）：{path}",
    "install.readonly_summary": "只读目标跳过 {count} 个（未覆盖）。",
    "install.backup_fail_skip": "备份旧 pak 失败，为避免丢失已跳过: {name}",
    "install.compensate_ok": "安装失败，已从备份恢复旧 pak: {name}",
    "install.compensate_fail": "安装失败且恢复旧 pak 也失败: {name} - {error}",
    "install.boundary_deny": "安装目录未通过边界检查，已拒绝：\n{error}",

    "namecheck.chunk0": (
        "配置名「{name}」命中游戏原 pak 的 chunk0 命名。\n"
        "高级模式允许覆盖，但这一步需要你二次确认。\n\n确定继续吗？"),
    "namecheck.chunk0_cancel": "已取消：没有打包 chunk0 同名的 pak。",

    "settings.error": "配置读写异常：{error}",
    "settings.save_fail_alert": "配置保存失败（原文件已尽量保留 .bak）：\n{error}",
    "profile.delete_fail": "删除打包配置失败：{names}",
    "profile.delete_ok": "已删除打包配置：{names}",

    "adv.filter_ph": "搜索配置…",
    "mod.filter_ph": "搜索 MOD…",
    "mod.hint": "点「更新MOD列表」扫描工程 Content\\Mods；勾选要打包的 MOD。",
    "mod.scanning": "扫描中{spin}",
    "tip.mod_list": (
        "勾选要烘焙/打包的 MOD；勾选状态只在本次运行内保留。\n"
        "切到高级模式后，这里换成打包配置列表。"),
    "tip.scan": "指向 UE 工程目录或它的 Content / Mods 目录，点「更新MOD列表」重新扫描。",
    "tip.install": (
        "游戏 MOD 安装目录，通常是 ...\\<游戏>\\Content\\Paks\\LogicMods。\n"
        "只读文件会被跳过并提示，不会被改属性或覆盖。"),

    "adv.chunk0_hint": "高级模式允许覆盖同名 pak；命中 chunk0 时会单独二次确认。",
    "adv.hash_warning": (
        "第 {line} 行的 # 之后看起来像路径（{tail}）。\n"
        "按现有规则，第一个 # 起整段视为注释，这部分路径会被吞掉。\n"
        "如果确实是路径，请改名去掉 #；如果只是备注，可以忽略本提示。"),
}

# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------


# 纯净默认文案快照（切换项目时用来清掉上一个项目的 [Texts] 覆盖）
_DEFAULTS = dict(TEXTS)


def reset():
    """恢复到内置默认文案（切换项目时清掉上一个项目的 [Texts] 覆盖）"""
    TEXTS.clear()
    TEXTS.update(_DEFAULTS)


def get(key: str, **kwargs) -> str:
    """
    取一条文案，并用 kwargs 填充占位符。

    取不到就原样返回 key（这样一眼能看出漏配了哪条，不会静默显示空白）。
    """
    val = TEXTS.get(key, key)
    if kwargs:
        try:
            val = val.format(**kwargs)
        except Exception:
            # 占位符对不上就保留原文，别让界面崩掉
            pass
    return val


def override(mapping: dict):
    """用 settings.ini 的 [Texts] 段覆盖默认文案"""
    if not mapping:
        return
    for k, v in mapping.items():
        if v:
            TEXTS[k] = v


def keys() -> list:
    """所有可用 key（导出 ini 模板时用）"""
    return sorted(TEXTS.keys())
