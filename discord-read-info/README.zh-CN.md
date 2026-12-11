[English](README.md) | 简体中文

# discord-read-info — 精简版 Discord 读取命令行工具（兼容 Windows）

一个通过 Discord 官方 REST API 拉取和管理消息的小型命令行工具。不需要抓取网页 DOM，不依赖
opencli，也不需要 Discord 桌面版。登录凭证（token）只在第一次通过 Chrome 开发者协议（CDP）从
已登录的 discord.com 页面读取一次，之后缓存在本地，后续调用都是直接的 REST 请求。

本项目是 [Rouen007/discord_read_info](https://github.com/Rouen007/discord_read_info) 的
Windows 兼容分支，在 macOS 和 Linux 上同样可以运行。

## 命令

| 命令 | 作用 |
| --- | --- |
| `fetch <频道>` | 拉取频道历史消息（`--days N` / `--hours N`、`--author 名字`、`--out 路径`） |
| `search <服务器> "关键词"` | 在整个服务器内搜索消息（`--channel`、`--author-id`、`--days`、`--max`、`--out`） |
| `images <频道>` | 下载图片附件（`--out 目录`，`--all` 下载所有类型文件，`--from-json 路径`） |
| `delete <频道>` | 删除指定时间范围内**你自己**发的消息（`--dry-run`、`-y`、`--after`、`--before`、`--delay`） |
| `channels` | 列出 `channels.yaml` 里配置的别名 |
| `status` | 检查 CDP 端点（Chrome 调试端口）是否能连上 |

另外还有 `setup`：首次登录或刷新 token 时，打开一个专用的 Chrome 窗口。

`<频道>` 和 `<服务器>` 可以填 `channels.yaml` 里的别名，也可以直接填 Discord 的数字 ID。

## Windows 兼容说明

- **文件锁：** token 缓存的锁在 Linux/macOS 上用 `fcntl`，在 Windows 上用标准库 `msvcrt`。
  锁文件为空时会先写入 1 个字节；等待中的进程会一直重试直到拿到锁；退出时一定会释放锁。
  `msvcrt` 没有共享锁，所以在 Windows 上读取时也会加锁，但持有时间很短。
- **浏览器检测：** `setup` 会依次在 `%ProgramFiles%`、`%ProgramFiles(x86)%`、`%LOCALAPPDATA%`
  中查找 Chrome，找不到时使用 Microsoft Edge。只有安装路径特殊时才需要加 `--chrome`。
- **前台窗口：** Chrome 以普通可见窗口启动，启动它的终端关闭后窗口也会保留。
- **UTF-8：** 所有文件读写都使用 `encoding="utf-8"`。输出重定向到文件时也按 UTF-8 写入，
  所以在 GBK 系统上遇到表情符号或中文也不会报错。
- **路径：** POSIX 的 `chmod` 调用在 Windows 上会安全跳过。`images` 的默认输出目录使用
  `tempfile.gettempdir()`，不再是 `/tmp`。

## 安装（Windows PowerShell）

需要 Python 3.10 或更高版本。

```powershell
git clone https://github.com/gongxy810/discord-tools.git
cd discord-tools\discord-read-info

python -m pip install --user pyyaml websockets   # PyYAML 只在使用 YAML 别名时需要
python cli.py --help
```

在 macOS/Linux 上把 `python` 换成 `python3`；也可以把 `cli.py` 软链接到 PATH 中，命名为 `discord`。

## 配置别名

别名文件放在仓库**之外**：`%USERPROFILE%\.config\discord-cli\channels.yaml`。
如果想用别的文件，可以设置环境变量 `DISCORD_CLI_CONFIG`。

```powershell
New-Item -ItemType Directory -Force $HOME\.config\discord-cli
Copy-Item channels.example.yaml $HOME\.config\discord-cli\channels.yaml
notepad $HOME\.config\discord-cli\channels.yaml   # 填入你的服务器 / 频道 ID
python cli.py channels                            # 确认别名能被识别
```

## 首次登录（获取 token）

```powershell
python cli.py setup
```

这条命令会以 `--remote-debugging-port=9222` 启动 Chrome，并使用位于
`%USERPROFILE%\.local\state\discord-cli\chrome-profile` 的**专用配置目录**，不会影响你平时用的
浏览器。在这个窗口里登录一次 discord.com，然后随便运行一次 fetch 来获取 token：

```powershell
python cli.py fetch <频道别名> --hours 1
```

token 会缓存在 `%USERPROFILE%\.local\state\discord-cli\token.json`，之后可以关掉 Chrome。
token 过期时（REST 返回 401）缓存会自动清除，重新运行一次 `setup` 和 fetch 即可刷新。

如果窗口没有出现，运行 `python cli.py status`；`connected` 为 `false` 时重新运行 `setup`。

## 示例（Windows 路径）

```powershell
# 把某频道最近 2 天的消息保存为 JSON
python cli.py fetch general --days 2 --out D:\data\general.json

# 在某个服务器内搜索
python cli.py search my-guild "earnings" --days 7 --max 200 --out D:\data\search.json

# 下载图片（默认目录：%TEMP%\discord_images_<时间戳>）
python cli.py images general --hours 12 --out D:\data\images
python cli.py images --from-json D:\data\general.json --out D:\data\images

# 删除自己的消息：先预览，再删除
python cli.py delete general --hours 2 --dry-run
python cli.py delete general --after "2026-08-30 00:00:00" --before "2026-08-30 12:00:00" -y
```

`delete` 只会删除当前登录账号（`@me`）发送的消息。它必须带时间过滤条件或显式的 `--all`，
并且有限速（默认 0.5 秒，遇到 HTTP 429 会自动退避）。

如果想同时用另一个端口上的 Chrome 窗口：

```powershell
$env:DISCORD_CDP_ENDPOINT = "http://127.0.0.1:9223"; python cli.py fetch general --days 1
```

## 输出格式

`fetch` 和 `search` 返回统一格式的消息：

```jsonc
{
  "id": "...", "channel_id": "...", "timestamp": "2026-06-23T19:45:12.345000+00:00",
  "author": { "id": "...", "username": "...", "global_name": "..." },
  "content": "...",
  "attachments": [{ "filename": "...", "url": "...", "content_type": "image/png", "size": 123456 }],
  "embeds": [{ "title": "...", "description": "..." }],
  "referenced_message": { "author": "...", "content": "前 200 个字符..." }
}
```

机器人的消息可能只有 embed：`content` 为空，正文在 `embeds[].description` 里。
`images` 还会在输出目录中生成 `manifest.json`（包含 id、时间、内容、文件名和本地路径）。

## 文件位置

| 路径 | 是否在仓库中 | 用途 |
| --- | --- | --- |
| `cli.py`、`discord_api.py` | 是 | 命令行工具本身 |
| `channels.example.yaml` | 是 | 配置模板 |
| `config.json`、`SKILL.md`、`CLAUDE.md`、`AGENTS.md` | 是 | Agent/技能元数据和说明 |
| `%USERPROFILE%\.config\discord-cli\channels.yaml` | **否** | 你的私人别名配置 |
| `%USERPROFILE%\.local\state\discord-cli\token.json` | **否** | 缓存的登录 token |
| `%USERPROFILE%\.local\state\discord-cli\chrome-profile\` | **否** | `setup` 使用的 Chrome 配置目录 |

> ⚠️ 不要提交 token、`channels.yaml` 或真实的频道/服务器 ID。token 等同于你账号的完整权限。
> 用脚本操作个人账号可能违反 Discord 服务条款，请自行承担风险。
