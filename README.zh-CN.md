[English](README.md) | **简体中文**

# discord-tools

个人 Discord / X 相关工具合集（Windows 11 为主）。每个子目录是一个独立工具，依赖、配置互不干扰。

> 更详细的功能说明见各子目录自带的 README（`discord-channel-monitor/README.zh-CN.md`、`discord-read-info/README.zh-CN.md`、`tweetcord/docs/README_zh.md`）。

## 目录结构

```text
discord-tools/
├── discord-channel-monitor/   # 桌面端频道监听与通知（PyQt6）
│   ├── app_entry.py           #   启动入口
│   ├── run.bat                #   双击启动（使用本目录 .venv）
│   ├── requirements.txt
│   ├── config.example.json    #   配置示例（真实配置不在仓库内）
│   ├── assets/ tools/ tests/ skills/
│   └── .venv/                 #   独立虚拟环境（已 gitignore）
├── discord-read-info/         # Discord 读取 / 导出 / 整理 CLI
│   ├── cli.py                 #   主入口（fetch / search / export-* ...）
│   ├── discord_api.py         #   REST + CDP 取 token
│   ├── forum_export.py  history_export.py  bundle_export.py
│   ├── curate_export.py drive_import.py    fetch_linked_docs.py
│   ├── channels.example.yaml  #   别名配置示例
│   ├── tests/
│   └── exported_*/            #   导出数据（已 gitignore）
├── tweetcord/                 # X(Twitter) 推文 → Discord 频道转发 bot
│   ├── bot.py                 #   启动入口
│   ├── cogs/ core/ src/ configs/ locales/ test/ docs/
│   ├── configs.example.yml  compose.yml  Dockerfile
│   └── .env  configs.yml  *.tw_session  data/   # 本地状态（已 gitignore）
├── .gitignore
├── README.md
└── README.zh-CN.md            # 简体中文说明（与 README.md 英文版对应）
```

| 子目录 | 定位 |
| --- | --- |
| `discord-channel-monitor/` | Windows 悬浮窗，多服务器 / 多成员监听，收藏频道置顶（Current entry / TRIM / STOP OUT）、桌面弹窗、逐行提示音、Bark 手机推送、本地历史。 |
| `discord-read-info/` | 通过 REST API 读取频道历史、搜索、下载图片、删除自己的消息；并含论坛 / 按日期范围导出、整理打包、上传 Google Drive 的脚本。 |
| `tweetcord/` | 监控 X 账号推文并转发到 Discord 频道（基于上游 Tweetcord，加了按频道关键词过滤 `/customize keywords` 与 X 限流 `retry_after` 退避）。 |

---

## 1. discord-channel-monitor

**环境**：Windows 11，Python 3.11+。依赖见 `requirements.txt`（PyQt6、websockets、python-socks、requests、exchange-calendars、tzdata，Pillow 仅 `tools/crop_icons.py` 用）。该目录有**独立** `.venv`。

**创建环境**

```powershell
cd D:\codes\discord-tools\discord-channel-monitor
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**启动**

```powershell
.\run.bat                                   # 或
.\.venv\Scripts\pythonw.exe app_entry.py    # 无控制台窗口
```

桌面快捷方式 `Discord Monitor.lnk`（仓库不跟踪 `*.lnk`）：目标 `...\discord-channel-monitor\.venv\Scripts\pythonw.exe`，参数 `app_entry.py`，起始位置与图标分别为本目录和 `assets\app_icon.ico`。目录移动后需重建，命令见 `discord-channel-monitor/README.zh-CN.md`。重复启动只会唤起已运行的实例。

**配置与数据位置（均在用户目录，不在仓库内）**

| 内容 | 位置 |
| --- | --- |
| 设置（含 token、Bark Key） | `~/.dennis_tape_monitor_config.json` |
| 消息历史、头像 / 图片 / 名称缓存、自定义提示音、日志 | `~/.local/state/dennis-tape-monitor/` |
| token 缓存、请求预算 | `~/.local/state/discord-cli/` |

首次启动后在窗口右上角「设置」填写 Token 与要监听的服务器 / 成员。Bark 也可用环境变量 `BARK_DEVICE_KEY` / `BARK_SERVER`。

**测试**

```powershell
$env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q tests
```

---

## 2. discord-read-info

**环境**：Python 3。第三方依赖：`websockets`、`pyyaml`；仅 `drive_import.py` 额外需要 `google-api-python-client`、`google-auth-oauthlib`。目录内没有 `requirements.txt` 和 `.venv`，可自建 venv 或暂时共用 `discord-channel-monitor/.venv`（已含 websockets，缺 pyyaml 时需另装）。

**取 token**：用 `setup` 启动带远程调试端口的 Chrome 并登录 discord.com，之后 CLI 通过 CDP 读取 token（默认端点 `http://127.0.0.1:9222`，可用环境变量 `DISCORD_CDP_ENDPOINT` 改）。

**配置与数据位置**

| 内容 | 位置 |
| --- | --- |
| 别名（guild / channel / author） | `~/.config/discord-cli/channels.yaml`（模板 `channels.example.yaml`，可用 `DISCORD_CLI_CONFIG` 指定） |
| token 缓存、Chrome profile | `~/.local/state/discord-cli/` |
| 导出结果 | 默认当前目录下 `exported_forum/`、`exported_history_*/` 等（`exported_*/` 已 gitignore） |
| `config.json` | 仅技能元数据（name / description / examples），不含密钥，可入库 |

**CLI 命令**（`python cli.py <命令> -h` 查看参数）

```powershell
cd D:\codes\discord-tools\discord-read-info
python cli.py setup                                  # 启动 Chrome 并打开 discord.com
python cli.py status                                 # 检查 CDP 连通
python cli.py channels                               # 列出已配置别名
python cli.py fetch <channel_id> --days 3 --out out.json
python cli.py search ...                             # 服务器范围搜索
python cli.py images <channel_id> ...                # 下载图片附件
python cli.py delete <channel_id> ...                # 删除自己发的消息（谨慎）
python cli.py export-forum <论坛频道> --out exported_forum [--no-attachments] [--max-threads N]
python cli.py export-history --guild-id ID --from-date 2026-12-01 --to-date 2026-12-11 [--channel-id ID ...] [--author-id ID] [--out DIR]
python cli.py export-range  ...                      # 与 export-history 等价
```

**导出 / 整理脚本**（均为独立脚本，可重复运行）

| 脚本 | 作用 |
| --- | --- |
| `forum_export.py` | 导出论坛频道（type 15）所有帖子与附件；遇 429 自动等待重试，重跑会跳过已下载附件。 |
| `history_export.py` | 导出美东日期范围内整个 guild 或指定频道 / 帖子的消息与附件，生成 `history_manifest.json`、`summary.md`、`attachments/`。 |
| `bundle_export.py <export_dir>` | 把 `export-history` 目录整理成可分析的包：图片目录、文件与链接清单、按频道 / 主题汇总。 |
| `curate_export.py <export_dir>` | 在 `<export_dir>/curated_analysis/` 下按关键词规则筛选整理（只读原始导出）。 |
| `fetch_linked_docs.py <export_dir>` | 保存 curated_analysis 里列出的 Google Docs / Gemini 分享页（仅公开访问）。 |
| `drive_import.py` | 把论坛导出上传到 Google Drive（需 `credentials.json`，状态存 `.drive_import_state.json`）。 |

**测试**：`python -m pytest -q tests`（需 pytest）。

---

## 3. tweetcord

**环境**：Python + Discord bot。依赖见 `requirements.txt`（discord.py 2.7.1、tweety-ns 2.5.3、python-dotenv、pyyaml、aiosqlite）。**目录内未内置 `.venv`**，运行前需自行创建：

```powershell
cd D:\codes\discord-tools\tweetcord
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**配置与数据位置（均已 gitignore）**

| 文件 | 内容 |
| --- | --- |
| `.env` | `BOT_TOKEN`（Discord bot）、`TWITTER_TOKEN`、`DATA_PATH` |
| `configs.yml` | 运行参数，模板 `configs.example.yml`；`configs/configs.generated.yml` 由程序生成 |
| `acc1.tw_session` | X 登录会话 |
| `data/tracked_accounts.db` | 已追踪账号的 SQLite 数据库 |
| `console.log` | 运行日志 |

**启动**

```powershell
.\.venv\Scripts\python.exe bot.py
# 或 Docker：docker compose up -d   （见 compose.yml，挂载 ./data 与 ./configs.yml）
```

**Discord 斜杠命令**（需管理员权限）：`/add notifier`、`/remove notifier`、`/customize settings`、`/customize keywords`（按频道关键词过滤），`/customize translation`、`/list users`、`/sync`。更多见 `tweetcord/docs/`。

**测试**：`pip install -r requirements-dev.txt` 后在 `tweetcord/` 下运行 `pytest`。

---

## 隐私与安全

以下均为**本地敏感状态**，已被 `.gitignore` 忽略，**严禁提交到 GitHub**：

- `.env`、`.env.*`（Bot token、X token）
- `*.tw_session`（X 登录会话）
- `configs.yml`、`configs.generated.yml`
- `*.db`、`*.sqlite`（如 `tracked_accounts.db`）
- `token*.json`、`credentials.json`、`client_secret*.json`、`*service-account*.json`、`.drive_import_state.json*`
- `*.key`、`*.pem`
- `exported_*/`（导出的聊天记录与附件，含他人隐私）
- `.venv/`、`__pycache__/`、`.pytest_cache/`、`*.log`、`*.lnk`
- 用户目录里的 `~/.dennis_tape_monitor_config.json`、`~/.local/state/...`、`~/.config/discord-cli/`（本就在仓库之外）

提交前自检：

```powershell
git status --short --ignored
git diff --cached --name-only
```

> [!WARNING]
> `discord-channel-monitor` 和 `discord-read-info` 使用你自己的 Discord **用户 token**，自动化用户账号可能违反 Discord 服务条款，风险自负。token 等同密码，不要截图、粘贴或分享。
