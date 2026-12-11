[English](README.md) | **简体中文**

# discord-tools

自用的 Discord 小工具合集，每个工具放在独立的子文件夹里，并有各自的说明文档。

| 工具 | 说明 |
| --- | --- |
| [discord-channel-monitor](discord-channel-monitor/) | Windows 11 上的轻量级 Discord 实时悬浮监控窗（PyQt6，玻璃质感 UI）：跨多个服务器追踪指定成员发言，把带单信号频道（Current entry / TRIM / STOP OUT）作为 ⭐ 收藏置顶，支持桌面悬浮提醒、每行独立提示音和本地历史记录。文档：[English](discord-channel-monitor/README.md) / [中文](discord-channel-monitor/README.zh-CN.md)。 |
| [discord-read-info](discord-read-info/) | 兼容 Windows 的精简 Discord 读取命令行工具：通过 REST API 拉取频道历史、搜索服务器、下载图片、删除自己的消息。文档：[English](discord-read-info/README.md) / [中文](discord-read-info/README.zh-CN.md)。 |

各工具的安装与使用方法见对应子文件夹的 README。

## 使用风险与隐私提示

> [!WARNING]
> 两个工具都使用你自己的 Discord **用户 Token** 登录。用脚本自动操作用户账号可能违反 Discord 服务条款，账号有被限制或封禁的风险。请只用于你自己的账号，风险自负。

- **Token 和密码一样敏感**：不要发给任何人、不要截图、不要贴到 Issue 里。
- **绝不要提交到本仓库**：Discord Token、含 Token 的本地配置文件、SQLite 历史数据库、头像/图片缓存、日志、`.venv/`、带本机路径的 `.lnk` 快捷方式。`.gitignore` 已排除这些文件，但每次提交前仍请检查 `git status`。
- 工具只在本机运行，只与 Discord 通信，不会把你的消息或 Token 发送给任何第三方服务。
