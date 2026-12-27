# 迭代档案（只追加，不改写）

## v2.0.0 · 2026-12-25 · CLI 插件 → 本地服务 + 单页应用

**目标**：把已完成的下载插件升级为「爬取 → 进度 → 文件 → 播放/阅读 → 投屏」一体化网页。

**变更**
- 新增 `app/server.py`：本地服务，提供 config/files/crawl/tasks/stream/cast 接口，文件流支持 Range。
- 新增 `app/web/index.html`、`app.js`、`style.css`：三栏单页应用。
- 播放器：Video.js（40,242★）视频、APlayer 音乐、epub.js（6,963★）小说。
- 投屏：Remote Playback API + 局域网链接二维码 + Deskreen（22.0k★）检测与启动。
- `scripts/mtdl.py`：仅把管道模式进度输出从 5 秒/行改为 1 秒/行，供服务端解析。

**保持不变**
- 三层引擎（Scrapling 侦察 / yt-dlp 解析 / aria2c+内置分片加速）、断点续传、限速、批量。

**验收**：见 CONTRACT.md C1–C16 逐条证据。

**已知问题**：见 STATUS.md「待确认」段。

## v2.1.0 · 2026-12-25 · 影院模式

**目标**：播放时中栏自动全屏（水波纹折叠开幕），左右两栏收成小三角、点三角可拉出。

**变更**
- `style.css`：新增 `vw-ripple-open / vw-ripple-close`（`clip-path: circle()` 从中心扩展到 150%）、
  `#rippleBurst` 三层同心圆环、`.edge-tab` 边缘小三角、`body.cinema` 下左右栏变抽屉与顶部浮动信息条；
  抽屉打开时播放区 `left/right` 让宽（推开而非覆盖）。
- `index.html`：`nowbar` 增加「⛶ 影院」按钮；`main` 后增加 `#edgeLeft / #edgeRight` 两个小三角。
- `app.js`：新增 CINEMA 模块（`enterCinema / exitCinema / toggleCinema / burstRipple / closeDrawers / bindCinema / initBookAutoResize`）；
  `openFile` 时若在影院中自动收起抽屉。

**本轮修掉的缺陷**
1. 顶部信息条压住抽屉输入框 → 抽屉打开时 `body.cinema:has(.col.pulled) .nowbar` 淡出。
2. 音乐播放不进影院 → 根因是 APlayer 的 `Audio` 对象**不在 DOM 内**，`document` 捕获阶段收不到事件；
   改为 `ap.on('play'/'pause'/'ended')` 实例事件。
3. 阅读器 iframe 停在抽屉展开时的旧宽度（513 而容器 857）→ 加 `ResizeObserver` 观察 `#reader`，防抖 220ms 调 `rendition.resize()`。
4. 影院模式下信息条与播放器控制栏重叠 → 信息条从底部移到顶部。

**验收**：见 CONTRACT.md C17–C19、STATUS.md 对应证据。

## v2.2.0 · 2026-12-26 · 只爬指定内容（视频 / 小说 / 音乐）

**目标**：给一个网页链接后能识别页面上的视频、音乐、小说候选，用户输入关键词或勾选候选，
只下指定那一个/几个；广告、图片不抓。

**变更**
- 新增 `scripts/mtdl_inspect.py`：候选识别（HTML 媒体标签 / JSON-LD / 内联脚本 / APlayer 配置 /
  锚点分类：选集、书籍、音乐卡片、视频卡片），过滤广告链接与导航噪声，输出 JSON 候选列表。
- `scripts/mtdl.py` v2.1.0：新增 `book` 子命令（抓目录页章节、逐章正文合并为 TXT，`--start/--end/--max-chapters/--delay`）；
  `download` 新增 `--out-name`；新增失效代理自动探测与清理（`sanitize_proxy_env` / `_engine_env`）；
  yt-dlp 加 `--hls-prefer-native`（ffmpeg 存在时也走原生分片并发）；stdout 强制 UTF-8（`PYTHONIOENCODING/PYTHONUTF8`）。
- `app/server.py`：新增 `POST /api/inspect`；`/api/crawl` 支持 `items` 多选与 `kind/title/referer`；
  串行任务队列（`TASK_Q` + worker 线程）；子进程统一清理失效代理；文件树隐藏 `*.part-*` 等临时文件。
- 前端：左栏新增「要爬哪个？」关键词输入框，点爬取后先识别页面候选 → 关键词唯一命中自动下、
  未命中/多候选弹选择面板（多选、搜索、目录下钻、返回上一级）；进度区支持 `queued` 状态；多文件下载提示。

**实测**
- `https://www.nunu123.my/show/4294423417.html`：关键词「双帝」→ 命中《斗破苍穹剧场版 双帝之战》第01集 →
  落盘 `C:\Users\Lenovo\Downloads\mtdl\斗破苍穹剧场版 双帝之战 第01集.mp4`（2,180,483,972 字节，16 并发 ≈12.5 分钟，2–3.5 MiB/s）。
- 本地 fixture（本地 8777 端口测试站）：视频/音乐列表页 × 3 容器，选集页 2 集，小说列表 3 本，音乐 song 页 2 首；
  小说 5 章合并 TXT 1415 字节；广告锚点全部被过滤。
- 速度对比（同一集，28 秒采样，5xx KB 与 MiB 混合）：-N 8 ≈ 0.32 MiB/s，-N 16 ≈ 0.94 MiB/s，
  -N 48 ≈ 1.47 MiB/s，-N 96 ≈ 1.42 MiB/s → 16 以上收益明显，48 以后持平。
- 界面回归：三栏布局/播放器/文件树/选择面板实测通过，截图见 `E:\Temp\ego-browser-shot-*.png`。

## v2.2.1 · 2026-12-26 · 修复下载视频浏览器无法播放（MPEG-TS 伪 .mp4）

**根因**：站点 HLS 实际是 MPEG-TS 流，yt-dlp 原生分片下载把 TS 流直接写成 `.mp4` 扩展名（文件头 0x47 同步字节），浏览器 `<video>` 只认 MP4 容器，报 “The media could not be loaded / format is not supported”。

**修复**
- `mtdl.py`：新增 `find_ffmpeg()`（PATH 找不到时回退到 imageio-ffmpeg 自带静态版）、`is_mpegts()`（0x47/188 字节同步包检测）、`postprocess_media()`（`-c copy -movflags +faststart` 无损重封装为真 MP4，不改画质）；`run_ytdlp` 下载成功后自动对本次新产出文件做重封装。
- 已把现有《双帝之战 第01集》原地重封装：2.18 GB → 2.11 GB，流仍为 H.264 + AAC，时长 02:16:11。

**实测**：浏览器打开 `http://127.0.0.1:8765/` 点该文件 → `readyState=4`、`duration=8171.2`、2580×1080、无 error，`play()` 后 `currentTime` 正常前进。


## v2.2.2 · 2026-12-26 · 投屏修复：手机扫码/局域网/USB 直达

**根因**：`app/server.py` 只绑定 `127.0.0.1`，局域网设备连不上；Windows 防火墙默认阻断入站且无 8765 放行规则；二维码用的是外网 `api.qrserver.com`，且指向 PC 工作台而不是手机播放页。

**修复**
- `server.py`：`HOST` 默认改 `0.0.0.0` 并加 `--host` 参数；`STATE["port"]` 记录端口。
- 新增本地二维码 `/api/qr?text=`（qrcode 生成 PNG）；新增手机版页面 `/m`（文件列表）/`/m?path=...`（视频/音频/图片/文本播放页，video 带 `playsinline`）。
- 新增 `/api/firewall/fix`（提权 PowerShell 添加 `mtdl-web 8765` 入站规则，仅 LocalSubnet，可重复调用且不重复建规则）。
- 新增 ADB 手机通道：`/api/phone`（设备列表/Wi-Fi IP/reverse 状态）、`/api/phone/open`（USB：`adb reverse tcp:8765 tcp:8765` + `am start` 打开；或 LAN 方式）、`/api/phone/reverse`。
- 前端：右栏 USB 区块（#usbBlock/#usbState/#usbOpen/#usbLan）+ 防火墙按钮 #fwFix；二维码改指 `/m` 与 `/m?path=`，失败回退旧接口；手机 UA 打开首页自动跳 `/m`。

**实测**：手机浏览器经局域网访问 `http://192.168.10.101:8765/` 自动进入手机文件列表，打开《双帝之战 第01集》显示 0:00 / 2:16:11，`Range` 请求返回 206；USB `adb reverse` 通道 `127.0.0.1:8765` 返回 200；PC 右栏显示已连接 SM_G9810。

## v2.3.0 · 2026-12-26 · 画质与音效增强（4K 渲染 / 高刷跟随 / 虚拟全景声）

**目标**：回应用户「清晰度不够（4K、240Hz）」「声音不对（杜比全景声）」；先如实探测源片限制，再提供播放器端增强。

**源片实测**（《双帝之战 第01集》）：H.264 High 2580×1080 25.02 fps 1994 kbps + AAC LC 44100 Hz stereo 64 kbps → 无 4K / 240fps / Atmos，播放器只能做渲染与音效增强。

**变更**
- `app/server.py`：新增 `probe_media()`（ffmpeg 探测视频/音频规格，检测 MPEG-TS，返回 codec/分辨率/帧率/声道/采样率/是否环绕/是否 Atmos 标记）与 `GET /api/media-info?path=`。
- `app/web/fx.js`（新增）：WebGL 视频层——8 邻域反锐化 + 对比 S 曲线，升采样输出上限 3840×2160，可选帧间平滑（uPrev 混帧），requestVideoFrameCallback 只在新帧上传纹理，测量显示器刷新率；Web Audio 音频层——对白 peaking 2.6kHz、立体声加宽 + 卷积混响的虚拟环绕、DynamicsCompressor 响度均衡，直通旁路；面板「✦ 画质/音效」显示源规格/输出分辨率/刷新率，设置存 localStorage `mtdl.fx.v1`。
- `app/web/index.html`：引入 `fx.js`；`#quality` 增加 `2160`（4K）/`1440`（2K）选项。
- `app/web/app.js`：`initPlayers()` 调 `MTDL_FX.init()`；`openVideo`/`openAudio` 调 `MTDL_FX.onOpen()`。
- `app/web/style.css`：`.fx-canvas` 覆盖层（不拦截鼠标、位于控制条之下）与 `.fx-panel` 深色浮层样式。
- `mtdl.py`：`run_ytdlp` 改用 `find_ffmpeg()` 并把 `--ffmpeg-location` 传给 yt-dlp；`-q` 帮助补 2160/1440。

**实测**（浏览器，`http://127.0.0.1:8765/`）：打开影片后视频正常播放（readyState=4，2580×1080，paused=false，error=null）；画布输出 2566×1447（≤3840×2160）显示正常；`/api/media-info` 返回 2580×1080@25.02fps + AAC stereo 44100Hz；面板显示源规格与刷新率（无头浏览器约 80–120Hz，跟随显示器）；开启音效后 AudioContext 为 running、音频链路 2 条、无 JS 错误；APlayer 音乐（mp3）同样显示源规格并建链。

## v2.4.0 · 2026-12-26 · 投到家里的电视（DLNA/UPnP 原生投屏）

**目标**：回应用户「手机端或电脑端把软件里的视频投屏到家里电视屏幕播放」，不依赖浏览器 Remote Playback。

**变更**
- `app/tvcast.py`（新增，纯标准库）：SSDP M-SEARCH 多网卡发现（按 `_ipv4_candidates()` 的每个局域网 IP 设置 IP_MULTICAST_IF，绕开 VPN TUN）→ 拉取设备描述 XML → 解析 AVTransport / RenderingControl 控制地址 → SOAP `SetAVTransportURI`（带 DIDL-Lite metadata：标题、`upnp:class`、`protocolInfo`、`DLNA.ORG_OP=01`、size）+ `Play` / `Pause` / `Stop` / `GetTransportInfo`；http.client 直连不走系统代理。CLI：`python app/tvcast.py discover [秒]`。
- `app/server.py`：`_TV_CACHE` / `_TV_CAST` / `_TV_LOCK`；`tv_list()`（25 秒缓存、`?refresh=1` 重扫）、`_tv_device()`、`tv_cast()`（媒体 URL `http://<lan_ip>:<port>/api/stream?path=<quote(rel)>`，只允许视频/音乐，校验根目录）、`tv_action()`（play/pause/stop/status）；GET `/api/tv/list`、POST `/api/tv/cast`、POST `/api/tv/action`。
- PC 右栏：新增「投到家里的电视 · DLNA」区块（电视列表 + 刷新 + 暂停/继续/停止），原 #castNative 改文案为「浏览器直投（AirPlay / Chromecast）」，Deskreen / 手机扫码 / USB 区块保留。
- 手机版 `/m?path=...`：视频/音乐页新增「📺 投到电视」按钮与电视选择面板（暂停/继续/停止、重新搜索），列表页加提示；txt 等非音视频页不显示。
- 前端 `app.js`：`S.tv`、`tvStateText()`、`loadTv()`、`renderTv()`、`castToTv()`、`tvControl()`，`boot()` 里调用 `loadTv(false)`。

**实测**（本地假 DLNA 渲染器 `FakeTV` + 假 Web 服务端到端脚本，全通过）：发现「客厅电视 TestTV · MT-4K」1 台；`/api/tv/list?refresh=1` 返回设备、再查走缓存不重扫；`/api/tv/cast` 调用序列 Stop → SetAVTransportURI → Play → GetTransportInfo，`state=PLAYING`，DIDL 合法 XML 且含标题视频标题/`video/mp4`/`DLNA.ORG_OP=01`；暂停/继续/停止状态正确；越权路径、txt 文件、未知设备分别返回 400 及对应文案；`/m?path=big_buck_bunny.mp4` 与 mp3 页含 `#tvCast`、txt 页不含。浏览器实测（测试实例 8899，指向假电视）：PC 右栏列出客厅电视，点树里的 `big_buck_bunny.mp4` 后点「投到这台电视」→ 状态变「电视正在播放」并出现暂停/继续/停止；手机页点「📺 投到电视」→ 面板列出设备 → 点击后提示「已投到「客厅电视」，电视正在播放。」。
- 真实局域网扫描（`python app/tvcast.py discover 2.0`）：当前网段未发现 MediaRenderer 电视（只收到路由器的 IGD 描述），需要电视开机并与电脑同一 Wi-Fi、开启 DLNA/多屏互动后重试。


## v2.5.0 · 2026-12-26 · 文件彻底删除 + 页内文件夹目录树

**目标**：回应「左侧文件列表新增彻底删除（删前询问是否删除）」和「点击文件路径不弹资源管理器窗口，在当前页面直接展示文件夹目录层级」。

**变更**
- `app/server.py`：新增 `_list_drives()`（Windows ctypes 取盘符 + 卷标，非 Windows 返回 / 与用户目录）、`fs_list(path)`（只列子目录，跳过隐藏/系统项，错误返回可读文案）；GET `/api/fs`（仅 127.0.0.1/::1 可用，远程 403「只能在本机上浏览目录」）；POST `/api/delete`（校验 safe_path / 非根目录 / 存在 / 非目录，`os.remove` 彻底删除，返回 {ok,path,name}）。
- `app/web/index.html`：`#rootEdit` 改为页内目录树（路径输入 + 快速路径 + `.dir-browser`：目录树容器）；新增 `#delMask` 确认弹窗（「是否删除？」+ 文件名 + 「彻底删除后无法恢复（文件不会进入回收站）」+ 取消/彻底删除）。
- `app/web/app.js`：`buildNodes()` 非目录行增加 `.del`（✕）按钮；新增 `askDelete/closeDelete/confirmDelete/resetAfterDelete`（删的是当前播放文件时清空播放器、nowbar、投屏状态并收起相关控件）；新增 `loadDirTree/dirRow/buildDirNodes/applyRootPath`（单击选中并填入输入框、双击或「应用」切换根目录、首次展开懒加载子目录）；重写 `initRootEditor()`，`#rootLine` 点击改为在页内展开 `#rootEdit`（不再调用 `/api/reveal`）。
- `app/web/style.css`：删除按钮、确认弹窗、目录树节点与选中态样式。

**实测**
- API：/api/fs 列出 3 个磁盘并可逐级列目录；POST /api/delete 删除临时文件 ok；不存在 404、越界 ../ 400「路径非法」、根目录 400「不能删除下载根目录」。
- 浏览器（http://127.0.0.1:8765/）：点 #rootLine 原地显示 #rootEdit，展开「此电脑 → C:/D:/E: → 子目录」，单击写入输入框；文件行 ✕ 弹「是否删除？」确认框，取消不删、确认后文件消失、文件树刷新；删当前播放文件后 nowbar 与右栏恢复「未选择」并回空视图；切换根目录到临时目录再切回原下载目录，状态持久化正确，原有 6 个文件未动。

## v2.5.1 · 2026-12-26 · 文件树：默认展开 + 折叠/定位 + 新建/删除文件夹

**目标**：回应用户「下载文件展示在目录树内的文件夹里，含下载文件的文件夹是打开的，可层层关闭、可一次性打开定位到文件所在文件夹；可在里面新建/删除文件夹」。

**变更**
- `app/server.py`：`POST /api/delete` 支持文件夹——`dir:true` 时 `shutil.rmtree` 递归删除（仍在下载根目录内、根目录本身拒绝）；新增 `POST /api/mkdir {path,name}`（父路径必须在根目录内；拒绝空名/路径分隔符/`<>:"|?*`/保留名 CON、PRN、AUX、NUL、COM1-9、LPT1-9/重名）。
- `app/web/index.html`：文件树上方新增工具栏 `#newFolderTop`（＋新建文件夹）/ `#treeExpandAll` / `#treeCollapseAll`；新增 `#mkdirMask` 新建文件夹弹窗（#mkdirWhere、#mkdirName、#mkdirNote）；`#delMask` 的说明加 id `#delNote`、标题 `#delTitle` 复用。
- `app/web/app.js`：`S.treeCollapsed`（Set，记录被收起文件夹）；`buildNodes()` 中文件夹默认展开（不在 Set 中即展开），点击切换折叠并写 Set；文件行增加定位按钮 `◎`（`revealInTree()` → `expandAncestors()` + 重新渲染 + 滚动居中 + 高亮闪动）；新增 `expandAllDirs()/collapseAllDirs()`；文件夹行增加 `＋`（`askMkdir`）与 `✕`（`askDelete`）；`confirmDelete()` 传 `dir:true`，删除文件夹后若当前播放文件在其内则复位、清掉相关折叠记录；新增 `MKDIR` 状态与 `askMkdir/closeMkdir/confirmMkdir`；`onTaskSettled()` 下载完成后先 `revealInTree(rel)` 再打开。
- `app/web/style.css`：`.tree-tools`、`.node .act`（悬停显示，含 `.dir-rm` 红色）、`.node.flash` 动画、`.mkdir-input`。

**实测**
- API：/api/mkdir 建 `_ui_tree_test/第一层/第二层` 成功，非法名（a/b、空名、CON）、重名、父目录不存在分别返回 400/400/400/400/404；/api/delete 对含文件的文件夹返回 `{ok,dir:true}` 且目录消失。
- 浏览器：刷新后残留的测试目录三层全部 `closed=false`（默认展开）；单击 `第一层` 后其子树隐藏、再次单击展开；点「收起全部」所有文件夹收起；对 `_ui_tree_test/顶层文件.txt` 点 ◎ 后上级展开、文件高亮、其它同级文件夹保持收起；点「展开全部」全部重新展开；工具栏「＋ 新建文件夹」建 `_ui_new_folder_ui` 成功且默认展开，非法名 `bad/name` 弹提示；文件夹行 ＋ 建子文件夹成功（modal 位置显示 `_ui_new_folder_ui`）；文件夹行 ✕ 弹「是否删除文件夹？」（说明含「及其中全部内容」），取消保留、确认后文件夹与子文件夹一并消失。测试目录已删除，下载目录恢复原状。

## v2.5.2 — 文件树合并：下载目录作为树顶文件夹，文件直接显示在文件夹层级里

- 用户反馈：文件列表仍在「文件夹目录」树外面。改为把下载目录本身作为树顶文件夹节点，其 children 直接递归渲染为子文件夹 + 文件（视频/音乐/小说），打开页面即看到文件在各自文件夹里，无需点击路径。
- 移除「改路径」中的磁盘目录浏览器（此电脑→C:/D:/E: 树），改路径只保留输入框与快捷路径。
- 「展开全部 / 收起全部」同时作用于根目录节点；◎ 定位会打开根目录；根目录节点不提供删除（避免误删下载根），仍可新建子文件夹。
- 实测：/api/files 返回嵌套目录；#tree 渲染 root-dir 行 + 文件行；折叠/展开、收起全部/展开全部通过；临时子文件夹内文件正确显示后已清理。


## v2.5.3 — 文件树显示上级目录链直到磁盘根

- 左侧文件树顶部补全上级链：此电脑 → 磁盘（Windows-SSD (C:) 等卷标名）→ Users → Lenovo → Downloads → 下载目录 → 子文件夹/文件，默认全部展开。
- 上级目录只展示（无 ＋/✕），不在下载目录内不可删改；展开全部/收起全部、◎ 定位同样作用于整条上级链。
- 实测：DOM 渲染 此电脑 → Windows-SSD (C:) → Users → Lenovo → Downloads → 下载目录 → 4 个文件，层级缩进正确；收起全部/展开全部通过。

## v2.5.4 · 2026-12-26 · 清理废弃代码 + 稳定性回归

**变更**
- 删除已废弃的「改路径磁盘目录浏览器」死代码：`app/web/app.js` 中的 `DIR` 模块（`loadDirTree` / `dirRow` / `buildDirNodes`，约 3.4 KB），`app/web/style.css` 中对应的 `.dir-browser/.dir-tree/.dir-node/.dir-msg` 样式（约 1.4 KB）；`#dirTree/#dirPicked` 此前已从 index.html 移除。
- 保留 `GET /api/fs`（文件树用它取磁盘卷标名，写入 `S.drives`，用于上级目录链的磁盘标签）。

**扫描结果**
- `app.js` / `fx.js`：无仅出现一次的未用函数或常量声明；`app.js` 引用的 `#id` 均存在于页面（`toastHost` 为运行时动态创建）。
- `style.css`：无指向已删除 id 的选择器；index.html 无重复 id。
- `server.py`：除 Flask/HTTP 处理的 do_GET / do_POST / do_OPTIONS / log_message 外，无未被引用的函数或常量；前端调用的接口全部在后端存在。

**回归**
- `node --check app.js` / `fx.js` 通过；`py_compile server.py tvcast.py` 通过；重启 8765 后 `/api/state`、`/api/files`、`/api/fs`、`/api/tv/list` 均 200。
- 浏览器（强制刷新）：文件树 10 行（此电脑 → … → 下载目录 → 4 个文件）；收起全部仅剩 1 行、展开全部恢复 10 行；点击 big_buck_bunny.mp4 可播放（时长 60.1s，src=/api/stream?...）；删除确认框显示「是否删除？/ 确定要彻底删除「big_buck_bunny.mp4」吗？」，取消后关闭；新建文件夹弹窗打开并取消正常。原有 4 个下载文件未动。

## v2.6.0 · 2026-12-26 · 打包 EXE + 安卓 APK + 手机版界面

**EXE（`dist\MTDownloader.exe`，约 85 MB，单文件，内置 yt-dlp / ffmpeg / 网页 / 识别脚本）**
- `app/server.py`：新增 `FROZEN` 识别（`sys.frozen` + `sys._MEIPASS`）：冻结时 `APP_DIR=_MEIPASS/app`、`WEB_DIR=_MEIPASS/app/web`、`MTDL/INSPECT=_MEIPASS/scripts/*`；`EXE=sys.executable`。新增 `_mtdl_cmd()` / `_inspect_cmd()`，冻结时用 `[EXE, "--engine", ...]` / `[EXE, "--inspect", ...]`；非冻结仍用 python + 脚本。`main()` 最前面处理 `--engine`（→ `mtdl.main`）、`--inspect`（→ `mtdl_inspect.main`）、`--ytdlp`（→ `yt_dlp.main`）三个隐藏子命令（各自 `SystemExit` 兼容）。`/api/state` 增加 `frozen`，`engine`/`engineExists` 冻结时指向 EXE。
- `skills/multi-thread-downloader/scripts/mtdl.py`：新增 `ytdlp_prefix()`：冻结 → `[sys.executable, "--ytdlp"]`；否则优先 PATH 的 `yt-dlp`，再退回 `python -m yt_dlp`，都没有返回 None（运行时报「未找到 yt-dlp」）。`run_ytdlp` 改用该前缀，保留 `-N` 并发等全部参数。
- 新建 `build_tools/mtdl.spec` + `build_tools/app_icon.ico`（由 `com.doubao/assets/icon.png` 转多尺寸 ICO）；PyInstaller onefile：收集 `yt_dlp`、`imageio_ffmpeg`（含 105MB ffmpeg 二进制）、`qrcode`/`PIL`，datas 打包 `app/web` 与 `scripts/{mtdl.py,mtdl_inspect.py}`；hiddenimports 含 mtdl、mtdl_inspect、tvcast。注意：重建前需先停掉正在运行的 MTDownloader.exe（文件被占用会 PermissionError）。
- 验证：`MTDownloader.exe --engine --version` → `mtdl 2.1.0`；`--ytdlp --version` → `2026.11.23`；冻结服务 `/api/state` → `frozen:true, engineExists:true, engine=...\dist\MTDownloader.exe`；`/api/media-info?path=big_buck_bunny.mp4` → 60.1s 640x360 h264（内置 ffmpeg 可用）；`/api/inspect` 本地 fixture 3 候选；`/api/crawl` 本机 http.server test.mp4 → done、progress 100、files=[test.mp4]，随后 `/api/delete` 清理；`/m` 200 返回手机版。
- 注意：`/m` 的旧服务端模板（`_MOBILE_TV_HTML`、`_mobile` 大段 HTML）已删除，改为只读 `WEB_DIR/mobile.html`（前端读 `?path=`）。防火墙规则仅对 8765 放行；换端口测试时要么用 8765 要么另加规则。

**安卓 APK（`dist\MTDownloader-2.6.0.apk`，约 660 KB；源码 `android/`）**
- 新建 Gradle 工程（无 AndroidX）：AGP 9.1.0 + Gradle 9.3.1 + JDK 21 离线构建（`GRADLE_USER_HOME=C:\Users\Lenovo\.gradle`，`--offline --no-daemon assembleRelease`）；`applicationId com.mtdl.app`，`minSdk 26`，`compileSdk/targetSdk 36`，`versionName 2.6.0`；`build_tools/mtdl-release.keystore` 签名（keystore.properties）。
- `MainActivity`（纯 `Activity + WebView`）：加载 `serverUrl + "/m"`（默认 `http://192.168.10.101:8765`，SharedPreferences 保存，可在右上角 ⚙ 对话框或错误页修改）；WebSettings：JS、DOM storage、`mediaPlaybackRequiresUserGesture(false)`、双指缩放、`useWideViewPort`、`loadWithOverviewMode`、`mixedContentMode=ALWAYS_ALLOW`、UA 追加 `MtdlApp/2.6`、WebView 调试开关；`MtdlApp` JS 桥：`isApp/openSettings/rotate/toast/getClipboard/getServerUrl`；`WebChromeClient`：`onShowCustomView/onHideCustomView` 原生全屏（沉浸 + KEEP_SCREEN_ON）、`exitVideoFullscreen()`、返回键先走 `window.mtdlHandleBack()`、`onBackPressed` 全屏/页面返回/退出三态；`toggleOrientation()`：默认 `UNSPECIFIED` 跟随系统，按「旋转」→ `SENSOR_LANDSCAPE` 强制横屏，再按恢复跟随系统（避免锁死竖屏）；`configChanges` 覆盖 orientation/screenSize/screenLayout/smallestScreenSize/keyboard/keyboardHidden/navigation/uiMode/density/fontScale，旋转不重载页面；`loadFailed` 标记修复 WebView 失败后 `onPageFinished` 把原生「连不上电脑端服务」错误页误藏掉的问题（原生错误页有地址输入框 + 连接按钮）；`saveServerAndLoad()` 隐藏键盘（hideIme）并写 SharedPreferences。
- 手机版 Web：新增 `app/web/mobile.html`、`mobile.css`、`mobile.js`（`/m` 由 `_mobile` 返回 mobile.html）。底部三 Tab（下载 / 文件 / 投屏）：下载页网址 + 关键词 + 画质/线程/引擎/仅音频 + 「开始爬取」→ `/api/inspect` 候选选择面板（容器可逐层展开、可返回上级、跨层勾选）→ `/api/crawl`；任务条每 1.3s 轮询 `/api/tasks`；文件页支持面包屑进目录、搜索、新建文件夹、彻底删除（确认框）、点文件播放/阅读；播放器：视频/音频/图片/epub（epub.js 翻页 + 字号）/txt 等文本阅读，全屏（`requestFullscreen` 回退 `webkitEnterFullscreen`，原生接管）、旋转（`MtdlApp.rotate()`）、「📺 投到电视」DLNA 面板（`/api/tv/list?refresh=1` → `/api/tv/cast`，暂停/继续/停止 `/api/tv/action`）；返回键 `window.mtdlHandleBack()` 依次关对话框/电视面板/播放器/候选面板/返回上级/切回下载 Tab；`?path=` 直接打开文件。修复 `#sheetTv.mask{z-index:70}`、`#dlg.mask{z-index:75}`（原来被播放器 `z-index:60` 盖住，打开投屏面板看不到）。
- 测试（SM_G9810，Android 12，电脑 `192.168.10.101`）：adb 安装新版 → 启动加载 `打包版` 手机页（srvInfo：`http://192.168.10.101:8765 · 下载目录：… · 打包版`）；文件 4 项；点 `big_buck_bunny.mp4` → video readyState=4、paused=false、duration≈60.1s、error=null；`#plFull`/`#plTv` 可见；adb 真实点击全屏 → 原生全屏（`onShowCustomView`）可播到结束、旋转按钮/系统横屏切换正常、退出全屏回 WebView 播放器；返回键关闭播放器；投屏面板修复后可见，局域网假 DLNA 电视（`_fake_tv.py`，客厅电视 TestTV）端到端成功：`/api/tv/list` 发现、`/api/tv/cast` → `SetAVTransportURI`（`http://192.168.10.101:8765/api/stream?path=big_buck_bunny.mp4`）→ `Play` → 状态 PLAYING、暂停 PAUSED_PLAYBACK、继续 PLAYING、停止 STOPPED；错误页「连不上电脑端服务」显示输入框（修复后 8766 端口拒绝时出现），改地址 8767→8765 后成功连上 EXE 8765；输入地址后键盘自动收起。真机注意：真实局域网里仍没有发现 DLNA 电视（ARP 只有路由器/手机/本机），电视端测试用假 DLNA 设备完成。
- 交付：`dist\MTDownloader.exe`、`dist\MTDownloader-2.6.0.apk`。

## v2.7.0 · 2026-12-26 · 两阶段爬取：识别 → 候选选择 → 再下载

**动机**：用户反馈「爬取逻辑不对，输入网站后系统不知道要爬什么」（截图一任务直接失败）；对照截图二番剧播放页右侧分集列表，要求点爬取后先由系统识别网页主要内容并在进度条下方给出可选项（视频选哪一集/多集、小说选哪本及章节范围等），用户自定义好之后再真正开启下载。

**功能清单**（本代全集）
- F1 粘贴网址点「爬取」只做识别，识别阶段不发起下载请求。
- F2 识别结果以内联卡片展示在 PC 左栏进度卡片下方（非居中模态）。
- F3 视频候选按剧名归组、集号升序；支持单集点选、多选、起~止范围批量勾选、整组全选、列表全选/清空。
- F4 小说候选带起始章/结束章控件（默认全部）；书籍目录卡片可逐层下钻、返回上级。
- F5 未勾选时「开始下载所选」禁用；勾选后才 POST `/api/crawl` 提交下载项。
- F6 识别失败或无候选时显示提示与「重新识别」入口，不再把整页 URL 硬交给下载引擎。
- F7 小说章节范围随下载项透传引擎（`--start/--end`）。
- F8 手机版 `/m` 同步两阶段：识别后先出选择面板，视频多选、小说章节范围可用。
- F9 选择区内保留关键词二次筛选；前置关键词框不再作为识别前提。

**新增**
- +内联候选选择卡片 `#pickCard` ｜ 作用：替代原居中模态作为主交互 ｜ 入口：PC 左栏进度卡片之后、文件存储卡片之前。
- +视频分组/集数芯片/范围选择渲染（`buildGroups` / `renderVideoGroup` / `epChip` / `pick-range`）｜ 作用：同剧归组、按集勾选与范围批量选 ｜ 入口：选择卡片内。
- +小说章节范围控件（`bookRange` / `PICK.ranges`）｜ 作用：单本书设定起止章，空=默认全部 ｜ 入口：小说候选行内。
- +`showPickError` 识别失败/空候选提示与重试入口 ｜ 入口：选择卡片内。

**变更**
- ~`doCrawl`（PC）/ `doDownload`（手机）：原 识别失败、无候选、唯一命中且非目录时跳过选择直接 `submitCrawl(整页 url)` → 现 识别阶段只调 `/api/inspect`，有候选才进选择面板；失败/空仅提示重试 ｜ 原因：消除"不知道爬什么就硬下整页"的兜底。
- ~候选选择交互：原 居中遮罩模态 `#pickMask` → 现 内联 `#pickCard` 卡片；`openPicker/closePicker` 改为显示/隐藏该卡片 ｜ 原因：选择项紧贴进度反馈，符合截图二式的站点内分集列表体验。
- ~前置关键词框：原 爬取前先在关键词框检索作为识别前提 → 现 删除前置框；关键词仅作为选择区内 `#pickSearch` 二次筛选 ｜ 原因：识别由系统完成，不再推给用户先搜。
- ~后端 `_clean_items`：原 不保留章节范围字段 → 现 保留并宽松转整数 `start/end` ｜ 原因：章节范围需随下载项到达命令拼装。

**移除**
- −PC 前置关键词输入行 `.kw-row` / `#keywordInput` ｜ 理由：识别前提前置已否决，筛选下沉到选择区内 ｜ 替代：`#pickSearch`。
- −居中选择遮罩 `#pickMask` / `.pick-mask` / `.pick-modal` 及其标题样式 ｜ 理由：主交互改为内联卡片 ｜ 替代：`#pickCard`。
- −手机版前置 `#dlKeyword` 关键词块与其回车监听 ｜ 理由：同 PC ｜ 替代：手机选择面板内筛选。
- −"识别失败/空候选即整页提交 crawl"的自动兜底代码路径 ｜ 理由：契约禁区，保留即违反 N6/P21 ｜ 替代：`showPickError` / toast 提示 + 重试。

**保持不变**
- =三栏布局（左爬取/中播放阅读/右投屏）与 DOM 顺序未改。
- =任意时刻仅一个 `.viewer.active`，播放器互斥切换逻辑未动。
- =文件流 Range 206、目录穿越 realpath 防护、文件树/删除/新建文件夹/投屏入口接口与前端未改。
- =下载仍由既有 `mtdl.py` 引擎执行，未绕过；视频/音乐/小说/投屏既有交互未改。
- =`mtdl.py` 引擎既有下载、断点续传、分片、限速、book 既有逻辑未改动（时间戳 2:40，早于本代前后端 14:23–14:32）。

**修复**
- !截图一：粘贴站点后任务直接「失败」 ｜ 根因：前端识别失败/无候选时兜底把整页 URL 交给下载引擎，引擎解析不动即报错；且唯一命中跳过选择 ｜ 处理：两阶段流程，识别不下载，候选经用户勾选后才提交；失败只提示重试，不硬下。

**结构布局**
- 章节/模块：PC `app.js` 候选模块（PICK 状态 + 分组渲染 + 选择/确认）；手机 `mobile.js` 同构一套；后端 `server.py` 仅增补范围透传。
- 篇幅：`server.py` 59,894 字节；`index.html` 12,898；`app.js` 59,740；`style.css` 27,832；`mobile.html` 8,687；`mobile.js` 40,599；`mobile.css` 14,729。
- 骨架：一、识别（inspect）→ 二、内联候选选择（分组/范围/下钻）→ 三、确认提交（crawl）。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `server.py` `_as_int` | 无 | 新增宽松转整数（空/非法返回 0） |
| `server.py` `_item_cmd` book 分支 | 仅拼 `book url -d root --out-name` | 按 item `start/end` 追加 `--start/--end`（≥1 才传） |
| `server.py` `_clean_items` | 未保留章节范围 | 保留并校验 `start/end` 为整数 |
| `index.html` | 前置 `.kw-row` 关键词框；`#pickMask` 模态 | 删除二者；进度卡后插入 `#pickCard`（副标题/筛选/全选/清空/列表/计数/开始按钮） |
| `app.js` | 模态打开；硬下兜底；唯一命中直下 | 分组渲染、集数芯片、范围选择、章节范围、两阶段 `doCrawl`、`showPickError`、`itemOf` 透传 start/end；事件绑定清理 |
| `style.css` | `.kw-row/.pick-mask/.pick-modal` 旧样式 | 删除旧样式；新增内联卡片/分组/网格/范围/章节控件样式 |
| `mobile.html` | 前置 `#dlKeyword` 块 | 删除（底部 sheet 选择面板保留） |
| `mobile.js` | 硬下兜底；关键词回车监听 | 同构分组/集数/范围/章节范围；两阶段 `doDownload`；去硬下；事件清理 |
| `mobile.css` | 缺分组样式 | 补 `.pick-group/.ep-chip/.book-range` 等同款样式 |

**产物清单**
- `app/server.py` ｜ 59,894 B ｜ 后端：范围透传（无新依赖）。
- `app/web/index.html` ｜ 12,898 B ｜ PC 页面：内联选择卡片。
- `app/web/app.js` ｜ 59,740 B ｜ PC 前端：两阶段候选模块。
- `app/web/style.css` ｜ 27,832 B ｜ PC 样式：内联卡片与分组控件。
- `app/web/mobile.html` ｜ 8,687 B ｜ 手机页面。
- `app/web/mobile.js` ｜ 40,599 B ｜ 手机前端：同构两阶段。
- `app/web/mobile.css` ｜ 14,729 B ｜ 手机样式。

**入口与触发**
- description：未变（本代是内部交互改造，不涉及 skill 触发词/入口描述）。
- 触发词：无增删；前端入口仍为左栏「爬取」按钮与手机「开始爬取」按钮。

**兼容性**
- 旧用法：`/api/inspect`、`/api/crawl` 接口签名未变；`crawl` 入参 `items` 项新增可选 `start/end`（老调用不传即默认全部，向后兼容）。
- 行为变化：识别不再附带下载动作；原"唯一命中自动下载"改为进面板由用户确认。

**迁移指引**
- 无需迁移：接口与配置向后兼容；老任务记录、下载目录不受影响。浏览器强制刷新即可加载新前端。

**已知问题**
- 真实外网番剧/小说站点的端到端完整下载本轮未跑通：测试站点 `yhdmtv.cc` 返回 HTTP 456（反爬限流，站点侧限制），非解析逻辑缺陷；离线样例已验证分集归组与章节范围解析，命令拼装已单测，但缺一个可达公开站点的整链路下载实证。
- 浏览器内播放器/投屏/文件树的人工点选回归本轮未逐一点击：代码路径未改，接口与静态资源均 200、DOM 结构未动，但未做 GUI 走查。

**未做/待办**
- 未重建 `dist\MTDownloader.exe` 与安卓 APK：现网打包产物仍为 v2.6.0；本轮改动在源码层，重建前需先停掉正在运行的 EXE（文件占用），并按 `build_tools/mtdl.spec` 重新打包。
- 未在真实可达的公开番剧/小说站点复验完整下载闭环；待有可达站点后补端到端证据。

**验收**
- [x] 十八字段齐全，空缺处写"无"。
- [x] 功能清单 F1–F9 = 正文实际能力数。
- [x] 结构布局与实际文件/模块一致。
- [x] 三处版本号一致：档案 v2.7.0；源码未硬编码版本号；打包产物待重建后对齐。
- N1–N9 / P17–P22 证据见 STATUS.md 本代实测段。

## v2.7.1 · 2026-12-26 · 选择卡片显示时机分离 + 爬虫现状核查

**动机**：用户反馈「逻辑不对，要先输入网址，再识别，再选择，选择之后再下载」；实测发现识别失败/无候选时，整套选择控件（筛选/全选/清空/下载按钮）随错误一起亮出。另用户疑问「Scrapling 这个爬虫怎么不在这个里面了」。

**功能清单**（本代全集）
- F1 识别中、识别失败、无候选时不展示选择与下载控件。
- F2 选择卡片仅在识别成功拿到候选后出现。
- F3 失败走独立错误提示块（文案 + 重新识别），不复用选择卡片框架。
- F4 核查 Scrapling/playwright/打包收集链路现状，定位反爬失败根因。

**新增**
- +独立错误块 `#pickError`（`#pickErrorMsg` + `#pickRetry`）｜ 作用：失败时单独承载提示与重试 ｜ 入口：PC 左栏进度卡之后。

**变更**
- ~`showPickError`：原 复用 `#pickCard`，列表区塞错误 + 动态重试按钮，工具条/底部按钮仍可见 → 现 隐藏选择卡、只显示独立错误块 ｜ 原因：步骤界面分离，选择只在成功后出现。
- ~`openPicker/closePicker/doCrawl`：增补错误块与选择卡的互斥显隐 ｜ 原因：避免旧错误残留、避免失败态露出选择控件。

**移除**
- −选择卡片内动态拼接的错误提示节点与重试按钮 ｜ 理由：改由独立 `#pickError` 承载 ｜ 替代：`#pickErrorMsg` / `#pickRetry`。

**保持不变**
- =两阶段后端接口 `/api/inspect`、`/api/crawl` 与候选字段未改。
- =视频分组/集数芯片/范围选择、小说章节范围、下钻与返回逻辑未改。
- =手机版失败只 toast、不开面板的既有行为未改。
- =下载引擎 `mtdl.py`、识别引擎 `mtdl_inspect.py` 本代未改动。

**修复**
- !失败态选择控件提前露出 ｜ 根因：`showPickError` 复用选择卡片框架 ｜ 处理：错误块独立，选择卡成功后才开。

**结构布局**
- 模块：PC 前端显隐状态；后端/引擎无改动。
- 篇幅：`index.html` 12,898→13,119 量级；`app.js`；`style.css`；手机端未改。
- 骨架：输入区 → 进度卡 →（成功）选择卡 /（失败）错误块 → 文件存储卡。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `index.html` | 仅 `#pickCard` | 其后新增 `#pickError`（消息 + 重试按钮） |
| `app.js` `openPicker` | 仅开 `#pickCard` | 先隐藏 `#pickError` 再开选择卡 |
| `app.js` `closePicker` | 仅隐藏 `#pickCard` | 两者都隐藏 |
| `app.js` `showPickError` | 选择卡内塞错误 + 动态按钮 | 隐藏选择卡，开 `#pickError`，`onclick` 绑定重试 |
| `app.js` `doCrawl` | 进入识别未清错误块 | 识别前先隐藏 `#pickError` |
| `style.css` | 无错误块样式 | `#pickError` 居中 flex |

**产物清单**
- `app/web/index.html` ｜ 13,119 B 量级 ｜ 新增独立错误块。
- `app/web/app.js` ｜ 显隐状态调整。
- `app/web/style.css` ｜ 错误块居中样式。

**入口与触发**
- description：未变。
- 触发词：无增删；入口仍为「爬取」按钮。

**兼容性**
- 旧用法：接口与配置向后兼容，无破坏。
- 行为变化：失败态不再渲染选择工具条与下载按钮。

**迁移指引**
- 无需迁移；浏览器强制刷新即可。

**已知问题**
- Scrapling 未在本机环境安装；识别接口未开 `--render`；打包规格未收集 scrapling/playwright。普通 urllib 被反爬站挡（456/10054）。浏览器渲染增强方向待用户拍板（见 STATUS v2.7.1 段）。

**未做/待办**
- 未实施浏览器渲染回退（playwright/scrapling）；未重建 EXE/APK；未在可达公开站点跑通端到端下载闭环。

**验收**
- [x] 十八字段齐全，空缺处写"无"。
- [x] 功能清单 F1–F4 = 正文实际能力数。
- [x] 结构布局与实际文件/模块一致。
- [x] 三处版本号一致：档案 v2.7.1；源码未硬编码版本号；打包产物待重建后对齐。
- 浏览器实测：失败路径仅错误块、成功路径选择卡出现且按钮禁用；证据见 STATUS v2.7.1 段。

## v2.7.2 · 2026-12-26 · Scrapling 渲染链路接入 + 选集抽取增强（B 方向）

**动机**：用户选定方向 B（安装 scrapling 并随包带上，浏览器外置目录）；实测示例站选集未被抽出，需补识别规则。决策：本轮只改源码链路，不重建 EXE/APK。

**功能清单**（本代全集）
- F1 识别链路启用浏览器渲染（scrapling/patchright），失败回退普通 HTTP。
- F2 打包规格收集 scrapling 生态 Python 包与 driver；浏览器二进制外置不内联。
- F3 识别器保留选集属性名（data-om-name/title），补 class 与分段路径选集信号，按 href 去重。
- F4 目标站抽出整季选集（206 集）供前端分组勾选。

**新增**
- +`server.py::_browser_bundle_dir()`：打包版定位 EXE 同级外置 `ms-playwright`；`_engine_env()` 注入 `PLAYWRIGHT_BROWSERS_PATH`。
- +`mtdl_inspect.py` 链接字段 `epname`（data-om-name/data-name/data-title）。
- +正则 `_EPISODE_CLS_RE`（选集 class 信号）、`_EPISODE_SEG_PATH_RE`（`/p/<sid>/1/<id>` 分段路径）。

**变更**
- ~`server.py::_run_inspect`：识别命令补 `--render`（优先渲染，引擎内部失败回退 HTTP）。
- ~`mtdl_inspect.py` 选集循环：集名优先 `title` > `epname` > 可见文本；信号集增补 class/分段路径；去重键由标签文本改为 href。
- ~`mtdl.spec`：collect_all 增补 scrapling 生态包；hiddenimports 补 fetcher/stealth 会话模块。

**移除**
- 无。

**保持不变**
- =`mtdl.py` 下载/续传/分片/限速/探测既有逻辑零改动（P10/P22）。
- =两阶段接口 `/api/inspect`、`/api/crawl` 契约与候选字段未变。
- =前端选择卡/错误块/分组芯片/范围选择交互本代未改。
- =手机版 `/m` 面板逻辑未改。

**修复**
- !示例站选集抽不出 ｜ 根因：集名在 `title`/`data-om-name`、可见文本为集号数字 span，且 `/p/<sid>/1/<id>` 路径未被选集信号覆盖 ｜ 处理：保留属性名 + 补 class/路径信号 + href 去重。

**结构布局**
- 模块：后端服务环境、识别脚本抽取规则、打包规格；前端/下载引擎未动。
- 篇幅：`server.py`、`mtdl_inspect.py`、`build_tools/mtdl.spec` 增补；无新增文件。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `server.py` 识别命令 | 无 `--render` | 补 `--render` |
| `server.py` 浏览器路径 | 未设置 | 外置目录注入 `PLAYWRIGHT_BROWSERS_PATH` |
| `mtdl_inspect.py` 链接 | 仅 title/text/alts | 增 `epname` 字段 |
| `mtdl_inspect.py` 选集判定 | 文本 + 旧路径/query 信号 | 属性集名 + class/分段路径信号，href 去重 |
| `mtdl.spec` 包收集 | 仅 yt_dlp/imageio_ffmpeg | 增补 scrapling 生态包 + hiddenimports |

**产物清单**
- `app/server.py` ｜ 环境与识别参数增补。
- `skills/multi-thread-downloader/scripts/mtdl_inspect.py` ｜ 选集抽取规则增补。
- `build_tools/mtdl.spec` ｜ scrapling 生态收集配置。

**入口与触发**
- description：未变。
- 触发词：无增删；入口仍为「爬取」按钮。

**兼容性**
- 旧用法：接口与配置向后兼容；render 不可用时自动回退普通 HTTP。
- 行为变化：识别优先尝试浏览器渲染；无新增第三方前端依赖。

**迁移指引**
- 源码版无需迁移；打包版需把外置 `ms-playwright` 浏览器目录随 EXE 同级分发。

**已知问题**
- 示例站真实 m3u8 由 iyplayer 按内嵌 `sources` 二次解析，选集下载仍交 yt-dlp 兜底；Cloudflare 严格拦截页浏览器渲染亦无法通过（站点侧限制）。

**未做/待办**
- 未重建 EXE/APK；未补 iyplayer 接口直连解析；未做真实公开站点端到端下载闭环。

**验收**
- [x] 十八字段齐全，空缺处写"无"。
- [x] 功能清单 F1–F4 = 正文实际能力数。
- [x] 结构布局与实际文件/模块一致。
- [x] 三处版本号一致：档案 v2.7.2；源码未硬编码版本号；打包产物待重建后对齐。
- 实测：example.com 兜底 1 page；目标站 206 集 video 选集、芯片按 ep 升序、未勾选按钮禁用；`/`、`/m`、`/api/state|files|fs|tasks` 200。证据见 STATUS v2.7.2 段。

## v2.7.3 · 2026-12-26 · 站点流直连解析 + 两条高星爬虫线路 + cobalt 辅助解析层

**动机**：选中单集提交后下载失败——yt-dlp 对该站 `Unsupported URL`，真实流藏在内嵌播放器接口里。另按用户要求内置两个 GitHub 高星持续更新爬虫，并把 cobalt 在线解析 API 做成系统级辅助层。选型经 GitHub API 核实 star/最近提交：gallery-dl 21.0k（2026-12-22 提交）、streamlink 12.1k（2026-12-24 提交）；cobalt 48.3k 但放缓，定位为辅助解析而非下载线路。

**功能清单**（本代全集）
- F1 站点专属流解析：iyplayer 一类页面经 `/openapi/playline/<id>` 取明文 m3u8，逐条线路探测可达，返回第一条可用流。
- F2 内置 gallery-dl 线路（图集/媒体站采集）与 streamlink 线路（流媒体/直播录制），可在引擎下拉显式指定。
- F3 cobalt 在线解析作为系统级兜底辅助层：站点解析失败后兜底换直链，未配置/不可达不阻断原链路。
- F4 解析优先级链：站点专属解析 → cobalt 兜底 → 既有 classify/yt-dlp/aria2/内置分片。

**新增**
- +`mtdl.py::resolve_site_stream()`：Scrapling 首选渲染取页面，抽 `Iyplayer.sources`，按清晰度逐条调 playline 接口并 `_stream_reachable()` 探测。
- +`mtdl.py::_iyp_sources/_iyp_call_api/_stream_reachable`：内嵌播放器源抽取、接口请求、可达探测。
- +`mtdl.py::resolve_via_cobalt()`：POST cobalt `/`，按 tunnel/redirect/local-processing/picker 取直链；实例地址取 `--cobalt` 或环境变量 `COBALT_API`。
- +`mtdl.py::run_gallery_dl()` / `run_streamlink()` / `_cli_cmd()`：两条第三方 CLI 线路，源码版回退 `python -m`。
- +`server.py`：任务字段 `cobalt`；`_item_cmd` 透传 `--cobalt`；engine 新值透传。
- +前端：PC 引擎下拉增 gallery-dl/streamlink 与 cobalt 实例输入框；手机版下拉同步。

**变更**
- ~`mtdl.py::do_download`：下载前插入解析链预处理；显式 engine 分流 gallery-dl/streamlink；`engine_map` 增两条映射；`--engine` choices 增新值；doctor 增 gallery-dl/streamlink/cobalt 状态。
- ~`mtdl.spec`：`collect_all` 增 `gallery_dl`、`streamlink`；hiddenimports 补同名模块。

**移除**
- 无。

**保持不变**
- =`mtdl.py` 既有下载/续传/分片/限速/探测既有逻辑零改动（P10/P22），本代仅增补解析函数与两条线路封装。
- =两阶段接口 `/api/inspect`、`/api/crawl` 契约与候选字段未变。
- =既有 yt-dlp/aria2/内置分片默认路由行为不变；新线路仅显式指定时启用。

**修复**
- !选中单集下载失败 ｜ 根因：① yt-dlp 无该站提取器；② 解析器拿到第一条 API 链即返回，未探测流可达，选到 404/403 失效 CDN ｜ 处理：站点接口直连取流 + 逐条探测可达，返回第一条可用 m3u8。

**结构布局**
- 模块：下载引擎解析链与线路、后端参数透传、前端下拉/输入、打包规格；识别抽取规则本代未改。
- 篇幅：`mtdl.py`、`server.py`、`index.html`、`app.js`、`mobile.html`、`mtdl.spec` 增补；无新增文件。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `mtdl.py` 下载前 | 直接 classify 分组 | 站点解析 → cobalt 兜底预处理后再分组 |
| `mtdl.py` 线路 | yt-dlp/aria2/http | 增 gallery-dl/streamlink 显式线路 |
| `mtdl.py` 引擎选项 | auto/ytdlp/aria2/http | 增 gallery-dl/streamlink |
| `server.py` | 无 cobalt 透传 | 任务存 `cobalt`，命令带 `--cobalt` |
| 前端引擎下拉 | 3 项 | PC/手机增 gallery-dl/streamlink；PC 增 cobalt 实例框 |
| `mtdl.spec` | 未收 gallery_dl/streamlink | collect_all + hiddenimports 补入 |

**产物清单**
- `skills/multi-thread-downloader/scripts/mtdl.py` ｜ 站点流解析、cobalt 兜底、两条新线路、doctor 状态。
- `app/server.py` ｜ cobalt 字段与参数透传。
- `app/web/index.html`、`app.js`、`mobile.html` ｜ 引擎下拉与 cobalt 输入。
- `build_tools/mtdl.spec` ｜ 新模块收集。

**入口与触发**
- description：未变。
- 触发词：无增删；入口仍为「爬取」→ 勾选 → 开始下载。

**兼容性**
- 旧用法：向后兼容；未配 cobalt 时跳过该层；新线路不影响默认自动路由。
- 行为变化：站点页面在下载前先做专属流解析；解析失败回退既有链路。

**迁移指引**
- 源码版无需迁移；打包版需确认 gallery_dl/streamlink 随包收集；cobalt 实例由用户按需配置。

**已知问题**
- 目标站部分 CDN 链路临时时效强（403/404）；解析器按清晰度逐条探测可用链路，但极端情况下仍可能全失效。
- cobalt 官方实例有 bot 保护，文档建议自托管；未配置实例时该层跳过。
- 批量下载时每集需渲染页面 + 多线路探测，单集解析耗时偏高（性能优化待办）。

**未做/待办**
- 未重建 EXE/APK；gallery-dl/streamlink 真实站点端到端下载未实测（CLI 入口与版本已验证）。
- 识别阶段偶发 render 失败回退普通 HTTP 被反爬挡，未加重试/重试渲染。
- 手机版既有 engine 取值映射（yt-dlp/builtin）与后端 choices 不一致，待统一。

**验收**
- [x] 十八字段齐全，空缺处写"无"。
- [x] 功能清单 F1–F4 = 正文实际能力数。
- [x] 结构布局与实际文件/模块一致。
- [x] 三处版本号一致：档案 v2.7.3；源码未硬编码版本号；打包产物待重建后对齐。
- 实测：`py_compile` server/mtdl/mtdl_inspect 通过；doctor 列出 gallery-dl 1.32.23、streamlink 8.6.3、cobalt 未配置；站点解析返回可达 m3u8（200，MPEGURL，21:01，无 DRM）；yt-dlp 可解析该流；短时下载落盘分片 2.4MB；`/`、`/m`、`/api/state|files` 200；示例站识别 206 集 video 选集。

## v2.7.4 · 2026-12-26 · 基线锁定 + 冗余代码安全清理（行为不变）

**动机**：v2.7.3 功能验收通过后，先固化基线档案，再审查并清理确认无用的死代码，保持既有行为零回退；受保护引擎与已验收交互一律不动。

**功能清单**（本代全集）
- R1 基线固化：生成运行文件清单与 SHA1 前缀快照，作为重构前后比对依据。
- R2 死代码清理：删除经静态检索确认无工程内引用的死导入与孤立封装函数。
- R3 分级保留：框架回调、HTMLParser 回调、无障碍/视图切换 id、受保护引擎逻辑、CSS 动态类全部保留。

**新增**
- 无。

**变更**
- ~`server.py`：移除未使用的导入 `import html as html_lib`（全文无 `html_lib` 引用）。
- ~`tvcast.py`：移除四个无工程内调用的便捷封装 `position_info` / `pause` / `play` / `stop`；投屏控制仍统一走 `tvcast.soap` 通用动作与 `transport_info`。

**移除**
- −`server.py::html_lib` 死导入。
- −`tvcast.py::position_info/pause/play/stop` 孤立函数（静态检索仅定义处出现，server 端 `/api/tv/action` 经 `soap(dev, name, args)` 调用，不经过这四个封装）。

**保持不变**
- =`mtdl.py` 下载/续传/分片/限速/探测/书籍/站点解析/cobalt 兜底/两条新线路逻辑零改动（P10/P22），本代未触碰引擎文件。
- =`mtdl_inspect.py` 识别抽取规则、候选字段与两阶段接口契约未变。
- =前端 HTML/JS/CSS 零改动；`do_GET/do_POST/do_OPTIONS/log_message` 与 HTMLParser `handle_startendtag/handle_data` 等框架回调保留。
- =受保护的播放器/投屏/文件树/删除/新建文件夹交互与两阶段流程（识别阶段不下载、无候选不硬下整页）未回退。

**修复**
- 无功能性修复；本代为结构清理。

**结构布局**
- 模块：仅后端 `server.py`、`tvcast.py`；识别抽取、下载引擎、前端三栏本代未改。
- 篇幅：净减 1 条导入、4 个函数；无新增文件。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `server.py` 导入区 | 含未用 `html as html_lib` | 删除该导入 |
| `tvcast.py` 投屏封装 | `position_info/pause/play/stop` 孤立封装 | 删除，控制统一走 `soap` |
| `mtdl.py` / `mtdl_inspect.py` / 前端 | — | 哈希比对零变动 |

**产物清单**
- `app/server.py` ｜ 移除死导入。
- `app/tvcast.py` ｜ 移除四个孤立封装。

**入口与触发**
- description：未变。
- 触发词：无增删；入口仍为「爬取」→ 勾选 → 开始下载。

**兼容性**
- 旧用法：完全向后兼容；删除项在工程内无任何调用路径，不影响既有功能。
- 行为变化：无。

**迁移指引**
- 源码版无需迁移；打包版本代未重建，沿用 v2.7.3 产物。

**已知问题**
- 沿用 v2.7.3：目标站 CDN 链路临时时效强；cobalt 官方实例有 bot 保护；批量下载单集解析耗时偏高。
- 边缘：`/api/cast/launch` 在 GET/POST 各有一份等价实现（重复片段），本轮保守未抽取以避免改动已验收路由。

**未做/待办**
- 未重建 EXE/APK；gallery-dl/streamlink 真实站点端到端下载仍待实测。
- 识别阶段 render 失败回退普通 HTTP 未加重试；手机版 engine 取值映射不一致待统一。
- CSS 未使用类未逐一清理（动态生成类风险高，本轮不动）。

**验收**
- [x] 十八字段齐全，空缺处写"无"。
- [x] 功能清单 R1–R3 = 正文实际动作数。
- [x] 结构布局与实际文件/模块一致。
- [x] 三处版本号一致：档案 v2.7.4；源码未硬编码产品版本号；打包产物待重建后对齐。
- 实测：`py_compile` 四个 Python 文件通过；`node --check` app.js/mobile.js 通过；重启 8765 后 `/`、`/m`、`/api/state`、`/api/files`、`/api/fs`、`/api/tasks` 均 200；`/api/inspect` 示例站兜底 1 候选；错误日志为空；SHA1 比对仅 `server.py`、`tvcast.py` 变动，`mtdl.py`/`mtdl_inspect.py`/前端哈希不变。

## v2.7.5 · 2026-12-26 · v2.7.4 基线锁定归档（离线可回退快照）

**动机**：v2.7.4 清理后功能待用户验证，先把当前版本固化为可回退基线；工程非 git 仓库，故生成带 SHA1 清单的离线快照压缩包，后续任何改动都可按清单覆盖回退到本版。

**功能清单**（本代全集）
- L1 基线固化：记录版本、锁定时间、Python/依赖版本、接口基线与纳入/排除范围到 `META.json`。
- L2 离线快照：复制自有源码到 `root/`，生成 `MANIFEST.tsv`（相对路径 + 字节数 + SHA1），打包 zip。
- L3 可恢复校验：解压到临时目录抽样比对 SHA1，确认快照可还原；附 `RESTORE.md` 回退步骤。

**新增**
- +`backups/v2.7.4-20261226-201119/root/`：自有源码镜像（app / skills / build_tools / .supervisor / com.doubao + 根文档），结构与工程根一一对应。
- +`backups/v2.7.4-20261226-201119/MANIFEST.tsv`：33 个文件的相对路径、字节数、SHA1。
- +`backups/v2.7.4-20261226-201119/META.json`：版本/锁定时间/解释器/依赖版本/接口基线/纳入排除说明。
- +`backups/v2.7.4-20261226-201119/RESTORE.md`：回退步骤与校验方法。
- +`backups/v2.7.4-20261226-201119.zip`：上述内容打包（36 条目，592,927 字节）。

**变更**
- 无代码变更；本代仅归档快照，运行源码与 v2.7.4 完全一致。

**移除**
- 无。

**保持不变**
- =`mtdl.py`/`mtdl_inspect.py`/前端/`server.py`/`tvcast.py` 与 v2.7.4 快照清单 SHA1 逐一对应，未再改动。
- =两阶段流程、受保护引擎逻辑、已验收交互不变。

**修复**
- 无功能性修复；本代为基线归档。

**结构布局**
- 模块：仅新增 `backups/` 快照目录与压缩包；源码模块本代未改。
- 篇幅：快照 33 个自有源码文件 + 3 个元信息文件；无新增源码文件。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `backups/` | 不存在 | 新增 v2.7.4 快照目录 + zip |
| 运行源码 | v2.7.4 | 未改（与清单 SHA1 对应） |

**产物清单**
- `backups/v2.7.4-20261226-201119/` ｜ `root/`、`MANIFEST.tsv`、`META.json`、`RESTORE.md`。
- `backups/v2.7.4-20261226-201119.zip` ｜ 离线可回退压缩包。

**入口与触发**
- description：未变。
- 触发词：无增删；回退按 `RESTORE.md` 手动覆盖。

**兼容性**
- 旧用法：快照与当前源码一一对应，向后兼容。
- 行为变化：无。

**迁移指引**
- 回退：停服务 → （建议另存当前）→ 解压 zip 按 `root/` 相对路径覆盖 → 对照 `MANIFEST.tsv` 核对 SHA1 → 用 `D:\Python314\python.exe app/server.py --port 8765 --no-browser` 重启 → 回归 6 个接口 200。

**已知问题**
- 快照不含 `dist/`、`build/` 旧打包产物与 `android/` 工程/缓存/签名配置；回退源码不依赖它们，EXE/APK 需按打包规格重建。
- `build_tools/mtdl-release.keystore` 在快照内（本地打包签名需要），属敏感文件，勿随公开发布。

**未做/待办**
- 未初始化 git 仓库（本轮采用文件快照；后续如需增量 diff/分支可再评估 git 化）。
- EXE/APK 仍待重建；gallery-dl/streamlink 端到端下载待实测。

**验收**
- [x] 十八字段齐全，空缺处写"无"。
- [x] 功能清单 L1–L3 = 正文实际动作数。
- [x] 结构布局与实际快照目录/文件一致。
- [x] 三处版本号一致：档案 v2.7.5；源码未硬编码产品版本号；打包产物待重建后对齐。
- 实测：快照 33 文件全部生成 SHA1；zip 36 条目可正常打开；解压临时目录抽样 `mtdl.py` SHA1 = `7337de0efaa3c357172a129b14283bb61c214b87`，与 `MANIFEST.tsv` 一致；接口基线 `/`、`/m`、`/api/state`、`/api/files`、`/api/fs`、`/api/tasks` 均 200；依赖基线 python 3.14.3 / yt-dlp 2026.11.23 / gallery-dl 1.32.23 / streamlink 8.6.3 / scrapling 0.5.4 / patchright 1.64.4 / curl_cffi 0.17.1 / httpx 0.28.1 / playwright 1.65.3。



## v2.7.6 · 2026-12-26 · 投屏工具矩阵（7 项可选 + 库线路设备发现/推送）

**目标**：右栏投屏面板从单一 Deskreen 检测扩展为多工具可选矩阵；纳入两张调研表全部工具与 scrcpy，外部程序探测可执行文件后调起并给安装引导，推送库（Chromecast / AirPlay）在本机内做设备发现与推送，每项卡片备注优点。

**新增**
- 后端注册表 `server.py` `CAST_TOOLS`（7 项）：`deskreen`、`sunshine`、`moonlight`、`kdeconnect`、`scrcpy`、`pychromecast`、`pyatv`；每项含 `name/desc/pros/kind/url`，外部程序另含 `bins/cands`，库项含 `module`。
- 新文件 `app/cast_libs.py`：Chromecast（pychromecast 同步）发现 + `media_controller.play_media`；AirPlay（pyatv 异步，后台 new_event_loop 封装）`scan/connect/stream.play_url`；库未安装或无设备时安全返回空列表/明确提示，不抛异常。
- 后端函数：`lib_devices(protocol)`、`lib_cast(payload)`；路由 `GET /api/cast/devices?protocol=chromecast|airplay`、`POST /api/cast/push {protocol,id,path}`；媒体 URL 复用既有 `/api/stream?path=` 与 `tvcast.mime_for`。
- 前端：`#toolList` 工具矩阵（PC `index.html`/`app.js`/`style.css`，手机 `mobile.html`/`mobile.js`/`mobile.css`）；库类按钮「选择设备」→ 调发现接口 → 卡片内展开设备列表 → 点选推送当前文件；外部程序按钮「启动 <name>」；卡片展示 `pros` 优点备注。
- 打包规格 `build_tools/mtdl.spec`：`_BUNDLE_PKGS` 与 `hiddenimports` 补 pychromecast/casttube/pyatv/zeroconf/ifaddr/miniaudio/srptools/tinytag/tabulate/aiohttp/pydantic/protobuf 及 `cast_libs`。

**变更**
- `/api/cast/launch` 改为按 `tool` 分流：外部程序走探测 + 调起；库类不启动程序，返回「请在设备列表选择接收端」提示。
- `cast_state()` 输出 `tools` 字典，每项带 `installed/path/url/name/desc/pros/kind/library`，并保留旧 `deskreen/sunshine/lan` 字段兼容。

**移除**
- 无。

**保持不变**
- 受保护引擎 `mtdl.py`/`mtdl_inspect.py` 零改动；两阶段爬取流程、DLNA/UPnP 投屏面板、播放器/文件树/删除/新建文件夹交互未回退。
- 禁区：不内嵌第三方 AGPL/Electron 程序本体；外部程序仅探测 + 调起 + 安装引导。

**修复**
- 无历史缺陷修复；本代为投屏面板扩展。

**结构布局**
- 模块：新增 `app/cast_libs.py`；`server.py` 增注册表/探测/发现/推送函数；前端三端（PC/手机）各加工具矩阵渲染与库设备列表；spec 补依赖收集。
- 篇幅：7 个工具卡片，外部程序 5 个、推送库 2 个。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `server.py` | 仅 Deskreen/Sunshine 检测 | 7 项注册表 + 库线路发现/推送路由 |
| `app/cast_libs.py` | 不存在 | Chromecast/AirPlay 发现 + 推送封装 |
| `app/web/app.js` `mobile.js` | 仅 DLNA 电视列表 | 工具矩阵 + 库设备发现/推送 |
| `app/web/*.css` | 单 Deskreen 块 | `.tool-item/.tool-pros/.tool-devices` 系列样式 |
| `build_tools/mtdl.spec` | 未含推送库依赖 | 补 pychromecast/pyatv 及传递依赖 |

**产物清单**
- `app/cast_libs.py` ｜ 新增 ｜ 库线路封装。
- `app/server.py` ｜ 改 ｜ 注册表/函数/路由。
- `app/web/index.html`、`mobile.html` ｜ 改 ｜ `#toolList` 挂载点。
- `app/web/app.js`、`mobile.js`、`style.css`、`mobile.css` ｜ 改 ｜ 矩阵渲染/设备列表/样式。
- `build_tools/mtdl.spec` ｜ 改 ｜ 依赖收集。

**入口与触发**
- description：右栏「投屏工具 · 选一个启动」卡片。
- 触发词：用户在投屏面板点选具体工具；库类先发现设备再推送，外部程序直接调起。

**兼容性**
- 旧用法：DLNA 电视投屏接口与面板不变；旧 `deskreen/sunshine` 状态字段保留。
- 行为变化：未安装外部程序时按钮置灰并提供「去安装」链接；库类未安装显示「推送库未安装」。

**迁移指引**
- 回退：停服务 → 覆盖回 v2.7.5 快照 `backups/v2.7.4-20261226-201119/root/` → 对照 `MANIFEST.tsv` 核 SHA1 → 用 `D:\Python314\python.exe app/server.py --port 8765 --no-browser` 重启回归。

**已知问题**
- 本机无 Chromecast / AirPlay 接收设备，库线路仅在无设备环境验证「发现返回空、不报错」；真实设备端到端发现/推送待有设备时实测。
- 外部程序本机均未安装，调起链路待装齐后实测；pyatv 未配对设备在 `connect` 阶段会失败，错误已兜底返回。
- EXE/APK 尚未按新 spec 重建。

**未做 / 待办**
- 待真实投屏设备实测 Chromecast / AirPlay 推送；待装齐 Sunshine/Moonlight/KDE Connect/scrcpy/Deskreen 后实测调起与配对。
- 重建 EXE/APK；gallery-dl/streamlink 真实站点端到端下载仍待实测。

**验收**
- [x] 十八字段齐全，空缺处写"无"。
- [x] `py_compile` server.py / cast_libs.py 通过；`node --check` app.js / mobile.js 通过。
- [x] 重启 8765：`/`、`/m`、`/api/state`、`/api/cast/devices?protocol=chromecast|airplay` 均 200；静态资源 app.js/mobile.js 下发含 `openLibDevices/pushLib`。
- [x] `tools` 注册表 7 项：pychromecast/pyatv `installed=True library=True`，5 个外部程序 `installed=False`；发现接口无设备返回 `count=0`；非法协议返回 `ok=False`；推送空路径兜底「先在文件树里点开一个视频或音乐文件」。
- 依赖基线：python 3.14.3 / pychromecast 14.1.1 / pyatv 0.18.0。

## v2.7.6.1 · 2026-12-26 · 手机端库推送路径兜底修复 + 安卓 ADB 链路核查

**目标**：断网恢复后核对投屏矩阵落地完整性，补齐手机端库推送的路径取值兜底，并核查已连安卓手机的 ADB/scrcpy 链路。

**新增**
- 手机端 `mobile.js` 新增 `currentCastPath()`：取值顺序 `S.player.open && S.player.path` → `S.lastPlay.path`，与既有 DLNA 电视推送取值一致；`openLibDevices`/`pushLib` 统一复用，避免未在播放页时库推送取不到文件路径。

**变更**
- 手机端库推送不再只读取 `S.player.path`，改为双兜底；PC 端与既有 DLNA 一致，沿用 `S.current`，未改。

**移除**
- 无。

**保持不变**
- 受保护引擎、两阶段流程、DLNA 面板、外部程序探测/调起逻辑未动；后端注册表与库线路未改。

**修复**
- 手机端库类投屏在「只点过文件、未进播放页」时取不到路径的隐患（`lastPlay` 兜底）。

**结构布局**
- 仅改 `app/web/mobile.js` 一个函数与两处调用；无新增模块/文件。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `mobile.js` `openLibDevices` | 仅判 `player.path` | 复用 `currentCastPath()` |
| `mobile.js` `pushLib` | 传 `S.player.path` | 传 `currentCastPath()` |

**产物清单**
- `app/web/mobile.js` ｜ 改 ｜ `currentCastPath()` + 两处调用。

**入口与触发**
- 手机端投屏面板工具卡片「选择设备」→ 库线路推送当前文件。

**兼容性**
- 旧用法：DLNA 取值逻辑未动；新增兜底只在路径为空时补 `lastPlay`，不影响既有行为。

**迁移指引**
- 回退：覆盖回 v2.7.5 快照源码即可，本小版本无后端/打包改动。

**已知问题**
- 安卓手机 ADB 核查：后端 `find_adb` 正确定位 `D:\DevTools\android-sdk\platform-tools\adb.exe`，但 `adb devices -l` 与 `/api/phone` 均返回空设备；PnP 中三星设备全为 `CM_PROB_PHANTOM`（历史残留），`-PresentOnly` 在线列表无 VID_04E8。判定为手机未以 USB 数据方式在线（数据线仅充电 / 未开 USB 调试 / 未授权 / USB 模式为仅充电），非代码缺陷；待手机侧调试就绪后复测。
- scrcpy 本机未安装（候选路径与 PATH 均无）；注册表探测与「去安装」引导已就位。

**未做 / 待办**
- 手机 USB 调试就绪后复测 `/api/phone` 设备识别、USB 反向隧道与 scrcpy 调起。
- 其余待办同 v2.7.6：真实 Chromecast/AirPlay 设备、外部程序安装后实测，EXE/APK 重建。

**验收**
- [x] `node --check` mobile.js 通过；`/`、`/m`、`/api/state`、`/api/phone`、两个库发现接口均 200。
- [x] 后端 `/api/phone` 返回 `adb` 路径 + 空 `devices` + `reverse:false`，空设备兜底正常不报错。

## v2.7.7 · 2026-12-26 · scrcpy 便携版接入 + 内置插件月度自动更新框架

**动机**：用户要求装好 scrcpy 并接入后端探测；同时要求所有内置插件具备每月定期自动更新能力——自动读取上游最新版本、自行下载升级，全程在 PC 与手机端呈现可见动态反馈（检查中/版本比对/可更新/更新中/已更新/日志）。

**功能清单（全集）**
1. 下载：既有两阶段爬取（识别 → 候选选择 → 再下载）、引擎分片/续传/限速/书籍逻辑，未改。
2. 投屏：7 项工具矩阵（Deskreen/Sunshine/Moonlight/KDE Connect/scrcpy 外部程序 + pychromecast/pyatv 推送库），未改。
3. scrcpy 便携版安装接入：v5.2 win64 解压到 `%LOCALAPPDATA%\Programs\scrcpy\`，后端探测命中。
4. 插件注册表：8 个可更新组件（yt-dlp / gallery-dl / streamlink / scrapling / patchright / pychromecast / pyatv / scrcpy）。
5. 版本比对：pip 包走 PyPI JSON 比对当前解释器已装版本；portable 程序走 GitHub latest release 资产。
6. 手动升级：逐组件一键升级；pip 走 `sys.executable -m pip install --upgrade`，portable 下载 zip 解压替换。
7. 自动开关：auto 开启后检查到新版本自动安装；关闭则仅检查并提示；开关与上次检查时间持久化到 `web.json`。
8. 后台调度：距上次检查满 30 天自动检查一次；可手动「立即检查」。
9. 状态机与日志：组件六态（up-to-date / update-available / updating / updated / failed / unknown）+ 全程日志行，PC/手机双端 2 秒轮询反馈。
10. 打包规格：`plugin_updates` 加入 hiddenimports。

**新增**
- `app/plugin_updates.py`（新模块）：注册表 `PLUGINS`、状态机 `_state`、`status/check_now/upgrade/set_auto/start_scheduler/load_persisted/set_persist`；`pip` 与 `portable` 两类升级路径；仅用标准库（urllib/zipfile/subprocess/importlib.metadata），不引入新第三方后端依赖。
- 后端 `app/server.py`：import 模块；`STATE.updates` 段；启动回填 `load_persisted`、注入持久化回调；`start_scheduler()`；4 个路由 `GET /api/updates`、`POST /api/updates/check`、`POST /api/updates/upgrade`（body `{id}`）、`POST /api/updates/auto`（body `{on}`）。
- PC 前端：右栏「插件更新」卡片（`#updateBlock/#updateTag/#updateMeta/#updateAuto/#updateCheck/#updateList/#updateLog`）；`app.js` 新增 `initUpdates/loadUpdates/updateRow/scheduleUpdatesPoll/fmtTs/updateStateText`，启动流程挂载 `initUpdates()`；`style.css` 全套 `.update-*` 样式。
- 手机前端：`mobile.html` 投屏工具卡片后插入同款卡片（同名 id）；`mobile.js` 新增对应 `initUpdates/loadUpdates/updateRow/scheduleUpdatesPoll` 与事件绑定；`mobile.css` 补手机尺寸 `.update-*` 样式。
- 打包 `build_tools/mtdl.spec`：hiddenimports 增列 `plugin_updates`。

**变更**
- 无既有行为被修改；新增独立模块与独立路由，未改动既有下载/投屏/文件树交互。

**移除**
- 无。

**保持不变**
- 受保护引擎 `mtdl.py` / `mtdl_inspect.py` 零改动。
- 既有两阶段爬取流程、候选选择面板、播放器/书籍阅读/文件树交互未动。
- 既有投屏探测、库发现/推送路由与前端卡片未动。
- 传递依赖（curl_cffi/httpx/zeroconf/protobuf/aiohttp 等）不纳入自动升级，避免破坏兼容。

**修复**
- 检查阶段组件骨架为空 dict 时状态接口取 `id` 抛 `KeyError`：骨架写入含 id 信息，`status` 容错取 `c.get("id")`。
- GitHub 未认证 API 对 scrcpy 触发 403 限流：`_github_latest` 捕获 403 降级返回 `version:"unknown"` + 友好提示「GitHub 接口限流，稍后重试」，不抛异常；异常分支保留本地版本号。

**结构布局**
- 后端：`server.py` 路由段后段新增 updates 四路由；新模块单文件自包含。
- PC 前端：右栏「当前播放」块后接「插件更新」卡片；手机端：投屏视图「投屏工具」卡片后接「插件更新」卡片，再到「服务器」卡片。
- 骨架：`plugin_updates`（注册表/状态/调度/升级）→ `server.py`（注入+路由）→ 双端前端卡片（轮询渲染）。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `app/plugin_updates.py` | 不存在 | 新增 8 组件注册表 + 检查/升级/调度/状态机/日志 |
| `server.py` | 无 updates 段 | STATE 回填、持久化注入、start_scheduler、4 路由 |
| `app/web/app.js` | 无更新面板 | initUpdates 系列 + 启动挂载 |
| `app/web/style.css` | 无 `.update-*` | PC 全套更新卡片样式 |
| `app/web/mobile.html` | 投屏工具后直接服务器卡片 | 中间插入更新卡片 |
| `app/web/mobile.js` | 无更新面板 | 对应渲染/绑定/轮询 |
| `app/web/mobile.css` | 无 `.update-*` | 手机尺寸更新样式 |
| `build_tools/mtdl.spec` | hiddenimports 含 cast_libs | 增列 plugin_updates |

**产物清单**
- `app/plugin_updates.py` ｜ 新 ｜ 更新框架（约 370 行）。
- `app/server.py` ｜ 改 ｜ 注入 + 4 路由 + 调度启动。
- `app/web/index.html` ｜ 改 ｜ PC 更新卡片。
- `app/web/app.js` ｜ 改 ｜ 更新渲染/绑定/轮询。
- `app/web/style.css` ｜ 改 ｜ PC 更新样式。
- `app/web/mobile.html` ｜ 改 ｜ 手机更新卡片。
- `app/web/mobile.js` ｜ 改 ｜ 手机更新渲染/绑定/轮询。
- `app/web/mobile.css` ｜ 改 ｜ 手机更新样式。
- `build_tools/mtdl.spec` ｜ 改 ｜ hiddenimports 补 plugin_updates。

**入口与触发**
- PC：右栏「插件更新」卡片 → 立即检查 / 自动安装开关 / 逐组件「更新」。
- 手机：投屏视图「插件更新」卡片 → 同上。
- 后台：距上次检查满 30 天自动触发一次；无需用户操作。

**兼容性**
- 旧用法完全保留；新增路由与卡片不影响既有页面。打包版（PyInstaller frozen）pip 包无法原地升级，组件状态标注「打包版需重建 EXE」；portable 程序在打包版仍可走 GitHub 资产替换。

**迁移指引**
- 无破坏性变更；回退：覆盖回 v2.7.6.1 快照源码即可，本代无配置格式破坏（`web.json` 新增 `updates` 段，缺省自动补默认）。

**已知问题**
- 打包版 EXE/APK 尚未按新 spec 重建；在打包版下 pip 组件自动升级不生效，需重建后再验。
- GitHub 未认证接口有速率限制，scrcpy 等 portable 组件在限流时只能显示本地版本与重试提示。
- 真实 Chromecast/AirPlay 推送、外部程序调起配对、安卓手机 USB 调试就绪后的 `/api/phone` 复测，仍受环境限制未端到端验证（非本代代码缺陷）。

**未做 / 待办**
- 按新 spec 重建 EXE/APK 后复测打包版内更新链路。
- 真实设备环境下复测投屏发现/推送与 scrcpy 调起。
- gallery-dl/streamlink 在真实站点的端到端下载待实测。

**验收**
- [x] `node --check` app.js / mobile.js 通过；`py_compile` 后端模块通过。
- [x] `/`、`/m`、`/api/state`、`/api/updates`、`/api/tv/list`、`/api/cast/devices?protocol=chromecast`、`/api/phone` 均 200；静态资源下发含 `initUpdates/updateRow`。
- [x] 真实检查：8 组件全部比对成功（yt-dlp 2026.12.12、gallery-dl 1.32.23、streamlink 8.6.3、scrapling 0.5.4、patchright 1.64.4、pychromecast 14.1.1、pyatv 0.18.0、scrcpy 5.2，均 up-to-date），日志逐条反馈完整；auto 开关持久化到 `web.json`。

## v2.7.8 · 2026-12-26 · 自动路由置顶 Scrapling + 扫码打开 PC 同款界面（可缩放）

**动机**：用户反馈自动路由线路清单里缺 Scrapling，要求列入并置顶；同时手机扫码后看到的是精简移动版，要求与电脑端界面一致、仅可缩放。

**功能清单（全集）**
1. 下载/识别既有链路、两阶段流程、分片/续传/限速/书籍逻辑，未改。
2. 投屏工具矩阵、库推送、插件自动更新面板，未改。
3. 自动路由下拉（PC + 手机）新增 Scrapling 项，排在「自动路由」之后最顶部。
4. Scrapling 后端映射：作为侦察/渲染层选项，不向引擎传非法 `--engine`，回退自动路由；识别阶段继续强制 `--render` 优先走 Scrapling。
5. 扫码/USB/局域网打开手机时，直达 PC 首页（不再跳精简移动页），界面与电脑端一致，viewport 允许双指缩放。
6. PC 首页支持 `?path=...` 直达打开对应文件，兼容旧 `/m?path=` 直达。
7. `/m` 路由与 mobile.html/mobile.js 保留备用，未删除。

**新增**
- 前端下拉：`index.html`、`mobile.html` 在 auto 之后新增 `<option value="scrapling">Scrapling 反爬侦察（优先）</option>`。
- PC 首页 `app.js`：移除启动时按手机 UA 强制 `location.replace('/m')` 的跳转；`boot` 加载文件树后按 `?path=` 用 `findNode/revealInTree/openFile` 直达播放。
- `index.html`：viewport 改为 `width=device-width, initial-scale=1, maximum-scale=5, user-scalable=yes`。
- 二维码/打开链接：`app.js` `setLanTarget` 与 `server.py` 手机打开 `tail` 由 `/m?path=` 改为 `/?path=`。
- 后端 `server.py` `_item_cmd`：engine 为 `scrapling` 时不附加 `--engine`（引擎 choices 仅 ytdlp/gallery-dl/streamlink/aria2/http），回退 auto 路由。

**变更**
- 原 手机 UA 访问 `/` 强制跳 `/m` → 现 保留 PC 同款界面，仅 viewport 可缩放；`/m` 仍可手动访问备用。
- 原 二维码/USB/局域网链接指向 `/m?path=` → 现 指向 `/?path=`。

**移除**
- 无（mobile 版页面与路由保留备用）。

**保持不变**
- 受保护引擎 `mtdl.py` / `mtdl_inspect.py` 零改动（P22 未触碰 download/probe/links/doctor/book 既有逻辑）。
- 识别命令 `_run_inspect` 仍固定 `--render`；下载引擎 choices、分类与既有线路行为未改。
- 既有文件树、播放器、书籍阅读、投屏、插件更新交互未回退。

**修复**
- 避免下拉选 Scrapling 时把引擎不认识的 `--engine scrapling` 传入导致 argparse 报错：后端在拼装命令前把 `scrapling` 归为侦察层、回退 auto。

**结构布局**
- PC 端：三栏桌面布局不变；手机浏览器打开同一 `index.html`，窄屏下 flex 自适应压缩，双指可缩放。
- 入口：PC 右栏/手机投屏视图的引擎下拉；扫码直达 PC 首页文件列表或指定文件。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `index.html` 引擎下拉 | auto → ytdlp/… | auto → scrapling → ytdlp/… |
| `mobile.html` 引擎下拉 | auto → ytdlp/… | auto → scrapling → ytdlp/… |
| `app.js` boot | 手机 UA 跳 `/m` | 不跳转；补 `?path=` 直达 |
| `index.html` viewport | `width=device, initial-scale=1` | 加 `maximum-scale=5, user-scalable=yes` |
| `app.js` setLanTarget | `/m?path=` | `/?path=` |
| `server.py` 手机打开 tail | `m?path=` | `?path=` |
| `server.py` `_item_cmd` | 非 auto 即传 `--engine` | scrapling 排除，回退 auto |

**产物清单**
- `app/web/index.html` ｜ 改 ｜ 下拉置顶 Scrapling + viewport 缩放。
- `app/web/mobile.html` ｜ 改 ｜ 下拉置顶 Scrapling。
- `app/web/app.js` ｜ 改 ｜ 移除 /m 跳转 + `?path=` 直达 + 二维码根路径。
- `app/server.py` ｜ 改 ｜ 手机打开根路径 + scrapling 安全映射。
- `app/web/mobile.js` / `mobile.css` ｜ 未改（mobile 版备用保留）。

**入口与触发**
- 引擎下拉选「Scrapling 反爬侦察（优先）」；手机扫码/USB/局域网打开 PC 首页。

**兼容性**
- 旧 `/m?path=` 链接与 `/m` 页面仍可访问；PC 首页新 `?path=` 与旧直达参数兼容。打包版需重建 EXE 后才内置本次前端改动。

**迁移指引**
- 无破坏性变更；回退：覆盖回 v2.7.7 快照源码即可。

**已知问题**
- PC 三栏在手机窄屏按 device-width 压缩显示，文字偏小，需双指缩放查看；未做移动端重排（按用户要求保持桌面同款、可缩放）。
- Scrapling 在本工具为侦察/渲染层，最终下载仍由自动路由选 yt-dlp/gallery-dl/streamlink/aria2/内置分片；下拉项不代表独立下载器。

**未做 / 待办**
- 打包版 EXE/APK 按新 spec 重建后，复测手机扫码 PC 界面与 Scrapling 选项。
- 真实站点端到端下载、Chromecast/AirPlay 与外部设备实测仍受环境限制。

**验收**
- [x] `node --check` app.js / mobile.js 通过；`py_compile` server.py 通过。
- [x] `/`、`/m`、`/api/state`、`/api/files`、`/api/updates`、两个库发现接口均 200；经局域网 IP 192.168.10.101 访问 `/`、`/static/app.js` 200。
- [x] 下发校验：app.js 不再含 `location.replace('/m')`、含 `URLSearchParams(location.search)` 直达；首页含 `value="scrapling"` 与 `user-scalable=yes`。

## v2.7.9 · 2026-12-27 · 插件更新面板迁入顶部抽屉（爬虫 / 投屏分组）

**动机**：用户要求每个插件保留独立手动更新按钮、识别到上游新版本时按钮提示、点击即拉取原仓库最新版；同时把所有更新按钮统一分类，按「爬虫」「投屏」两组收纳到顶部抽屉，不再散落在右栏卡片。

**功能清单（全集）**
1. 既有更新框架：逐组件手动更新、新版本提示、点击升级、自动安装开关、立即检查、更新日志、30 天后台轮询，全部保留未改。
2. 后端注册表为 8 个可更新组件补 `category`（`crawler` / `cast`），状态接口随组件下发。
3. 更新面板从 PC 右栏卡片、手机投屏视图卡片，迁移到顶栏入口打开的顶部抽屉；抽屉内按「爬虫 / 解析线路」「投屏 / 推送线路」两组分组渲染。
4. 顶栏入口按钮带新版本红点（计数），有可更新组件时点亮。
5. PC 与手机端同步实现抽屉开合：入口切换、关闭按钮、点遮罩关闭。

**新增**
- 后端 `plugin_updates.py`：PLUGINS 每项加 `category`；`_component_view` 与 `status()` 占位骨架透传 `category`（缺省 `crawler`）。
- PC `index.html`：顶栏新增 `#updateMenuBtn` 入口（含 `#updateMenuBadge` 红点）；页面末尾新增 `#updateDrawer` 抽屉，含 `#updateListCrawler` / `#updateListCast` 两组容器、`#updateTag`/`#updateMeta`/`#updateAuto`/`#updateCheck`/`#updateClose`/`#updateLog`。
- PC `app.js`：`loadUpdates` 按 `category` 分组填充两组、入口红点计数；`initUpdates` 绑定抽屉开合（菜单切换 / 关闭 / 点遮罩关闭）。
- PC `style.css`：`.upd-menu-btn`/`.upd-menu-dot`、`.upd-drawer`/`.upd-panel`/`.upd-head`/`.upd-tools`/`.upd-groups`/`.upd-group`/`.upd-group-title` 与滑入动画。
- 手机 `mobile.html`：顶栏 `#updateMenuBtn` 入口；新增 `#updateDrawer`（复用 `.mask/.sheet`）两组容器；旧更新卡片移除。
- 手机 `mobile.js`：`loadUpdates` 分组 + 红点；`initUpdates` 抽屉开合。
- 手机 `mobile.css`：`.top-actions`、`.upd-menu-dot`、`.upd-tools-row`、`.upd-group`/`.upd-group-title`。

**变更**
- 原 右栏 `#updateBlock` 更新卡片 → 现 顶部抽屉内分组面板；旧扁平单列表 `#updateList` 拆为 `#updateListCrawler` / `#updateListCast`。
- 分类归属：爬虫 = yt-dlp / gallery-dl / streamlink / scrapling / patchright；投屏 = pychromecast / pyatv / scrcpy。

**移除**
- PC 右栏旧更新卡片整块；手机投屏视图旧更新卡片整块；前端对旧 `#updateList`（无后缀）的引用。

**保持不变**
- 受保护引擎 `mtdl.py` / `mtdl_inspect.py` 零改动（SHA1 与基线一致：`7337DE0E…`、`959151AB…`）。
- 升级链路：pip 包走当前解释器 `pip install --upgrade`；portable（scrcpy）走 GitHub latest release 资产下载解压替换；打包版仍标注「需重建 EXE」。
- 状态机六态（up-to-date / update-available / updating / updated / failed / unknown）、日志上限 200 条、自动开关行为未改。

**修复**
- 无缺陷修复；本轮为 UI 组织与分组重构。

**结构布局**
- PC：顶栏右侧入口按钮；点击从顶部滑出居中抽屉，两组纵向排列，日志在底部。
- 手机：顶栏更新图标（红点）；点击弹出底部 sheet 抽屉，两组纵向排列。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `plugin_updates.py` 注册表 | 无 category | 每项补 crawler/cast |
| `index.html` | 右栏 `#updateBlock` | 顶栏入口 + `#updateDrawer` 两组 |
| `app.js` loadUpdates | 单列表 `#updateList` | 分组 `#updateListCrawler/Cast` + 红点 |
| `app.js` initUpdates | 仅检查/自动绑定 | 补抽屉开合事件 |
| `mobile.html` | 投屏视图更新卡片 | 顶栏入口 + `#updateDrawer` 两组 |
| `mobile.js` loadUpdates/initUpdates | 单列表 | 分组 + 红点 + 抽屉开合 |
| `style.css`/`mobile.css` | 仅 `.update-*` 行内样式 | 补抽屉、入口、分组样式 |

**产物清单**
- `app/plugin_updates.py` ｜ 改 ｜ 组件分类字段。
- `app/web/index.html` ｜ 改 ｜ 入口按钮 + 抽屉分组骨架。
- `app/web/app.js` ｜ 改 ｜ 分组渲染 + 红点 + 抽屉开合。
- `app/web/style.css` ｜ 改 ｜ 抽屉与分组样式。
- `app/web/mobile.html` ｜ 改 ｜ 入口 + 抽屉分组骨架。
- `app/web/mobile.js` ｜ 改 ｜ 分组渲染 + 红点 + 抽屉开合。
- `app/web/mobile.css` ｜ 改 ｜ 抽屉与分组样式。

**入口与触发**
- PC：顶栏「插件更新」按钮；手机：顶栏 ⬆ 图标。抽屉内点某组件「更新」按钮即拉取上游最新版。

**兼容性**
- 既有 `/api/updates`、`/api/updates/check`、`/api/updates/upgrade`、`/api/updates/auto` 接口契约不变；新增字段 `category` 为附加字段，旧前端忽略不影响。打包版需重建 EXE 后才内置本次前端改动。

**迁移指引**
- 无破坏性变更；回退：覆盖回 v2.7.8 快照源码即可。

**已知问题**
- 抽屉为纯前端开合，真实新版本提示依赖上游 PyPI/GitHub 可达；GitHub 未认证 403 限流时 portable 组件降级 `unknown` 并提示稍后重试（既有行为）。

**未做 / 待办**
- 打包版 EXE/APK 按新 spec 重建后，复测抽屉分组与入口红点。
- 真实 Chromecast/AirPlay、外部程序配对、真实站点端到端下载仍受环境限制，待设备就绪实测。

**验收**
- [x] `node --check` app.js / mobile.js 通过；`py_compile` plugin_updates.py / server.py 通过。
- [x] `/`、`/m`、`/api/state`、`/api/files`、`/api/updates` 均 200。
- [x] 下发校验：接口 8 组件 category = 5 crawler + 3 cast；PC 与手机页均含 `updateDrawer`/`updateMenuBtn`/`updateListCrawler`/`updateListCast`；无旧 `#updateList` 残留。
- [x] 引擎 `mtdl.py` SHA1 `7337DE0EFAA3C357172A129B14283BB61C214B87`、`mtdl_inspect.py` `959151ABDB2F40FFC13ED20E098405F54A89D928`，未改动。

## v2.7.10 · 2026-12-27 · GitHub 账号联动（令牌粘贴 + 预留 OAuth 回调）

**动机**：GitHub 未认证接口有 60 次/小时限流，portable 组件（scrcpy）查询 release 易被 403 降级；用户要求增加 GitHub 账号联动，点更新时可触发网页授权登录。账号与凭证全部使用**用户自己的**，不读取、不复用助手侧连接器已登录身份。

**功能清单（全集）**
1. 既有插件更新框架、分类抽屉、逐组件升级/提示/日志/自动开关，未改。
2. 两种授权方式并存：
   - **个人令牌（PAT）粘贴**：抽屉内打开 GitHub 令牌生成页（public_repo 只读），粘贴令牌后端校验 `/user` 后保存，立即可用。
   - **标准 OAuth 一键回调（骨架预留）**：用户在抽屉内填自己的 OAuth App `client_id/secret` 后，`/api/github/oauth/start` 生成授权 URL，`/api/github/oauth/callback` 用 code 换 token 并校验；未配置凭证时返回明确提示，不报错。
3. 后端调 `api.github.com` 自动带 `Authorization: Bearer <token>`；令牌失效 401 给出「重新授权」提示。
4. 账号区展示头像/登录名/令牌掩码，可退出登录；GitHub 线路（portable）未授权时点升级先提示先授权。
5. 令牌与 OAuth 凭证仅存本地 `web.json`，不写日志、不下发完整值，前端只显示掩码。

**新增**
- `plugin_updates.py`：`_state.github`（token/login/name/avatar_url/client_id/client_secret）；`_request_headers()` 为 GitHub 请求带 Bearer；`set_github_token/clear_github_token/set_oauth_app/oauth_start_url/exchange_oauth_code/github_status`；持久化 `github_token/github_client_id/github_client_secret`；`status()` 顶层 `github` 字段；401 失效分支。
- `server.py`：`/api/github/login`、`/api/github/logout`、`/api/github/oauth-app`（POST）；`/api/github/oauth/start`、`/api/github/oauth/callback`（GET，302 回跳前端带 `?github=authorized|failed`）；`_oauth_redirect_uri/_redirect` 辅助；配置读写补三个 GitHub 字段。
- PC/手机抽屉：GitHub 账号卡（未授权令牌粘贴 + 新建令牌 + 一键授权 + 可折叠 OAuth 凭证配置；已授权头像/登录名/掩码/退出）；`renderGithub` 渲染、事件绑定、回调结果 toast、未授权升级拦截。

**变更**
- `_http_get` 改为按目标 host 注入鉴权头；`_persist` 统一为 `_persist_all()`，避免持久化丢 GitHub 字段。
- 未配置 OAuth 凭证时「一键授权」按钮禁用并提示；令牌粘贴始终可用。

**移除**
- 无。

**保持不变**
- 受保护引擎 `mtdl.py` / `mtdl_inspect.py` 零改动（SHA1 与基线一致）。
- 升级链路、状态机、日志、30 天调度、打包版标注未改；不引入新第三方后端依赖（标准库 urllib）。
- 不接入助手侧连接器身份；本地后端独立鉴权。

**安全**
- token/client_secret 仅落本地 `%USERPROFILE%\.mtdl\web.json`；`_log` 只记登录名不记令牌；`github_status()` 只返回 `authed/login/name/avatar_url/masked/oauth_configured`，不回传令牌；前端不存储明文令牌。

**逐项改动**
| 位置 | 改动前 | 改动后 |
| --- | --- | --- |
| `plugin_updates.py` | 无 GitHub 鉴权 | 令牌/OAuth 状态、校验、脱敏、持久化、Bearer 头 |
| `server.py` | 4 个 updates 路由 | 新增 5 个 github 路由 + 配置字段 |
| `index.html`/`mobile.html` | 抽屉无账号区 | 账号卡（PAT + OAuth 入口 + 凭证折叠） |
| `app.js`/`mobile.js` | 升级直接调接口 | renderGithub 渲染/事件/回调 toast/未授权拦截 |
| `style.css`/`mobile.css` | 无账号卡样式 | 账号卡、头像、按钮、禁用态样式 |

**产物清单**
- `app/plugin_updates.py` ｜ 改 ｜ 鉴权状态与 OAuth 骨架。
- `app/server.py` ｜ 改 ｜ GitHub 路由与配置持久化。
- `app/web/index.html` / `app.js` / `style.css` ｜ 改 ｜ PC 账号区。
- `app/web/mobile.html` / `mobile.js` / `mobile.css` ｜ 改 ｜ 手机账号区。

**入口与触发**
- 更新抽屉 → 「GitHub 账号」卡：粘贴令牌点授权；或填 OAuth 凭证后点「一键授权」跳转 GitHub；已授权后退出登录。

**兼容性**
- 既有 `/api/updates` 等接口契约不变，`github` 为附加字段；未配置/未授权行为与旧版一致（匿名限流降级）。打包版需重建 EXE 后内置本次前端改动。

**已知问题 / 限制**
- 标准 OAuth 一键回调需要用户自己在 GitHub 注册 OAuth App 并填入 client_id/secret；未填时一键授权不可用，PAT 粘贴可独立闭环。
- 回调固定回跳前端 `/`；手机侧若从 `/m` 进入，回跳后落到 PC 首页（与 v2.7.8 扫码直达一致）。
- 真实 OAuth 换 token、真实账号授权与 release 资产拉取需用户填入自己凭证/令牌后实测。

**未做 / 待办**
- 用户提供自己的 OAuth App 凭证后，联调一键授权完整回调；PAT 真实授权后复测 scrcpy release 拉取是否解除限流。
- 打包版重建后复测抽屉账号区。

**验收**
- [x] `node --check` app.js / mobile.js；`py_compile` plugin_updates.py / server.py 通过。
- [x] `/`、`/m`、`/api/updates`、`/api/github/oauth/start` 200；`/api/updates` 含 `github` 字段（authed/login/name/avatar_url/masked/oauth_configured）。
- [x] 空令牌 400「令牌为空」；假令牌 401「无效或无权限」且不落盘；保存测试凭证后 `oauth_configured=true`、start 生成含回调地址与 `public_repo` scope 的授权 URL；清空后恢复未配置。
- [x] 本地 `web.json` 无测试令牌/secret 残留；PC/手机页账号节点下发齐全。
- [x] 引擎 SHA1 未改动。

## v2.7.10 发布记录 · 2026-12-27 · 成品包打包并发布 Release

**成品产物（仅走 Release 附件，不进源码树）**
- Windows：`MTDownloader.exe`（PyInstaller 6.22.3 单文件，Python 3.14.3，164.08 MB）。
- 安卓：`MTDownloader-2.7.10.apk`（AGP 9.1.0 / Gradle 9.3.1 / JDK21，minSdk 26 / target 36，versionCode 2710，0.65 MB，本地私有签名）。

**Release**
- 仓库：`jiakxiao/multi-thread-downloader`；tag `v2.7.10` → main HEAD `8d646d21a9`。
- 链接：https://github.com/jiakxiao/multi-thread-downloader/releases/tag/v2.7.10

**合规**
- 源码树无 EXE/APK/图标二进制/签名私钥；`keystore.properties`、`local.properties`、`*.keystore` 均本地 gitignore，远程与提交历史均无泄露。
- 外部依赖 `aria2c`/`ffmpeg`、渲染浏览器 `ms-playwright`、图标按 README 本地补齐。

**回退**：源码回退到 v2.7.10 之前提交；成品包以本 Release 附件为准，不随 clone 分发。

