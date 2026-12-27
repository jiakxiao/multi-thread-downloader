---
name: multi-thread-downloader
description: 用户要把视频、电影、剧集、音乐、图片、文档或任意网络文件下载到本机时使用。三层接力执行：Scrapling 侦察页面真实直链，yt-dlp 解析站点并并发抓 HLS/DASH 分片，aria2c 或内置分片多连接加速；支持断点续传、批量清单、限速、只取音频、内嵌字幕。
metadata:
  display_name: 多线程下载器
  display_description: 把网络上的视频、音乐、图片和文件多线程下载到本机，支持 1800+ 站点解析、分片并发、断点续传与批量下载。
---

# 多线程下载器

脚本入口：本 Skill 目录下的 `scripts/mtdl.py`。执行时用解析到的绝对路径，例如
`py "C:\...\skills\multi-thread-downloader\scripts\mtdl.py" <命令>`。
没有 Python 时，跳过脚本直接调用 `yt-dlp`，参数见下文的直调模板。

## 三层接力

| 层 | 工具 | 什么时候用 |
| --- | --- | --- |
| 侦察 | `mtdl links`（可选 Scrapling） | 页面里没有下载按钮、只有播放器；或需要渲染 / 过反爬才能看到真实地址 |
| 解析 | `mtdl` + yt-dlp | 视频站、剧集、音乐页、HLS/DASH 清单；自动选画质、并发抓分片 |
| 加速 | aria2c / 内置分片 | 直链大文件（zip、iso、mp4、图片包）；多连接、磁力、断点续传 |

## 标准流程

1. **自检**：`py <skill>/scripts/mtdl.py doctor`，确认 yt-dlp / aria2c / ffmpeg 状态。缺 yt-dlp 先装，缺 ffmpeg 只影响合并音轨和转 mp3。
2. **侦察**（地址不是明确直链时）：`mtdl links <页面地址> --json`，拿到真实 mp4 / m3u8 / 图片地址。
3. **下载**：`mtdl <地址> -d <保存目录> -n 16`。清单文件用 `-i list.txt`，多个直链用 `-j 4` 并发。
4. **交付**：报告保存路径、文件大小、耗时、引擎。失败项单独列出原因。

## 网页工作台

用户想**边下边看**、或要把内容投到手机 / 电视上时，优先起本地工作台而不是命令行：

```bash
py "<插件根>/app/server.py"                 # 插件根 = 本 Skill 目录往上两级
py "<插件根>/app/server.py" --port 8899     # 端口被占用时换一个
```

打开后是一张三栏工作台：

- 左：网址输入 + 「爬取」按钮 + 「要爬哪个？」关键词框 → 进度条 → 可折叠的文件目录（可改下载路径，配置存在 `~/.mtdl/web.json`）；文件树以下载目录为树顶文件夹直接展开，子文件夹与视频/音乐/小说文件逐层嵌套显示（打开页面即可看到文件在文件夹里）；「改路径」改路径（输入或快捷路径后应用）；每个文件行悬停出现 ✕，弹出「是否删除？」确认后 `POST /api/delete {path}` 彻底删除（`os.remove`，不进回收站）；文件树顶部显示上级目录链：此电脑 → 磁盘 → … → 下载目录（上级目录只展示，不带新建/删除按钮）；下载目录里的文件夹默认全部展开，单击逐层折叠/展开，工具栏「展开全部 / 收起全部」批量操作，文件行的 ◎ 展开上级并高亮定位（下载完成自动定位），工具栏「＋ 新建文件夹」或文件夹行 ＋ 调 `POST /api/mkdir {path,name}` 新建；文件夹行 ✕ 弹「是否删除文件夹？」确认后 `POST /api/delete {path,dir:true}` 递归删除（`shutil.rmtree`）
- 中：视频（Video.js）/ 音乐（APlayer）/ 小说（epub.js 或文本阅读器）三个窗口互斥，按文件类型自动切换
- 右：投屏——电视投屏（DLNA/UPnP 原生：`app/tvcast.py` 发现电视并 AVTransport 推流，手机页 `/m` 有「📺 投到电视」）、浏览器直投（Remote Playback）、Deskreen 局域网镜像、手机扫码（本地生成二维码，指向手机版 `/m` 或选中文件的 `/m?path=...` 播放页）、USB 安卓手机（`adb reverse` + 一键手机打开）、防火墙放行按钮

「要爬哪个？」：留空会列出页面上识别到的视频选集 / 视频条目 / 音乐 / 小说候选（广告、页眉页脚、图片已过滤）；
填关键词（可多个词，如 `暗部 第3集`）先做过滤——唯一命中直接下载，多命中弹出候选面板可勾选多个或
点「目录」继续展开影片/书籍/歌单，再「下载所选」。小说候选走 `mtdl book`，自动抓目录并合并成 `.txt`。
任务串行排队；「线程」= HLS 并发分片数（yt-dlp `-N`），站点不限流时可调到 32～48 提速。

服务默认监听 `0.0.0.0:8765`（`--host 127.0.0.1` 只允许本机；`--port` 可改端口），手机浏览器经局域网访问 192.168.x.x:8765 时会自动跳到 `/m` 手机版。`/m` 现在是完整的手机端单页应用（`app/web/mobile.html` + `mobile.css` + `mobile.js`，由 `_mobile` 直接返回）：底部「下载 / 文件 / 投屏」三 Tab，含网址 + 关键词爬取、候选选择、任务进度、文件夹浏览/搜索/新建/删除、视频/音频/图片/epub/txt 播放阅读、全屏与旋转、DLNA 电视投屏与暂停继续停止；`/m?path=...` 仍可直接打开文件；`Range` 请求照常支持拖动。扫码打不开时用右栏的「放行防火墙」（提权加 LocalSubnet 入站规则），或直接用 USB 通道。下载仍由本 Skill 的 `mtdl.py` 执行，行为与命令行一致；进度百分比由服务端解析引擎输出，不要在前端伪造。

**打包版（无需 Python 环境）**：`dist\MTDownloader.exe` 是 PyInstaller 单文件（内置 yt-dlp、ffmpeg、web 与识别脚本），直接双击运行等价于 `py app/server.py`，`/api/state` 会显示 `frozen:true`；冻结模式下 server 用 `--engine` / `--inspect` / `--ytdlp` 三个隐藏子命令分派 `mtdl.py` / `mtdl_inspect.py` / `yt_dlp`，`mtdl.ytdlp_prefix()` 冻结时返回 `[sys.executable, "--ytdlp"]`（源码模式优先 PATH 的 yt-dlp，退回 `python -m yt_dlp`）。`dist\MTDownloader-2.6.0.apk` 是 Android WebView 壳（源码在 `android/`），默认连接 `http://192.168.1.100:8765/m`，可在右上角 ⚙ 或连不上时的错误页改地址；旋转默认跟随系统，全屏走 `WebChromeClient.onShowCustomView`，返回键先调 `window.mtdlHandleBack()`。修改 `app/web/mobile.*` 后必须停掉正在运行的 EXE → 重新 `python -m PyInstaller --noconfirm --clean --distpath dist --workpath build\exe build_tools\mtdl.spec` → 再启动，否则手机看到的仍是旧页面。重新编 APK 见 `android/README.md`（AGP 9.1.0 + Gradle 9.3.1 + JDK21 离线构建）。

**投到家里电视（DLNA）**：先在文件树点开一个视频/音乐 → 右栏「投到家里的电视 · DLNA」会列出同一 Wi-Fi 下的 DLNA 电视 → 点「投到这台电视」即可（之后可暂停/继续/停止）；手机端在 `/m?path=...` 播放页点「📺 投到电视」选设备。对应接口 `GET /api/tv/list?refresh=1`、`POST /api/tv/cast {id,path}`、`POST /api/tv/action {id,action}`。电视需开机、与电脑同一 Wi-Fi 并开启 DLNA/多屏互动；命令行 `py app/tvcast.py discover 2.5` 可排查局域网是否有可投屏设备。

**影院模式**：中间窗口一开始播放，播放区就以水波纹圆形开幕铺满整个浏览器窗口，左右两栏收成
屏幕边缘的小三角；点三角可拉回对应一栏（同一时间只开一侧，且是推开画面而非遮挡），
暂停 4 秒或播放结束自动收起，按 `Esc` 立即退出。用户说「全屏看」「播放时两边收起来」即指此模式。

**画质/音效增强**：播放信息条上的「✦ 画质/音效」面板可开启 4K 超清渲染（WebGL 锐化 + 升采样输出 ≤3840×2160、可调锐化、
动态平滑帧间融合）、影院音效增强（对白 +4.5dB、虚拟空间环绕、响度均衡）。面板显示源片实际规格（编码、分辨率、帧率、
声道/采样率）与输出分辨率、显示器刷新率。渲染跟随显示器刷新率，源片帧率/分辨率不变；真正的 4K/240Hz/杜比全景声需要
片源与设备支持——源片不够时如实告诉用户，只承诺渲染/虚拟环绕增强。

## 常用命令

```bash
# 视频/剧集（自动选最佳画质，16 并发分片）
mtdl "https://站点/watch/xxx" -d D:\Downloads
mtdl "https://站点/播放列表" -d D:\Downloads --single        # 只下这一集
mtdl "https://站点/watch/xxx" -q 1080 -d D:\Downloads       # 指定 1080p

# 音乐：只取音频并转 mp3（需 ffmpeg）
mtdl "https://站点/watch/xxx" --mp3 -d D:\Music
mtdl "https://站点/album" --mp3 --audio-format flac -d D:\Music

# 直链大文件（aria2 或内置分片多线程 + 续传）
mtdl "https://example.com/big.zip" -n 16
mtdl "https://example.com/movie.mp4" -d D:\Downloads --limit-rate 5M

# 批量：一行一个地址，# 开头为注释
mtdl -i urls.txt -d D:\Downloads -j 4

# 需要登录的内容：读取本机浏览器 Cookie（仅用用户自己的账号）
mtdl "https://站点/watch/xxx" --cookies-from-browser chrome

# 页面侦察
mtdl links "https://页面" --render --json      # --render 需要 Scrapling
mtdl links "https://页面" -o links.txt          # 结果可直接给 -i 用

# 预演与探测
mtdl "https://站点/watch/xxx" --dry-run        # 只解析，看标题/时长/分辨率
mtdl probe "https://example.com/a.bin"          # 看大小、是否支持 Range

# 自定义输出文件名 / 页面候选识别（视频选集、音乐、小说，自动过滤广告）
mtdl "https://站点/watch/xxx" --out-name "双帝之战 第01集"
py <skill>/scripts/mtdl_inspect.py "https://页面" --json [--query "双帝之战"]

# 小说：自动找目录、逐章抓正文、合并为一个 TXT
mtdl book "https://站点/book/123/" -d D:\Books --out-name "书名" --delay 0.15
```

yt-dlp 直调模板（脚本不可用时）：

```bash
yt-dlp -N 16 -f "bv*+ba/b" --merge-output-format mp4 -P "D:\Downloads" "URL"
yt-dlp -N 16 -x --audio-format mp3 -P "D:\Music" "URL"
```

## 关键参数

| 参数 | 作用 |
| --- | --- |
| `-d` | 保存目录，默认当前目录；未指定时用 `~/Downloads` 并在回复中给出完整路径 |
| `-n` | 单文件并发数，默认 16（分片数为其 4 倍）；小站或限流站点降到 4～8 |
| `-j` | 同时下载几个直链文件，默认 4 |
| `-q` | 画质：`best` / `2160`（4K）/ `1440` / `1080` / `720` / `480` / `audio`，也可直接写格式表达式（源站不提供 4K 时会自动降到可用最高） |
| `--mp3` | 只取音频，用 `--audio-format` 指定格式 |
| `--subs` | 下载并内嵌中英字幕（需 ffmpeg） |
| `--single` | 不跟随播放列表 |
| `--cookies-from-browser` | 读取本机浏览器登录态，仅用于用户自己的账号 |
| `--limit-rate` | 限速，如 `5M`、`800K` |
| `--engine` | 强制 `ytdlp` / `aria2` / `http`，排查时用 |
| `--force` / `--skip-existing` | 覆盖 / 跳过已存在文件 |
| `--out-name` | 自定义输出文件名（不含扩展名也可，自动补对扩展名） |
| `book --start/--end/--max-chapters/--delay` | 小说抓取范围与每章间隔（默认全部、0.15s） |

## 失败处理

| 现象 | 处理 |
| --- | --- |
| 找不到 yt-dlp | 连接器安装或 `py -m pip install -U yt-dlp`；装完重跑 |
| 401 / 403 / 需要登录 | `--cookies-from-browser chrome`（或 edge / firefox），或 `--referer` 补齐来源 |
| 解析成功但只有画面没声音 | 缺 ffmpeg；安装后加 `--merge-output-format mp4` 重跑 |
| 分片 404 / 链接过期 | 直链有时效，重新 `mtdl links` 取地址再下 |
| 续传报大小不符或 416 | 删掉同名 `*.mtdl.d` 分片目录后重下 |
| 速度上不去 | 确认 `-n` 是否被站点限流；HLS 可把 `-n` 调到 32/48 试并发分片（太大会被限速/断流则退回 16）；有 aria2c 时直链自动多连接 |
| 磁盘不足 | 换 `-d` 到剩余空间更大的盘 |
| 页面里抓不到直链 | 加 `--render`（需 Scrapling），或改用站点解析（yt-dlp 支持 1800+ 站点） |

## 执行边界

- 缺少必需文件或路径不存在时，告知用户并请其补充。不扫描 `~/Downloads`、`~/Desktop` 等目录，不跨设备查找。
- 缺少必需参数（目标链接、要下哪一集、画质取舍）时先问用户，不按历史信息猜测；保存目录未指定时用 `~/Downloads` 并在回复中给出完整路径。
- 连接器未安装或未授权时，引导用户安装或授权。不改用本机命令行绕过，不误报“工具未上线”。

## 合规

只下载用户有权获取的内容（自有素材、公开授权资源、站点明确提供下载的文件）。
不处理 DRM、付费墙、会员专享内容的破解；用户要求下载此类内容时说明限制并停止。
批量抓取时控制并发与频率，遵守目标站点的 robots 与服务条款。
