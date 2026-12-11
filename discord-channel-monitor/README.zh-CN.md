[English](README.md) | [简体中文](README.zh-CN.md)

# Discord Channel Monitor（Windows 版）

一个运行在 **Windows 11** 上的轻量级 Discord 实时悬浮监控工具：小窗浮在桌面边上，适合盯盘、追踪多个服务器里指定成员的发言，以及期权带单频道。

![平台](https://img.shields.io/badge/Windows-11-0078D4) ![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)

---

## 核心功能亮点

### 1. 多服务器 & 多成员监控
- 在设置里填写「服务器 ID + 成员」，监控行数可以动态增减（默认 8 组）。
- 每位成员自动分配专属的卡片颜色，一眼分清是谁在说话。
- 卡片直接显示真实的**服务器名、服务器小图标、频道名、成员头像**，时间统一为**美东时间（ET）**。
- 消息会一直保留在面板里（重启后也能恢复），直到你手动点「清空」。
- **成员 ID 自动变名字**：连接成功或保存设置时，会在后台（按限流节奏）查询还不认识的纯数字 User ID：先查服务器成员资料（含服务器昵称），查不到再查用户资料，结果缓存到本地。顶部「成员」下拉框随即显示真实名字和 18px 圆形头像——成员还没发言也能看到。

### 2. ⭐ Favorite 置顶带单频道
- 主面板顶部有独立的置顶区，点 `+` 就能快速添加频道，也可以在设置里一次配置多行（默认 5 行，最多 15 行）。
- **两级折叠**：
  - 标题栏上的全局开关 `折叠 | 3个 | 全部`：只看标题 / 只看前 3 个频道 / 全部频道。
  - 每个频道卡片自己的开关 `折叠 / 3条 / 全部`：控制显示几条消息。
  - 两个开关的选择都会被记住。
- **本地识别开单（不需要任何 AI API）**：用正则自动识别入场消息，并在卡片顶部置顶为 `📌 当前开单`。普通文字和 Discord Embed 卡片都能识别，例如：
  - `Lotto 715P @ 50`
  - `BTO $QQQ 720p`
  - `IWM 266p`
  - `$SPX 7430c @ 2.4`
- **信号高亮**：`TRIM`（减仓，琥珀色）和 `STOP OUT`（止损，玫红色）会高亮显示；止损后置顶开单会标记「已触发 Stop Out」。

### 3. 图片缩略图与大图预览
- 监控到的 K 线图、截图会在后台自动下载并缓存。
- 卡片里直接显示缩略图；点击弹出大图，支持滚轮缩放。

### 4. 活跃 / 休眠时段与悬浮提醒
- 可以自定义活跃时段（如美东 `08:00–17:00`）。
- **休眠时段**：不断开连接，新消息静默记录到主面板，不打扰你。
- **活跃时段**：弹出独立的新消息悬浮窗；停留时长可选 1 / 3 / 5 / 15 分钟、自定义，或者常驻（只有点 × 才关闭）。

### 5. 新消息声音提醒
- 实时新消息会播放一声柔和、短促的仿微信风格「双音水滴」提示音（`assets/sounds/notify_wechat.wav`，由 `tools/generate_notify_sound.py` 在本地合成）。
- 启动时加载的历史消息**不会响**；内置 1.5 秒冷却，同一时间连发多条只响一次。
- 默认在休眠时段自动静音（可以单独关闭）。
- 设置里可以：开关声音提醒、开关休眠静音、调节音量（默认 70%）并点 **试听**，以及选择本地 `.wav` 作为提示音（**恢复默认** 换回内置音效）。

### 6. 贴边小窗与已读管理
- 顶部左上角和贴边小窗会显示**当前登录账号的 Discord 头像与昵称**；断开连接时显示红点和 `Discord Monitor`。
- 贴边小窗带微信风格的**红色未读数字徽章**（超过 99 显示 `99+`）。
- 顶部按钮：
  - **一键已读**：只清零未读数，不删除任何消息。
  - **清空**：清空当前消息流。
  - **最小化**：缩小到任务栏。
  - **完全退出**：断开连接并结束程序。

### 7. Windows 11 液态玻璃 UI & 个性化
- 原生 DWM 毛玻璃，背景实时模糊。
- 深色 / 浅色一键切换，全局同步。
- 6 套主题色。
- 可上传本地图片作为自定义背景，并调节遮罩透明度。
- 8 款可选应用图标，同时作用于任务栏、窗口和桌面快捷方式。
- 主窗口和设置弹窗都支持 8 个方向拖拽缩放，大小会被记住。

### 8. 中 / 英 / 法 三语实时切换
- 顶部按钮栏（深浅色按钮左侧）有一个语言按钮，显示当前语言 `中` / `EN` / `FR`。
- 点击后弹出小菜单，可选 `中文`、`English`、`Français`，当前语言带勾选标记。
- 切换后主窗口、新消息悬浮窗、设置弹窗、贴边小窗和图片预览**立即**换成对应语言，无需重启；选择会保存到配置（`language`）。
- 设置里也能切换语言；点「取消」会恢复原来的语言。
- Discord 成员发的原始消息内容始终保持原文，不会被翻译。

---

## 快速开始

### 环境要求
- Windows 11
- Python 3.11 或更新版本（[python.org](https://www.python.org/downloads/) 下载，安装时勾选 *Add Python to PATH*）

### 安装依赖
在项目文件夹里打开 PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 启动
- 双击 **`run.bat`**；或者
- 使用桌面快捷方式 **Discord Monitor**，按快捷键 **`Ctrl + Alt + D`** 也能启动。

**创建桌面快捷方式（只需一次）**：在项目文件夹的 PowerShell 里运行下面的命令。它会在桌面生成「Discord Monitor」快捷方式，并绑定 `Ctrl + Alt + D`；之后在设置里换应用图标时，快捷方式图标也会跟着变。

```powershell
$s = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\Discord Monitor.lnk")
$s.TargetPath = "$PWD\.venv\Scripts\pythonw.exe"; $s.Arguments = "app_entry.py"
$s.WorkingDirectory = "$PWD"; $s.IconLocation = "$PWD\assets\app_icon.ico,0"; $s.Hotkey = "CTRL+ALT+D"; $s.Save()
```

第一次启动后点右上角 ⚙ **设置**，填写 Token 和要监控的服务器 / 成员，保存即可开始监听。

### 如何获取 Token 和各种 ID

**开启开发者模式**：Discord → 用户设置 → 高级 → 打开「开发者模式」。之后右键就能「复制 ID」：

| 需要的内容 | 获取方法 |
| --- | --- |
| Server ID（服务器 ID） | 右键左侧服务器图标 → 复制服务器 ID |
| Channel ID（频道 ID） | 右键频道名 → 复制频道 ID |
| User ID（成员 ID） | 右键成员头像或名字 → 复制用户 ID（也可以直接填用户名） |

**获取 Discord User Token**（在浏览器打开 discord.com 并登录）：
1. 按 `F12` 打开开发者工具，切到 **Network（网络）** 标签。
2. 在 Discord 里随便点一个频道，让页面发出请求。
3. 在请求列表里点一个发往 `discord.com/api` 的请求，在 **Request Headers** 里找到 `authorization`，它的值就是 Token。

### 运行测试（可选）

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe app_entry.py --smoke-test
```

---

## 注意事项与隐私安全

- **Token 等同于你的账号密码**：
  - 千万不要发给任何人，也不要截图或上传到网上。
  - 怀疑泄露时，立即修改 Discord 密码，旧 Token 会随之失效。
- 拿到 Token 后**可以直接关掉浏览器网页**，不影响监听；但**不要点「退出登录」**，否则 Token 会失效，需要重新获取。
- **数据只保存在你自己的电脑上，不会上传到任何地方**：
  - 配置文件：`~/.dennis_tape_monitor_config.json`
  - 历史消息、头像和图片缓存：`~/.local/state/dennis-tape-monitor/`
- 本工具只读取消息，不会替你发送任何内容。使用 User Token 属于自动化行为，请自行评估 Discord 服务条款带来的风险。
