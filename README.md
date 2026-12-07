# 任务栏歌词 (lockmuto)

极简的 Windows 11 任务栏歌词工具：将 QQ音乐、网易云音乐、Spotify 等播放器当前播放的歌词，**直接嵌入**显示在 Win11 任务栏左侧的空白区域里。

![任务栏歌词预览](assets/preview.jpg)

- **自动适配主流音乐软件**：优先通过 Windows SMTC（系统媒体控制）读取 QQ音乐、Spotify 等播放器；对未开启 SMTC 的网易云音乐 3.x 客户端，自动通过解码本地 `cloudmusic.elog` 实时同步曲目与进度，并按歌曲 ID 精准拉取歌词。
- **自动跟随正在播放的软件**：同时开着多个播放器时，哪个在播放就自动切到哪个。
- **配置热刷新**：修改 `config.json` 并保存后约 1.5 秒自动生效（无需重启），也可以右键歌词 →「刷新配置」立即应用。
- 歌词来源依次尝试 QQ音乐 → 网易云 → LRCLIB，结果缓存到 `cache/`。
- 歌词窗口是任务栏（`Shell_TrayWnd`）的子窗口，背景逐像素透明：任务栏自动隐藏时它跟着隐藏，全屏时也不会挡画面。
- 换行时有上滑动画；超长的一句会随播放进度横向滚动；有翻译时显示为双行；跟随系统深色/浅色主题切换颜色。

## 下载与运行

### 方式一：直接下载 `.exe`（推荐，免 Python 环境）

前往 [Releases 页面](https://github.com/Rowanvvl/lockmuto/releases/latest) 下载 `TaskbarLyrics.exe`，放到任意文件夹后双击运行即可：

- 首次运行会在同级目录自动生成 `config.json`、`cache/` 和 `logs/`。
- 右键任务栏上的歌词即可设置「开机自启」、调整位置/偏移、打开或刷新配置、退出程序。

### 方式二：从源码运行

需要 **Windows 11** 和 **Python 3.10+**。克隆后在项目目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

然后双击 `start.bat` 启动，`stop.bat` 退出。

## 操作说明

| 操作 | 方法 |
| --- | --- |
| 启动 | 双击 `start.bat` |
| 退出 | 双击 `stop.bat`，或右键歌词 →「退出」 |
| 开机自启 | 双击 `autostart.bat`（再双击一次取消） |
| 调试运行 | `.venv\Scripts\python.exe main.py --debug` |

**鼠标操作**（鼠标要指在歌词文字上，透明区域会直接穿透到任务栏）：

- **右键**：打开菜单（播放/暂停、上一首/下一首、歌词提前/延后、显示翻译、加宽/变窄、左移/右移、重新搜索歌词、打开配置文件、刷新配置、开机自启、退出）
- **双击左键**：播放/暂停

## 配置 `config.json`

第一次运行时自动生成，保存修改后会自动热刷新（无需重启），也可以在右键菜单点「刷新配置」立即生效。

| 键 | 默认值 | 说明 |
| --- | --- | --- |
| `players` | `[]` | 留空 `[]` 表示自动匹配所有正在播放的音乐软件；也可填如 `["QQMusic", "cloudmusic"]` 只跟随指定播放器 |
| `x_offset` | `12` | 距任务栏左边缘的距离（逻辑像素）。开了「小组件」天气按钮的话，可以调到 `200` 左右 |
| `width` / `max_width` | `0.30` / `640` | 宽度：`width` ≤ 1 时表示占任务栏宽度的比例，> 1 时表示像素；`max_width` 是宽度上限 |
| `font` / `font_trans` | `msyhbd.ttc` / `msyh.ttc` | 主歌词 / 翻译的字体文件 |
| `font_size` | `0` | `0` 表示按任务栏高度自动计算 |
| `color` / `trans_color` | `auto` | 也可以填 `#RRGGBB` |
| `offset_ms` | `300` | 正数表示歌词提前显示 |
| `show_translation` | `true` | 有翻译时显示第二行 |
| `hide_when_paused` | `false` | 暂停时隐藏歌词 |
| `animation_ms` | `260` | 换行动画时长，`0` 表示关闭 |

## 常见问题

- **没有显示**：先在 QQ音乐里放一首歌，按键盘音量键看弹出的小窗里有没有歌名。如果没有，说明 QQ音乐没有上报 SMTC，可以更新 QQ音乐，或在 QQ音乐设置里打开系统媒体控制相关的开关。具体原因看 `logs/app.log`。
- **歌词对不上**：右键 →「重新搜索歌词」，或用「提前/延后」调整时间。
- **盖住了居中的图标**：右键 →「变窄」。
- **资源管理器重启后**：程序会自动重新挂载到任务栏，不用手动重启。

## 结构

```
main.py                    入口
taskbar_lyrics/
  app.py                   窗口创建、挂载到任务栏、刷新循环、菜单
  media.py                 SMTC + 网易云多源监听与自动切换
  netease.py               网易云 3.x 日志实时解码适配器
  lyrics.py                歌词搜索 / LRC 解析 / 缓存
  render.py                Pillow 渲染（透明背景、动画、滚动）
  win32.py                 ctypes Win32 API 声明
  config.py                配置
tests/                     pytest 单元测试
tools/                     调试脚本（probe_smtc / preview_render / fake_taskbar）
```
