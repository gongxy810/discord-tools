[English](README.md) | **简体中文**

# discord-tools

自用的 Discord 小工具合集，每个工具放在独立的子文件夹里，并有各自的说明文档。

| 工具 | 说明 |
| --- | --- |
| [discord-channel-monitor](discord-channel-monitor/) | Windows 11 上的轻量级 Discord 实时悬浮监控窗（PyQt6，玻璃质感 UI）：跨多个服务器追踪指定成员发言，把带单信号频道（Current entry / TRIM / STOP OUT）作为 ⭐ 收藏置顶，支持桌面悬浮提醒、每行独立提示音和本地历史记录。文档：[English](discord-channel-monitor/README.md) / [中文](discord-channel-monitor/README.zh-CN.md)。 |
| [discord-read-info](discord-read-info/) | 兼容 Windows 的精简 Discord 读取命令行工具：通过 REST API 拉取频道历史、搜索服务器、下载图片、删除自己的消息。文档：[English](discord-read-info/README.md) / [中文](discord-read-info/README.zh-CN.md)。 |

各工具的安装与使用方法见对应子文件夹的 README。

## 界面展示（discord-channel-monitor）

> 所有截图均使用虚构的演示数据：虚构服务器（*Northwind Options*、*Harbor Traders*）、频道（`#alpha-options`、`#spx-0dte-flow`、`#general-chat`、`#swing-ideas`）、成员（Alex、Maya、Sam、Jordan）、占位 ID 和示例合约，不含任何真实账号、Token 或交易记录。

**主面板与悬浮提示**（深色，中文界面；高亮边框与内发光跟随「设置 → 强调色」，换成其他强调色时会随之改变）

<img src="discord-channel-monitor/assets/screenshots/ui_panel_toasts_dark_zh.webp" alt="主面板与悬浮提示（深色）" width="860">

- **主面板（左）**：顶部工具栏（语言、声音、主题、置顶、清空、全部已读、设置），成员 / 服务器筛选，代码搜索框和「只看信号」，下面是 ⭐ 收藏区：每个信号频道把 **Current entry** 置顶，下方依次显示 **TRIM** / **STOP OUT** 更新，提及已还原为名字（`@Alerts`、`@Sam`）。再往下是普通消息流：作者、服务器 · 频道、美东时间，命中关键词的卡片带高亮边框。双击卡片复制合约（光标旁弹出「✓ 已复制」小徽章），右键打开菜单，点击频道或时间跳转到 Discord 原消息。
- **悬浮提示（右）**：收藏频道的弹窗固定在最上方、带**跟随主题强调色**的发光边框，直到手动关闭；STOP OUT 会让弹窗变灰并显示「已平仓 · 30 秒后收起」倒计时。普通弹窗在下方依次排列、互不重叠，默认 3 分钟后自动隐藏。每个弹窗都有 × 按钮，单击弹窗会展开主面板。

**设置面板**

<img src="discord-channel-monitor/assets/screenshots/ui_settings_dark_zh.webp" alt="设置面板" width="860">

- **左半**：Token（遮蔽显示）、语言、频道组、代码筛选、停靠边、活跃时段与**美东交易时段预设**、强信号 / 噪音关键词规则、普通弹窗停留时间和全局声音选项。
- **右半**：音量、默认提示音、主题外观，以及「服务器 + 成员监控」和「收藏（信号）频道」两块：「监控来源数量 / 收藏数量」与 **全部静音** / **重置** 同一行对齐，每行可单独选提示音（成员监控默认静音，收藏默认「默认（全局：…）」）。

更多说明见 [discord-channel-monitor/README.zh-CN.md](discord-channel-monitor/README.zh-CN.md)。

## 使用风险与隐私提示

> [!WARNING]
> 两个工具都使用你自己的 Discord **用户 Token** 登录。用脚本自动操作用户账号可能违反 Discord 服务条款，账号有被限制或封禁的风险。请只用于你自己的账号，风险自负。

- **Token 和密码一样敏感**：不要发给任何人、不要截图、不要贴到 Issue 里。
- **绝不要提交到本仓库**：Discord Token、含 Token 的本地配置文件、SQLite 历史数据库、头像/图片缓存、日志、`.venv/`、带本机路径的 `.lnk` 快捷方式。`.gitignore` 已排除这些文件，但每次提交前仍请检查 `git status`。
- 工具只在本机运行，只与 Discord 通信，不会把你的消息或 Token 发送给任何第三方服务。
