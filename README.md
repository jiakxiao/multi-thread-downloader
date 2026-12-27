# 多线程下载器（multi-thread-downloader）

把视频、电影、剧集、音乐、图片、文档、小说等网络文件多线程下载到本机。按三层接力工作：
**侦察 → 解析 → 加速**，没有单一工具能同时做好这三件事。

| 层 | 工具 | 职责 |
| --- | --- | --- |
| 侦察 | Scrapling（可选） | 渲染页面、过反爬、抠出 m3u8 / mp4 / 图片直链 |
| 解析 | yt-dlp | 站点适配（1800+ 站点）、选画质、HLS/DASH 分片并发 |
| 加速 | aria2c / 内置分片 | 多连接、磁力、断点续传 |

两种用法：**命令行**（适合批量、脚本、让 AI 代办）和**网页工作台**（适合边下边看、投屏）。

## 一、安装依赖

```bash
py -m pip install -U yt-dlp        # 必需：解析与站点下载
winget install aria2.aria2          # 推荐：直链多连接、磁力
winget install Gyan.FFmpeg          # 推荐：合并音视频、转 mp3、内嵌字幕
py -m pip install "scrapling[fetchers]"
scrapling install                   # 可选：links --render 侦察
```

自检：

```bash
py skills/multi-thread-downloader/scripts/mtdl.py doctor
```

### 外部程序（aria2c / ffmpeg）

`aria2c`、`ffmpeg` 是**系统级外部程序**，不随源码仓库分发，需自行安装（上方 `winget` 命令）：

- **aria2c**：直链 / 磁力 / BT 的多连接下载。未安装时自动退回内置分片引擎（仍可多线程下载，但不支持磁力与 BT）。
- **ffmpeg**：合并音视频、无损重封装为 MP4、提取 mp3、内嵌字幕。未安装时退回 `imageio-ffmpeg` 自带的 ffmpeg 二进制；两者都没有时，HLS 分片只落盘不合并。
- 冻结打包版（EXE）已内置 `imageio-ffmpeg` 的 ffmpeg；`aria2c` 仍需系统安装或放到 `PATH` / EXE 同级目录。

## 二、网页工作台（一体化界面）

```bash
py app/server.py                    # 自动打开 http://127.0.0.1:8765（默认监听 0.0.0.0，手机可访问）
py app/server.py --port 8899 --no-browser   # 指定端口、不弹浏览器
py app/server.py --host 127.0.0.1   # 只让本机访问（手机扫码就用不了）
```

启动后是一张三栏工作台，浏览器里完成「爬取 → 看进度 → 点文件 → 播放/阅读 → 投屏」全流程：

```
┌───────────────┬──────────────────────────┬──────────────┐
│ 网址输入 [爬取] │                          │   投    屏     │
│ 画质/引擎/线程  │        播放 / 阅读        │  · 电视投送    │
│ 进度条 + 状态   │        （中间主区）        │  · 局域网镜像  │
│ 文件目录（可折叠）│                          │  · 手机扫码    │
└───────────────┴──────────────────────────┴──────────────┘
```

- **左栏**：网址输入框 + 右侧「爬取」按钮，下面是「要爬哪个？」关键词框（如 `双帝之战`，
  留空则列出页面上全部候选）；再往下是进度条、可折叠的文件目录树。
  文件树从**此电脑**开始一路展开上级目录（此电脑 → 磁盘 → Users → `<用户名>` → Downloads → 下载目录），
  下载目录里的子文件夹和文件（视频 / 音乐 / 小说…）逐层嵌套显示（上级目录只展示，不带新建/删除按钮），
  打开页面就能看到文件在各自的文件夹里，不需要再点路径或磁盘目录树去翻。「改路径」只需输入或点快捷路径后「应用」；
  切目录写入 `~/.mtdl/web.json`，重启后仍生效。
  每个文件行悬停时右侧出现 ✕，点击弹出「是否删除？」确认框，确认后**彻底删除**（不进回收站）。
  文件夹默认**全部展开**（含已下载文件的文件夹直接可见）；单击文件夹可逐层折叠/展开，
  工具栏「收起全部 / 展开全部」一次收起或展开；文件行的 **◎** 按钮会展开它的所有上级文件夹、滚动并高亮该文件
  （下载完成后也会自动展开并定位到新文件）。文件树工具栏的「＋ 新建文件夹」在下载根目录建文件夹，文件夹行的
  **＋** 在其内部建子文件夹；文件夹行的 **✕** 删除该文件夹及其全部内容（同样先弹确认框）。
- **只爬指定内容**：点「爬取」后先识别页面上可下载的内容（视频选集 / 视频条目 / 音乐 /
  小说），页眉页脚、广告位、sponsored 链接、图片都跳过。关键词唯一命中就直接下载；
  命中多个（或留空）会弹出候选面板，可勾选多个、搜索、展开「目录」继续往里选。
  小说会自动抓目录并合并成一个 `.txt`。任务串行排队，不会并发抢带宽。
- **速度**：「线程」= HLS 并发分片数（yt-dlp `-N`），16 起步；站点不限流时可调到 32～48。
  实测同一集 28 秒采样：8 线程 ≈0.32 MiB/s、16 ≈0.94、48 ≈1.47、96 ≈1.42，48 以后基本持平；
  慢的根源通常是源站/CDN 限速，不是线程数（视频分片本身也是小文件，线程开再大也要看站点能不能扛）。
  服务端会自动探测并绕过连不上的本机代理（不会再出现 0% 失败）。
- **播放兼容**：有些站点的 HLS 实际是 MPEG-TS 流，yt-dlp 原生下载会把它写成 `.mp4` 扩展名。下载完成后引擎会自动
  检测（0x47 同步字节）并用 `-c copy` 无损重封装成标准 MP4（ffmpeg 优先用 PATH 里的，没有则用 imageio-ffmpeg 自带的），
  浏览器 Video.js 就能直接播。
- **画质与音效增强**：播放时点底部信息条的「✦ 画质/音效」打开面板：
  - 视频：4K 超清渲染（WebGL 锐化 + 最高 3840×2160 升采样输出，锐化可调）、动态平滑（帧间融合，减轻 25fps 顿挫）。
    面板实时显示输出分辨率、显示器刷新率与源帧率——渲染跟随显示器刷新率，源片帧率不变；
    真正的 4K / 240Hz 需要片源与显示设备同时支持。
  - 音频：影院音效增强 = 对白增强（2.6kHz +4.5dB）+ 空间环绕（立体声加宽 + 混响的虚拟全景声）+ 响度均衡（压缩动态范围）。
    面板显示源音频规格（编码/声道/采样率/码率）；真正的杜比全景声需要 Atmos 片源与认证功放/耳机。
  - 设置保存在浏览器 `localStorage`，视频播放器与音频播放器（APlayer）共用。
- **中栏**：三个窗口互斥，**按你点的文件类型自动切换**——视频用 Video.js，音乐用 APlayer，
  小说用 epub.js（epub）或内置文本阅读器（txt/md，可调字号）；PDF 直接内嵌。
  下载任务完成后，如果只产出一个文件，会自动打开对应窗口。
- **右栏**：投屏。
  - 「投到家里的电视 · DLNA」自动在同一 Wi-Fi 里搜索 DLNA/UPnP 电视（MediaRenderer），
    列出电视名称/型号；先在文件树里点开一个视频或音乐，再点「投到这台电视」，电视就会直接播放（支持暂停 / 继续 / 停止）。
    DLNA 是电视原生协议，**手机端和电脑端看到的是同一份电视列表**；手机端在 `/m` 播放页点「📺 投到电视」即可。
    电视需要打开并接入同一个 Wi-Fi，且开启「DLNA / 多屏互动 / 无线投屏」（小米、海信、TCL、索尼、LG、三星等多数智能电视支持）；
    也可以用 `python app/tvcast.py discover` 在命令行检查局域网里是否有可投屏的电视。
  - 「浏览器直投（AirPlay / Chromecast）」调用浏览器 Remote Playback，把当前视频推给浏览器支持的接收端（仅部分浏览器支持）。
  - 「局域网镜像 · Deskreen」检测本机是否装了 [Deskreen](https://github.com/pavlobu/deskreen/releases)
    （22.0k★，Windows/macOS/Linux 主机 + 任意带浏览器的手机/平板/电视，WebRTC 直连），
    装了就一键启动，没装给下载入口。
  - 「手机扫码接着看」二维码由本地生成（不依赖外网接口），默认指向**手机版文件列表** `/m`；
    选中文件后自动变成该文件的手机播放页 `/m?path=...`，手机、平板浏览器扫码即可直接播放。
    页面提示「扫码打不开？」时可点「放行防火墙」，一次性给 8765 端口加一条局域网入站规则。
  - `--host` 默认 `0.0.0.0` 才能让手机连上；`--host 127.0.0.1` 只允许本机访问。
  - **USB 连接安卓手机**：插着 USB 并开着 USB 调试时，右栏会显示设备名（如 SM_G9810）与 Wi-Fi 地址；
    点「USB 打开到手机」会建立 `adb reverse tcp:8765 tcp:8765`，并让手机浏览器直接打开当前文件（USB 通道，不依赖 Wi-Fi/防火墙）。
    「用局域网地址打开」走 Wi-Fi，需防火墙放行 8765。

所有文件路径都做 realpath 校验，文件流支持 `Range`，所以视频可以随意拖动进度。

### 影院模式：播放即全屏

中间窗口一旦开始播放，播放区就以**水波纹圆形开幕**的方式铺满整个浏览器窗口，
左右两栏同时自动收成屏幕两侧边缘的小三角；点小三角可以把对应一栏拉回来。

| 操作 | 结果 |
| --- | --- |
| 点播放（含文件自动播放） | 水波纹铺满 + 左右收成小三角 |
| 暂停 4 秒 / 播放结束 | 自动折叠回三栏 |
| `Esc` | 立即退出影院模式 |
| 点左侧 ▶ | 拉回爬取栏（另一侧自动收起） |
| 点右侧 ◀ | 拉回投屏栏 |
| 右上角「⤡ 退出」 | 退出影院模式 |

抽屉是**推开**画面的，不是压在画面上——拉出左侧栏时播放区整体右移让出 344px，
拉出右侧栏让出 304px，视频不会被遮住一块。影院模式下顶部浮一条信息条
（文件名、体积、定位文件、退出），拉出任意一侧时它会自动淡出，不挡抽屉内容。

## 打包版（EXE / APK）

> **成品包分发约定**：源码仓库**不随附** EXE / APK 安装包。`dist/`、`build/`、`android/app/build/` 均已在 `.gitignore` 中排除，clone 仓库后不会自带这些产物。需要成品包时，在**本地**按下方命令打包，再把生成的安装包作为 **GitHub Release 附件**单独上传；成品包只走 Release 附件，不进入源码树、不随 clone 分发。

本地打包产物（仅供本机使用，不入库）：

| 文件 | 说明 |
| --- | --- |
| `dist\MTDownloader.exe` | 单文件 Windows 程序。双击启动后与 `py app/server.py` 完全等价（自动打开工作台，默认 `0.0.0.0:8765`），内置 yt-dlp、ffmpeg、全部网页与识别脚本，**无需另装 Python / yt-dlp / ffmpeg**。参数同样支持 `--port` / `--host` / `--no-browser`；内部用 `--engine` / `--inspect` / `--ytdlp` 分派下载、识别、yt-dlp 子命令。 |
| `dist\MTDownloader-2.7.10.apk` | 安卓手机 App（WebView 壳，Android 8.0+ / minSdk 26）。**电脑端必须先运行 MTDownloader.exe**，手机与电脑连同一个 Wi-Fi，App 里填电脑地址（默认 `http://192.168.1.100:8765`，可在右上角 ⚙ 或连不上时的错误页里修改）。 |

手机 App 的功能与网页手机版 `/m` 一致：

- **下载**：粘贴网址 + 关键词 → 候选选择（容器可逐层展开）→ 开始爬取；画质/线程/引擎/仅音频选项；任务进度实时刷新。
- **文件**：进入文件夹、面包屑返回、搜索、新建文件夹、彻底删除；点视频/音频/图片/小说直接播放或阅读（epub/txt 自带翻页与字号）。
- **播放**：视频支持全屏（原生横屏全屏）、「旋转」按钮强制横屏/恢复跟随系统；页面默认跟随系统自动旋转与尺寸变化，旋转不会重载页面；双指缩放已开启。
- **投屏**：播放器底部「📺 投到电视」→ 同一 Wi-Fi 下的 DLNA 电视列表 → 选择设备即推送当前播放的视频/音频（`/api/tv/cast`），并可在手机上暂停/继续/停止；电脑端右栏 DLNA 列表同样可用（`/api/tv/list`）。手机端另有「投屏」Tab 显示当前电视设备与状态。
- **连不上时**：App 会显示「连不上电脑端服务」原生错误页，可直接填电脑地址重连（先在电脑端放行防火墙 8765 端口 / 确认同一 Wi-Fi）。

重新打包：

```powershell
# EXE（Windows，需 pip install pyinstaller）
python -m PyInstaller --noconfirm --clean --distpath dist --workpath build\exe build_tools\mtdl.spec

# APK（Android SDK + JDK21 + Gradle 9.3.1/AGP 9.1.0）
cd android
$env:JAVA_HOME='<JDK21 路径>'; $env:ANDROID_HOME='<Android SDK 路径>'; $env:ANDROID_SDK_ROOT=$env:ANDROID_HOME
$env:GRADLE_USER_HOME='<用户目录>\.gradle'
& '<Gradle 安装目录>\bin\gradle.bat' --offline --no-daemon assembleRelease
# 产物：android\app\build\outputs\apk\release\app-release.apk（已复制为 dist\MTDownloader-2.7.10.apk）
```

发布成品包（仅走 Release 附件，不进源码树）：

1. 本地按上方命令产出 `dist\MTDownloader.exe` 与 `dist\*.apk`；
2. 在 GitHub 仓库新建 Release（打标签如 `v2.7.10`）；
3. 把 EXE / APK 作为 Release 附件上传，源码仍只通过 `main` 分支分发。

> 不把安装包提交进 `dist/` 或随 clone 下发；`.gitignore` 已排除 `dist/`、`build/`、`android/app/build/`。

安卓工程源码在 `android/`，详见 `android/README.md`。

## 三、命令行用法

```bash
mtdl "https://站点/watch/xxx" -d <下载目录>        # 视频/剧集
mtdl "https://站点/album" --mp3 -d <音乐目录>          # 只要音频
mtdl "https://example.com/big.zip" -n 16             # 直链大文件
mtdl -i urls.txt -d <下载目录> -j 4                # 批量
mtdl links "https://页面" --render                    # 侦察直链
mtdl "https://站点/watch/xxx" --dry-run              # 只解析不下载
mtdl "https://站点/watch/xxx" --out-name "双帝之战 第01集"   # 自定义输出文件名
mtdl book "https://站点/book/123/" -d <小说目录> --out-name "书名"  # 抓小说目录并合并 TXT
py .../scripts/mtdl_inspect.py "https://页面" --json  # 只识别页面上的视频/音乐/小说候选
```

完整参数见 `skills/multi-thread-downloader/SKILL.md`。

## 四、目录

```
plugin.json                                      根清单（名称、图标、展示信息）
com.doubao/cli.json                              CLI 连接器：声明 yt-dlp 的安装与版本检查
skills/multi-thread-downloader/SKILL.md           业务 Skill：触发场景、命令、失败处理、边界
skills/multi-thread-downloader/scripts/mtdl.py    统一入口：引擎路由 + 内置分片引擎 + 小说抓取
skills/multi-thread-downloader/scripts/mtdl_inspect.py  页面候选识别：视频选集/音乐/小说 + 广告过滤
app/server.py                                     本地服务：任务/进度/文件树/文件流/投屏探测 + DLNA 电视投屏接口
app/tvcast.py                                     DLNA/UPnP 电视发现与 AVTransport 控制（纯标准库，无第三方依赖）
app/web/index.html                                单页工作台（三栏）
app/web/app.js                                    前端逻辑：爬取、轮询、三个播放器、投屏
app/web/fx.js                                     画质与音效增强：WebGL 4K 渲染 + Web Audio 影院音效
app/web/style.css                                 界面样式
app/web/vendor/                                   video.js / APlayer / epub.js / JSZip（本地托管）
```

播放器等前端库全部随包本地分发，不依赖外网 CDN；即使库缺失，视频和音频也会退回浏览器原生控件继续播放。

## 五、实现要点

- **引擎路由**：按扩展名与 Content-Type 判类型。页面 / HLS / DASH 走 yt-dlp，直链文件走 aria2c，
  两者都不可用时走内置分片，保证零外部依赖也能多线程下载。
- **分片策略**：分片数 = 并发数 × 4，每片独立文件、边下边写盘；中断后原命令重跑按已下载字节续传。
- **合并校验**：合并后比对总字节数，不符即报错，不留坏文件。
- **进度回传**：引擎每秒输出一行进度（非终端模式下按行刷新），服务端正则解析百分比与文件名，
  前端只渲染服务端给的值，不猜进度。
- **文件树过滤**：`*.mtdl.d` 分片目录、`*.part`、`*.part-FragN`、`*.ytdl`、`*.aria2`、隐藏文件不进列表，只显示可用的成品。
- **文件树**：`GET /api/files` 返回下载目录内的文件/文件夹树（前端 `GET /api/fs` 仅本机可调，远程设备 403，只用于取磁盘卷标名以显示上级目录链：此电脑 → 磁盘 → … → 下载目录）；`POST /api/mkdir {path,name}` 在下载根目录内新建文件夹（校验非法字符/保留名/重名）；`POST /api/delete {path,dir}` 只允许删除下载根目录内的文件或文件夹（越界/根目录本身都会被拒）：文件 `os.remove`、文件夹 `shutil.rmtree` 彻底删除。`#delMask` 是彻底删除确认弹窗。
- **代理自愈**：启动子进程前探测 `http_proxy` 等变量指向的端口，连不上就摘掉并强制直连（服务器上的死代理是之前 0% 失败的根因）；子进程 stdout 固定 UTF-8，中文标题不再乱码。

## 六、克隆后需自行补齐的资源

### 图标（二进制，未随仓库上传）

图标为二进制文件，`.gitignore` 已排除 `*.ico` / `*.png`，clone 仓库后需自行补齐：

| 路径 | 用途 | 建议规格 |
| --- | --- | --- |
| `build_tools/app_icon.ico` | Windows EXE 图标（PyInstaller 打包，见 `build_tools/mtdl.spec`） | 多尺寸 .ico（16 / 32 / 48 / 256） |
| `android/app/src/main/res/mipmap-xxxhdpi/ic_launcher.png` | 安卓桌面启动图标 | 192×192 px（xxxhdpi） |
| `com.doubao/assets/icon.png` | 插件清单图标（`plugin.json` 引用） | 方形 PNG |

> web 工作台当前未引用 favicon；如需浏览器标签图标，可在 `app/web/` 放图标并在 `index.html` 增加 `<link rel="icon">`。

### 占位信息与隐私

- 仓库内的局域网 IP（`192.168.1.100`）、JDK / Android SDK / Gradle 路径均为**占位示例**，克隆后按本机实际环境修改；文档与代码默认值不含本机真实地址或个人绝对路径。
- 仓库**不含** GitHub 令牌、OAuth `client_id` / `client_secret`、签名私钥、keystore 口令等任何凭证；OAuth 凭证默认留空，仅从本机配置 `~/.mtdl/web.json` 读取，不写日志、不下发完整值。
- 签名库 `*.keystore` / `*.jks` / `*.p12`、`keystore.properties`、`local.properties` 已在 `.gitignore` 排除，不随仓库分发；安卓签名配置从上述本地私有文件读取，缺失时不配置签名。

## 七、开发

```sh
dbx upload   # 上传到个人工程（本人可见）
dbx status   # 查看绑定和版本
dbx pull     # 拉回线上最新版本
```

## 八、边界

只用于下载有权获取的内容。不处理 DRM、付费墙、会员专享内容的破解。
