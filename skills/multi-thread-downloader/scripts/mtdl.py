#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mtdl —— 多线程下载统一入口（三层引擎）

  1) yt-dlp   站点解析 + HLS/DASH 分片并发（覆盖 1800+ 站点，最适合影视/音乐页）
  2) aria2c   HTTP 多连接、磁力、种子（有则用，加速直链与 BT）
  3) 内置     纯标准库 HTTP 分片，没有外部工具时的兜底

附加能力：
  links       从网页提取媒体/文件直链（可选 Scrapling 渲染与反爬）
  probe       只探测，不下载
  doctor      检查引擎安装情况

用法：
  mtdl "https://example.com/video" -d D:\\Downloads
  mtdl -i urls.txt -d D:\\Downloads -j 4
  mtdl "https://example.com/big.zip" -n 16
  mtdl "https://example.com/page" --mp3
  mtdl links "https://example.com/page" --json
  mtdl doctor

合规边界：只下载你有权获取的内容。不处理 DRM、付费墙或会员专享内容，
不用于绕过登录或付费限制。
"""

import argparse
import concurrent.futures as cf
import hashlib
import html as htmllib
import json
import os
import queue
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

VERSION = "2.1.0"
CHUNK = 256 * 1024
MIN_PART = 1 * 1024 * 1024
MAX_PARTS = 512
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

# 直接当文件下载的扩展名（走 aria2 / 内置分片）
FILE_EXTS = {
    ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".dmg", ".exe", ".msi",
    ".pdf", ".epub", ".mobi", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".apk",
    ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".ts", ".m4v", ".mpg", ".mpeg",
    ".mp3", ".flac", ".wav", ".aac", ".m4a", ".ogg", ".opus", ".wma", ".ape",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff", ".svg",
    ".ttf", ".otf", ".woff", ".woff2", ".srt", ".ass", ".vtt", ".csv", ".json", ".txt",
}
# 交给 yt-dlp 处理的流清单
STREAM_EXTS = {".m3u8", ".m3u", ".mpd", ".f4m", ".ism"}


# ------------------------------------------------------------------ 基础工具


def which(name):
    return shutil.which(name)


def find_ffmpeg():
    """找 ffmpeg：优先 PATH，其次 imageio-ffmpeg 自带的静态版（够做无损重封装/转码）。"""
    exe = which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    return None


def ytdlp_prefix():
    """yt-dlp 命令前缀：打包版走 exe 自带子命令；源码版优先 PATH 里的 yt-dlp，其次 python -m yt_dlp。"""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--ytdlp"]
    exe = which("yt-dlp")
    if exe:
        return [exe]
    try:
        import importlib.util
        if importlib.util.find_spec("yt_dlp") is not None:
            return [sys.executable, "-m", "yt_dlp"]
    except Exception:
        pass
    return None


def is_mpegts(path):
    """MPEG-TS 容器：188 字节一个同步包，包首字节固定为 0x47。"""
    try:
        with open(path, "rb") as f:
            head = f.read(1024)
    except OSError:
        return False
    return len(head) > 400 and head[0] == 0x47 and head[188] == 0x47 and head[376] == 0x47


def postprocess_media(dir_path, since, log):
    """把 yt-dlp 原生 HLS 下载得到的 MPEG-TS 流（扩展名可能写成 .mp4）无损重封装为标准 MP4。

    浏览器 <video> 只认 MP4 容器、不认 MPEG-TS；不重封装就会出现「格式不支持 / 媒体加载失败」。
    只做 -c copy 重封装，不重新编码，画质与音质不变。
    """
    if not os.path.isdir(dir_path):
        return
    ffmpeg = None
    for name in sorted(os.listdir(dir_path)):
        path = os.path.join(dir_path, name)
        if not os.path.isfile(path):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext not in (".mp4", ".ts", ".m4v", ".mov"):
            continue
        try:
            if os.path.getmtime(path) < since - 2:
                continue
        except OSError:
            continue
        if not is_mpegts(path):
            continue
        if not ffmpeg:
            ffmpeg = find_ffmpeg()
        if not ffmpeg:
            log.warn("检测到 MPEG-TS 封装但找不到 ffmpeg，浏览器可能无法播放：%s" % name)
            continue
        stem, _ = os.path.splitext(path)
        target = path if ext == ".mp4" else stem + ".mp4"
        tmp = stem + ".mtdl-remux.mp4"
        cmd = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
               "-i", path, "-map", "0:v:0?", "-map", "0:a:0?", "-c", "copy",
               "-movflags", "+faststart", "-f", "mp4", tmp]
        log.info("检测到 MPEG-TS 流，正在无损封装为 MP4：%s" % name)
        rc = subprocess.call(cmd)
        if rc != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) <= 0:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            log.warn("重封装失败（退出码 %s），保留原文件：%s" % (rc, name))
            continue
        os.replace(tmp, target)
        if os.path.abspath(target) != os.path.abspath(path):
            try:
                os.remove(path)
            except OSError:
                pass
        log.info("已转为标准 MP4：%s" % os.path.basename(target))


# 这些环境变量指向的代理若没在监听（常见于关掉 VPN 后残留 127.0.0.1:7890），
# urllib 和 yt-dlp 都会一直连接失败。探测端口，把坏的直接丢掉，好的保留。
_PROXY_VARS = ("http_proxy", "https_proxy", "all_proxy", "ftp_proxy")


def proxy_reachable(proxy_url, timeout=0.35):
    try:
        url = proxy_url if "://" in proxy_url else "http://" + proxy_url
        u = urllib.parse.urlparse(url)
        host = u.hostname
        port = u.port or (443 if u.scheme == "https" else 80)
        if not host:
            return False
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def sanitize_proxy_env(verbose=False):
    """清掉失效的代理环境变量，返回被清掉的变量名列表。"""
    removed = []
    for name in list(os.environ):
        if name.lower() not in _PROXY_VARS:
            continue
        val = (os.environ.get(name) or "").strip()
        if not val or not proxy_reachable(val):
            os.environ.pop(name, None)
            removed.append(name)
    if removed and verbose:
        sys.stderr.write("[提示] 已忽略不可用的代理设置：%s\n" % ", ".join(removed))
    return removed


def proxies_left():
    return any((os.environ.get(n) or "").strip() for n in _PROXY_VARS)


def decode_html(raw, charset=None):
    """按 header / meta charset / 常见编码依次解码 HTML 字节。"""
    if not charset:
        m = re.search(rb'<meta[^>]+charset=["\']?\s*([\w-]+)', raw[:4096], re.I)
        if m:
            charset = m.group(1).decode("ascii", "ignore")
    for enc in ([charset] if charset else []) + ["utf-8", "gb18030", "big5"]:
        if not enc:
            continue
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def fetch_page_text(http, url, limit=8 * 1024 * 1024):
    """抓网页并解码，返回 (html_text, final_url)。"""
    with http.open_retry(url) as r:
        raw = r.read(limit)
        charset = r.headers.get_content_charset()
        final = r.geturl()
    return decode_html(raw, charset), final


def human(n):
    if n is None:
        return "?"
    units = ["B", "KB", "MB", "GB", "TB"]
    f = float(n)
    for u in units:
        if f < 1024 or u == units[-1]:
            return ("%.0f%s" % (f, u)) if u == "B" else ("%.1f%s" % (f, u))
        f /= 1024.0


def fmt_time(sec):
    if sec is None or sec < 0 or sec > 86400 * 9:
        return "--:--"
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return "%02d:%02d:%02d" % (h, m, s) if h else "%02d:%02d" % (m, s)


def parse_rate(text):
    if not text:
        return 0
    m = re.match(r"^\s*([\d.]+)\s*([kKmMgG]?)\s*[bB]?\s*$", str(text))
    if not m:
        raise SystemExit("限速格式无法识别：%r（示例：5M、800K）" % text)
    return int(float(m.group(1)) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2).lower()])


_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | \
            {"LPT%d" % i for i in range(1, 10)}


def safe_name(name, default="download"):
    name = urllib.parse.unquote(name or "").strip()
    name = _ILLEGAL.sub("_", name).strip(" .")
    if not name:
        return default
    stem, ext = os.path.splitext(name)
    if stem.upper() in _RESERVED:
        stem = "_" + stem
    return stem[:150] + ext


class Log:
    def __init__(self, quiet=False):
        self.quiet = quiet
        self.lock = threading.Lock()

    def _write(self, prefix, msg):
        with self.lock:
            sys.stderr.write(prefix + msg + "\n")
            sys.stderr.flush()

    def info(self, msg):
        if not self.quiet:
            self._write("", msg)

    def warn(self, msg):
        if not self.quiet:
            self._write("[警告] ", msg)

    def error(self, msg):
        self._write("[错误] ", msg)

    def ok(self, msg):
        self._write("[完成] ", msg)


# ------------------------------------------------------------------ 进度（内置引擎）


class Task:
    def __init__(self, name, total):
        self.name, self.total, self.done = name, total or 0, 0
        self.lock = threading.Lock()

    def add(self, n):
        with self.lock:
            self.done += n

    def snap(self):
        with self.lock:
            return self.done, self.total


class Board:
    def __init__(self, enabled=True):
        self.enabled = enabled
        self.tasks = []
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self.speed = 0.0
        self._last_done, self._last_t = 0, time.monotonic()
        self._tty = bool(getattr(sys.stdout, "isatty", lambda: False)())

    def add(self, name, total):
        t = Task(name, total)
        with self.lock:
            self.tasks.append(t)
        return t

    def clear(self):
        with self.lock:
            self.tasks.clear()

    def remove(self, task):
        with self.lock:
            if task in self.tasks:
                self.tasks.remove(task)

    def start(self):
        if self.enabled and not self._thread:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.2)
            self._thread = None
        if self.enabled and self._tty:
            sys.stdout.write("\r" + " " * 78 + "\r")
            sys.stdout.flush()

    def _loop(self):
        interval = 0.4 if self._tty else 1.0
        while not self._stop.wait(interval):
            self.render()

    def render(self):
        with self.lock:
            tasks = list(self.tasks)
        if not tasks:
            return
        done = sum(t.snap()[0] for t in tasks)
        total = sum(t.snap()[1] for t in tasks)
        now = time.monotonic()
        dt = now - self._last_t
        if dt > 0:
            inst = (done - self._last_done) / dt
            self.speed = inst if self.speed == 0 else self.speed * 0.7 + inst * 0.3
            self._last_done, self._last_t = done, now
        if len(tasks) == 1 and tasks[0].total:
            name = os.path.basename(tasks[0].name)
            if len(name) > 30:
                name = name[:14] + "..." + name[-13:]
            d, t = tasks[0].snap()
            filled = int(24 * d / t)
            line = " %-30s [%s%s] %5.1f%% %s/%s %s/s ETA %s" % (
                name, "#" * filled, "-" * (24 - filled), d * 100.0 / t,
                human(d), human(t), human(self.speed),
                fmt_time((t - d) / self.speed if self.speed > 0 else None))
        else:
            line = " [%d 个任务] 总 %s %s/s" % (len(tasks), human(done), human(self.speed))
        if self._tty:
            sys.stdout.write("\r" + line.ljust(78))
        else:
            sys.stdout.write(line + "\n")
        sys.stdout.flush()


# ------------------------------------------------------------------ HTTP


class HttpClient:
    def __init__(self, args):
        self.timeout = getattr(args, "timeout", 20)
        self.retry = max(0, getattr(args, "retry", 3))
        self.headers = {"User-Agent": getattr(args, "ua", None) or DEFAULT_UA,
                        "Accept": "*/*", "Accept-Encoding": "identity"}
        if getattr(args, "referer", None):
            self.headers["Referer"] = args.referer
        if getattr(args, "cookie", None):
            self.headers["Cookie"] = args.cookie
        for item in getattr(args, "header", None) or []:
            if ":" in item:
                k, v = item.split(":", 1)
                self.headers[k.strip()] = v.strip()
        rate = parse_rate(getattr(args, "limit_rate", None))
        self.limiter = RateLimiter(rate) if rate else None
        self.ctx = ssl.create_default_context()
        if getattr(args, "insecure", False):
            self.ctx.check_hostname = False
            self.ctx.verify_mode = ssl.CERT_NONE
        # 显式构造 opener：有可用代理才走代理；没有就强制直连（不让 urllib 回落到系统注册表里
        # 那个同样可能已失效的代理）
        handlers = [urllib.request.HTTPSHandler(context=self.ctx)]
        handlers.append(urllib.request.ProxyHandler() if proxies_left() else urllib.request.ProxyHandler({}))
        self.opener = urllib.request.build_opener(*handlers)

    def open(self, url, headers=None, method="GET"):
        hdrs = dict(self.headers)
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, headers=hdrs, method=method)
        return self.opener.open(req, timeout=self.timeout)

    def open_retry(self, url, headers=None, method="GET", retry=None):
        retry = self.retry if retry is None else retry
        delay = 1.0
        for attempt in range(retry + 1):
            try:
                return self.open(url, headers, method)
            except urllib.error.HTTPError as e:
                if e.code in (408, 425, 429, 500, 502, 503, 504) and attempt < retry:
                    try:
                        e.close()
                    except Exception:
                        pass
                    time.sleep(delay)
                    delay = min(delay * 2, 15)
                    continue
                raise
            except Exception:
                if attempt < retry:
                    time.sleep(delay)
                    delay = min(delay * 2, 15)
                    continue
                raise


class RateLimiter:
    def __init__(self, rate):
        self.rate, self.tokens = float(rate), float(rate)
        self.lock, self.last = threading.Lock(), time.monotonic()

    def consume(self, n):
        if not self.rate:
            return
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.rate, self.tokens + (now - self.last) * self.rate)
                self.last = now
                if self.tokens >= n:
                    self.tokens -= n
                    return
                wait = (n - self.tokens) / self.rate
            time.sleep(min(max(wait, 0.001), 0.2))


class Probe:
    def __init__(self):
        self.url = self.final_url = ""
        self.size = None
        self.ranges = False
        self.filename = None
        self.content_type = ""
        self.status = 0

    def as_dict(self):
        return {"url": self.url, "final_url": self.final_url, "filename": self.filename,
                "size": self.size, "size_human": human(self.size),
                "accept_ranges": self.ranges, "content_type": self.content_type,
                "status": self.status}


def name_from_disposition(headers):
    cd = headers.get("Content-Disposition")
    if not cd:
        return None
    m = re.search(r"filename\*\s*=\s*([^;]+)", cd, re.I)
    if m:
        val = m.group(1).strip().strip('"')
        if "''" in val:
            charset, _, raw = val.partition("''")
            try:
                return urllib.parse.unquote(raw, encoding=charset or "utf-8")
            except Exception:
                return urllib.parse.unquote(raw)
        return urllib.parse.unquote(val)
    m = re.search(r'filename\s*=\s*"([^"]+)"', cd, re.I) or \
        re.search(r"filename\s*=\s*([^;]+)", cd, re.I)
    return m.group(1).strip().strip('"') if m else None


def name_from_url(url):
    base = os.path.basename(urllib.parse.urlparse(url).path.rstrip("/"))
    return safe_name(base) if base else None


def probe(http, url):
    p = Probe()
    p.url = p.final_url = url
    try:
        with http.open_retry(url, method="HEAD", retry=1) as r:
            p.status = r.status
            p.final_url = r.geturl()
            h = r.headers
            p.content_type = (h.get("Content-Type") or "").split(";")[0].strip().lower()
            cl = h.get("Content-Length")
            if cl and cl.isdigit():
                p.size = int(cl)
            if "bytes" in (h.get("Accept-Ranges") or "").lower():
                p.ranges = True
            p.filename = name_from_disposition(h)
    except Exception:
        pass
    try:
        with http.open_retry(url, headers={"Range": "bytes=0-0"}, retry=1) as r:
            p.status = r.status
            p.final_url = r.geturl()
            h = r.headers
            if not p.content_type:
                p.content_type = (h.get("Content-Type") or "").split(";")[0].strip().lower()
            if r.status == 206:
                p.ranges = True
                m = re.search(r"/\s*(\d+)", h.get("Content-Range") or "")
                if m:
                    p.size = int(m.group(1))
            if not p.filename:
                p.filename = name_from_disposition(h)
    except urllib.error.HTTPError as e:
        p.status = e.code
        try:
            e.close()
        except Exception:
            pass
        if e.code == 404:
            raise RuntimeError("地址不存在（404）：%s" % url)
        if e.code in (401, 403):
            raise RuntimeError("没有权限（%d），可能需要 --referer / --cookie：%s" % (e.code, url))
    except Exception as e:
        raise RuntimeError("连接失败：%s（%s）" % (url, e))
    return p


# ------------------------------------------------------------------ 内置分片引擎


def part_len(i, part_size, size):
    return max(0, min(size, i * part_size + part_size) - i * part_size)


def fetch_part(http, url, path, start, length, prog, log):
    have = os.path.getsize(path) if os.path.exists(path) else 0
    if have > length:
        with open(path, "r+b") as f:
            f.truncate(0)
        have = 0
    if have == length:
        return
    if have:
        prog.add(have)
    attempt = 0
    while have < length:
        end = start + length - 1
        try:
            with http.open_retry(url, headers={"Range": "bytes=%d-%d" % (start + have, end)},
                                 retry=0) as r:
                if r.status != 206:
                    raise RuntimeError("服务器未按 Range 返回（HTTP %d）" % r.status)
                with open(path, "ab" if have else "wb") as f:
                    while have < length:
                        chunk = r.read(min(CHUNK, length - have))
                        if not chunk:
                            raise IOError("连接提前结束")
                        f.write(chunk)
                        have += len(chunk)
                        prog.add(len(chunk))
                        if http.limiter:
                            http.limiter.consume(len(chunk))
            attempt = 0
        except Exception as e:
            if have >= length:
                break
            attempt += 1
            if attempt > max(1, http.retry + 1):
                raise RuntimeError("分片失败（重试 %d 次）：%s" % (attempt, e))
            log.warn("分片重试 %d：%s" % (attempt, e))
            time.sleep(min(2 ** attempt, 10))


def download_segmented(http, url, out_path, size, args, board, log):
    nthreads = max(1, min(args.threads, MAX_PARTS))
    nparts = max(1, min(MAX_PARTS, nthreads * 4))
    part_size = (size + nparts - 1) // nparts
    nparts = (size + part_size - 1) // part_size

    partsdir = out_path + ".mtdl.d"
    if os.path.isdir(partsdir):
        old = None
        try:
            with open(os.path.join(partsdir, "state.json"), "r", encoding="utf-8") as f:
                old = json.load(f)
        except Exception:
            pass
        if not old or old.get("size") != size or old.get("part_size") != part_size:
            shutil.rmtree(partsdir, ignore_errors=True)
    os.makedirs(partsdir, exist_ok=True)
    with open(os.path.join(partsdir, "state.json"), "w", encoding="utf-8") as f:
        json.dump({"url": url, "size": size, "part_size": part_size, "nparts": nparts}, f)

    prog = board.add(os.path.basename(out_path), size)
    pending = queue.Queue()
    for i in range(nparts):
        p = os.path.join(partsdir, "%05d.part" % i)
        exp = part_len(i, part_size, size)
        got = os.path.getsize(p) if os.path.exists(p) else 0
        if got > exp:
            with open(p, "r+b") as f:
                f.truncate(0)
            got = 0
        if got:
            prog.add(got)
        if got < exp:
            pending.put(i)

    errors = []
    lock = threading.Lock()

    def worker():
        while True:
            try:
                idx = pending.get_nowait()
            except queue.Empty:
                return
            try:
                fetch_part(http, url, os.path.join(partsdir, "%05d.part" % idx),
                           idx * part_size, part_len(idx, part_size, size), prog, log)
            except Exception as e:
                with lock:
                    errors.append(e)
                return

    threads = [threading.Thread(target=worker, daemon=True)
               for _ in range(min(nthreads, max(1, pending.qsize())))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    board.remove(prog)
    if errors:
        raise RuntimeError("有分片未完成：%s —— 原命令重跑可续传" % errors[0])

    tmp = out_path + ".mtdl.merge"
    with open(tmp, "wb") as w:
        for i in range(nparts):
            p = os.path.join(partsdir, "%05d.part" % i)
            if not os.path.exists(p):
                raise RuntimeError("缺少分片 %d，请重跑" % i)
            with open(p, "rb") as r:
                shutil.copyfileobj(r, w, 8 * 1024 * 1024)
    if os.path.getsize(tmp) != size:
        raise RuntimeError("合并后大小不符")
    os.replace(tmp, out_path)
    shutil.rmtree(partsdir, ignore_errors=True)


def download_stream(http, url, out_path, size, ranges, args, board, log):
    tmp = out_path + ".mtdl.part"
    have = os.path.getsize(tmp) if os.path.exists(tmp) else 0
    if have and (not ranges or (size and have > size)):
        have = 0
        os.remove(tmp)
    prog = board.add(os.path.basename(out_path), size or 0)
    if have:
        prog.add(have)
    attempt = 0
    while True:
        try:
            headers = {"Range": "bytes=%d-" % have} if (have and ranges) else {}
            with http.open_retry(url, headers=headers, retry=0) as r:
                if have and r.status != 206:
                    have = 0
                with open(tmp, "ab" if have else "wb") as f:
                    while True:
                        chunk = r.read(CHUNK * 4)
                        if not chunk:
                            break
                        f.write(chunk)
                        have += len(chunk)
                        prog.add(len(chunk))
                        if http.limiter:
                            http.limiter.consume(len(chunk))
            if size and have < size:
                raise IOError("连接提前结束（%d/%d）" % (have, size))
            break
        except Exception as e:
            attempt += 1
            if attempt > max(1, http.retry + 1):
                board.remove(prog)
                raise RuntimeError("下载失败：%s —— 已下 %s，重跑可续传" % (e, human(have)))
            log.warn("重试 %d：%s" % (attempt, e))
            time.sleep(min(2 ** attempt, 10))
    board.remove(prog)
    os.replace(tmp, out_path)


def unique_target(path, expected, force):
    if force or not os.path.exists(path):
        return path
    if expected and os.path.getsize(path) == expected:
        return path
    stem, ext = os.path.splitext(path)
    for i in range(2, 100):
        cand = "%s (%d)%s" % (stem, i, ext)
        if not os.path.exists(cand):
            return cand
    return "%s (%d)%s" % (stem, int(time.time()), ext)


def ensure_space(path, need, log):
    if not need:
        return
    try:
        free = shutil.disk_usage(os.path.dirname(path) or ".").free
    except Exception:
        return
    if free < need * 1.1:
        raise RuntimeError("磁盘空间不足：需要 %s，剩余 %s" % (human(need), human(free)))


# ------------------------------------------------------------------ 引擎路由


def classify(url, http, args, log):
    """判断该走哪条引擎：torrent / stream / page / file。"""
    low = url.lower()
    if low.startswith("magnet:") or low.endswith(".torrent"):
        return "torrent"
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if ext in STREAM_EXTS:
        return "stream"
    if ext in FILE_EXTS:
        return "file"
    if ext in (".html", ".htm", ".php", ".asp", ".aspx", ".jsp"):
        return "page"
    try:
        p = probe(http, url)
    except Exception:
        return "page"
    ct = p.content_type or ""
    if "html" in ct or "xml" in ct:
        return "page"
    if "mpegurl" in ct or "dash" in ct:
        return "stream"
    if p.size or ct.startswith(("video/", "audio/", "image/", "application/")):
        return "file"
    return "page"


def fmt_selector(quality, has_ffmpeg):
    q = (quality or "best").strip().lower()
    if q in ("audio", "a"):
        return "ba/b"
    if q in ("best", "max", ""):
        return "bv*+ba/b" if has_ffmpeg else "b[ext=mp4]/b"
    if q.isdigit():
        if has_ffmpeg:
            return "bv*[height<=%s]+ba/b[height<=%s]" % (q, q)
        return "b[height<=%s]/b" % q
    return quality  # 直接当格式表达式使用


def run_ytdlp(urls, args, log):
    prefix = ytdlp_prefix()
    if prefix is None:
        raise RuntimeError("未找到 yt-dlp。安装：py -m pip install -U yt-dlp")
    ffmpeg_exe = find_ffmpeg()
    has_ffmpeg = bool(ffmpeg_exe)
    os.makedirs(args.dir, exist_ok=True)

    out_tmpl = "%(title).120B.%(ext)s"
    out_name = getattr(args, "out_name", None)
    if out_name:
        clean = safe_name(out_name)
        stem, _ext = os.path.splitext(clean)
        if _ext.lower() in FILE_EXTS or _ext.lower() in STREAM_EXTS:
            clean = stem
        out_tmpl = clean.replace("%", "%%") + ".%(ext)s"

    cmd = prefix + ["-N", str(max(1, args.threads)), "--newline", "--no-mtime",
           "--continue", "--ignore-errors",
           "--retries", str(max(0, args.retry)),
           "--fragment-retries", str(max(0, args.retry)),
           "--hls-prefer-native",
           "-P", os.path.abspath(args.dir),
           "-o", out_tmpl,
           "-f", fmt_selector(args.quality, has_ffmpeg)]

    if not proxies_left():
        cmd += ["--proxy", ""]
    if ffmpeg_exe:
        cmd += ["--ffmpeg-location", ffmpeg_exe]
    if args.cookies_from_browser:
        cmd += ["--cookies-from-browser", args.cookies_from_browser]
    if args.cookie_file:
        cmd += ["--cookies", args.cookie_file]
    if args.referer:
        cmd += ["--referer", args.referer]
    if args.ua:
        cmd += ["--user-agent", args.ua]
    for h in args.header or []:
        cmd += ["--add-header", h]
    if args.limit_rate:
        cmd += ["--limit-rate", args.limit_rate]
    if args.single:
        cmd += ["--no-playlist"]
    if args.mp3:
        if not has_ffmpeg:
            log.warn("没有 ffmpeg，无法转 mp3；改为只下音频原格式")
            cmd += ["-f", "ba/b"]
        else:
            cmd += ["-x", "--audio-format", args.audio_format or "mp3", "--audio-quality", "0"]
    if has_ffmpeg and not args.mp3:
        cmd += ["--merge-output-format", "mp4"]
    if args.subs:
        cmd += ["--write-subs", "--write-auto-subs", "--sub-langs", "zh.*,en.*"]
        if has_ffmpeg:
            cmd += ["--embed-subs"]
    if which("aria2c"):
        cmd += ["--downloader", "aria2c",
                "--downloader-args", "aria2c:-x16 -s16 -k1M --file-allocation=none"]
    if args.quiet:
        cmd += ["--quiet"]
    if args.dry_run:
        cmd += ["--simulate", "--print", "%(title)s | %(duration_string)s | %(resolution)s | %(ext)s"]

    batch = None
    if len(urls) > 1:
        batch = os.path.join(os.path.abspath(args.dir), ".mtdl-batch.txt")
        with open(batch, "w", encoding="utf-8") as f:
            f.write("\n".join(urls))
        cmd += ["--batch-file", batch]
    else:
        cmd += urls

    log.info("引擎 yt-dlp：%d 个地址，%d 并发分片%s" % (
        len(urls), args.threads, "，外挂 aria2c" if which("aria2c") else ""))
    t0 = time.time()
    try:
        rc = subprocess.call(cmd)
    finally:
        if batch and os.path.exists(batch):
            try:
                os.remove(batch)
            except OSError:
                pass
    if rc != 0:
        raise RuntimeError("yt-dlp 退出码 %d（个别条目失败请看上方日志；可用 --cookies-from-browser 处理需登录的站点）" % rc)
    # 原生 HLS 下载可能是 MPEG-TS 流但命名成 .mp4；浏览器放不了，这里无损重封装成真 MP4。
    postprocess_media(args.dir, t0, log)


def run_aria2(urls, args, log):
    exe = which("aria2c")
    if not exe:
        raise RuntimeError("未找到 aria2c。安装：winget install aria2.aria2")
    os.makedirs(args.dir, exist_ok=True)
    ok = 0
    for u in urls:
        cmd = [exe, "-d", os.path.abspath(args.dir),
               "-x", "16", "-s", "16", "-k", "1M", "-c",
               "--file-allocation=none", "--auto-file-renaming=false",
               "--console-log-level=warn", "--summary-interval=5"]
        if args.limit_rate:
            cmd += ["--max-overall-download-limit", args.limit_rate + "B"
                    if args.limit_rate[-1:].isdigit() else args.limit_rate]
        out_name = getattr(args, "out_name", None)
        if out_name and len(urls) == 1:
            out = safe_name(out_name)
            if not os.path.splitext(out)[1]:
                uext = os.path.splitext(urllib.parse.urlparse(u).path)[1]
                if uext and len(uext) <= 6:
                    out += uext
            cmd += ["-o", out]
        cmd.append(u)
        if subprocess.call(cmd) == 0:
            ok += 1
        else:
            log.warn("aria2c 失败：%s" % u)
    if ok == 0:
        raise RuntimeError("aria2c 全部失败")


def _cli_cmd(module, exe_names):
    """定位外部 CLI：优先 PATH 可执行文件，其次 python -m 模块（源码/打包版通用）。"""
    for n in exe_names:
        p = which(n)
        if p:
            return [p]
    return [sys.executable, "-m", module]


def run_gallery_dl(urls, args, log):
    """gallery-dl 线路：通用图集/媒体站采集（GitHub 21k★，持续更新）。"""
    cmd = _cli_cmd("gallery_dl", ["gallery-dl"])
    os.makedirs(args.dir, exist_ok=True)
    cmd += ["-d", os.path.abspath(args.dir), "-R", str(max(0, args.retry))]
    if args.ua:
        cmd += ["-a", args.ua]
    if args.cookie_file:
        cmd += ["-C", args.cookie_file]
    if getattr(args, "insecure", False):
        cmd += ["--no-check-certificate"]
    cmd += urls
    log.info("引擎 gallery-dl：%d 个地址" % len(urls))
    rc = subprocess.call(cmd)
    if rc != 0:
        raise RuntimeError("gallery-dl 退出码 %d" % rc)


def run_streamlink(urls, args, log):
    """streamlink 线路：流媒体/直播流录制（GitHub 12.1k★，持续更新）。"""
    os.makedirs(args.dir, exist_ok=True)
    base = _cli_cmd("streamlink", ["streamlink"])
    headers = []
    if args.referer:
        headers += ["--http-header", "Referer=" + args.referer]
    if args.ua:
        headers += ["--http-header", "User-Agent=" + args.ua]
    quality = {"best": "best", "audio": "audio"}.get(
        (getattr(args, "quality", None) or "best").lower(), "best")
    out_base = safe_name(getattr(args, "out_name", None) or "stream")
    ok = 0
    for i, u in enumerate(urls, 1):
        stem = out_base if len(urls) == 1 else "%s-%02d" % (out_base, i)
        out = os.path.abspath(os.path.join(args.dir, stem + ".ts"))
        cmd = base + ["--default-stream", quality, "-o", out, "-f",
                      "--progress", "yes"] + headers + [u]
        log.info("引擎 streamlink：%s" % u)
        if subprocess.call(cmd) == 0:
            ok += 1
        else:
            log.warn("streamlink 失败：%s" % u)
    if ok == 0:
        raise RuntimeError("streamlink 全部失败")


def builtin_file(url, args, board, log):
    http = args._http
    p = probe(http, url)
    name = safe_name(p.filename) if p.filename else (name_from_url(p.final_url or url) or "download")
    out_name = getattr(args, "out_name", None)
    if out_name:
        custom = safe_name(out_name)
        _ext = os.path.splitext(custom)[1].lower()
        if _ext and _ext in (FILE_EXTS | STREAM_EXTS):
            name = custom
        else:
            base_ext = os.path.splitext(name)[1] or os.path.splitext(urllib.parse.urlparse(p.final_url or url).path)[1]
            name = custom + (base_ext if base_ext else "")
    target = unique_target(os.path.join(os.path.abspath(args.dir), name), p.size, args.force)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if args.skip_existing and p.size and os.path.exists(target) and os.path.getsize(target) == p.size:
        log.ok("已存在，跳过：%s" % target)
        return target
    ensure_space(target, p.size, log)
    if p.size and p.ranges and p.size > MIN_PART:
        log.info("内置分片：%s（%s，%d 线程）" % (os.path.basename(target), human(p.size), args.threads))
        download_segmented(http, url, target, p.size, args, board, log)
    else:
        log.info("单流下载：%s（%s）" % (os.path.basename(target), human(p.size)))
        download_stream(http, url, target, p.size, p.ranges, args, board, log)
    if args.sha256:
        h = hashlib.sha256()
        with open(target, "rb") as f:
            for blk in iter(lambda: f.read(4 * 1024 * 1024), b""):
                h.update(blk)
        if h.hexdigest().lower() != args.sha256.strip().lower():
            raise RuntimeError("SHA256 校验失败")
    log.ok("%s  %s" % (target, human(os.path.getsize(target))))
    return target


def do_download(urls, args, log):
    os.makedirs(args.dir, exist_ok=True)
    http = HttpClient(args)
    args._http = http
    board = Board(enabled=not args.quiet and not args.json)
    board.start()
    results, failed = [], []
    try:
        # ---- 下载前 URL 解析链（先于各引擎）：站点专属解析 -> cobalt 兜底 ----
        resolved = []
        for u in urls:
            real = None
            try:
                r = resolve_site_stream(u, args, log)
                if r:
                    real = r[0]
            except Exception as e:
                log.warn("站点解析异常 %s: %s" % (u, e))
            if not real:
                try:
                    c = resolve_via_cobalt(u, args, log)
                    if c:
                        real = c[0]
                except Exception as e:
                    log.warn("cobalt 解析异常 %s: %s" % (u, e))
            resolved.append(real or u)
        urls = resolved

        # 显式指定的第三方爬虫线路
        if args.engine == "gallery-dl":
            run_gallery_dl(urls, args, log)
            return 0
        if args.engine == "streamlink":
            run_streamlink(urls, args, log)
            return 0

        groups = {}
        engine_map = {"ytdlp": "page", "aria2": "file", "http": "file",
                      "gallery-dl": "gallery", "streamlink": "streamlink"}
        for u in urls:
            if args.engine == "auto":
                kind = classify(u, http, args, log)
            else:
                kind = engine_map[args.engine]
            groups.setdefault(kind, []).append(u)

        if groups.get("page") or groups.get("stream"):
            batch = groups.get("page", []) + groups.get("stream", [])
            try:
                run_ytdlp(batch, args, log)
                results += [{"url": u, "engine": "yt-dlp", "status": "ok"} for u in batch]
            except Exception as e:
                log.error(str(e))
                failed += [{"url": u, "engine": "yt-dlp", "status": "failed", "error": str(e)}
                           for u in batch]

        files = groups.get("file", [])
        if args.dry_run and files:
            for u in files:
                try:
                    log.info(json.dumps(probe(http, u).as_dict(), ensure_ascii=False))
                except Exception as e:
                    log.error("%s -> %s" % (u, e))
            files = []
        if files:
            engine = "aria2" if (args.engine in ("auto", "aria2") and which("aria2c")) else "http"
            if engine == "aria2":
                try:
                    run_aria2(files, args, log)
                    results += [{"url": u, "engine": "aria2", "status": "ok"} for u in files]
                except Exception as e:
                    failed += [{"url": u, "engine": "aria2", "status": "failed",
                                "error": str(e)} for u in files]
            else:
                def one(u):
                    try:
                        return {"url": u, "engine": "http", "status": "ok", "file": builtin_file(u, args, board, log)}
                    except Exception as e:
                        log.error("%s -> %s" % (u, e))
                        return {"url": u, "engine": "http", "status": "failed", "error": str(e)}

                jobs = max(1, min(args.jobs, len(files)))
                if jobs > 1:
                    with cf.ThreadPoolExecutor(max_workers=jobs) as ex:
                        out = list(ex.map(one, files))
                else:
                    out = [one(u) for u in files]
                for r in out:
                    (results if r["status"] == "ok" else failed).append(r)

        for u in groups.get("torrent", []):
            try:
                run_aria2([u], args, log)
                results.append({"url": u, "engine": "aria2", "status": "ok"})
            except Exception as e:
                failed.append({"url": u, "engine": "aria2", "status": "failed", "error": str(e)})
    finally:
        board.stop()

    if args.json:
        print(json.dumps({"ok": results, "failed": failed}, ensure_ascii=False, indent=2))
    else:
        log.info("")
        log.info("完成 %d 个，失败 %d 个" % (len(results), len(failed)))
        for r in failed:
            log.error("  %s  %s" % (r["url"], r.get("error")))
    return 0 if not failed else 1


# ------------------------------------------------------------------ 小说抓取

_CHAPTER_TEXT_RE = re.compile(
    r"第\s*[0-9零〇一二两三四五六七八九十百千万]+\s*[章节回话集篇卷]"
    r"|^\s*(?:序章|楔子|尾声|番外|后记|引子|感言)")
_CATALOG_HINT_RE = re.compile(
    r"chapter|mulu|catalog|listmain|list_main|list-chapter|booklist|book-list|novel-list|"
    r"volume|目录|章节", re.I)
_BOOK_NOISE_LINE_RE = re.compile(
    r"(本章未完|点击下一页|下一页继续|请记住本站|本站域名|手机用户请|永久地址|最新网址|"
    r"笔趣阁|一秒记住|免费阅读|加入书签|投推荐票|章节错误|点此举报|上一章|下一章|"
    r"返回书页|目录页|章节列表|温馨提示|请收藏|首发地址|全文阅读|无弹窗|"
    r"https?://|www\.)", re.I)
_BOOK_NAV_WORDS = {"首页", "上一页", "下一页", "上一章", "下一章", "目录", "章节目录", "返回目录",
                   "返回书页", "书架", "加入书架", "投推荐票", "手机阅读", "登录", "注册", "搜索", "回目录"}
_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def cn_to_int(s):
    s = (s or "").strip()
    if s.isdigit():
        return int(s)
    total, section, num = 0, 0, 0
    for ch in s:
        if ch in _CN_DIGITS:
            num = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if unit == 10000:
                section = (section + num) * unit
                total += section
                section, num = 0, 0
            else:
                if num == 0 and section == 0:
                    num = 1
                section += num * unit
                num = 0
        else:
            return None
    return total + section + num


def _chapter_number(text):
    m = re.search(r"第\s*([0-9零〇一二两三四五六七八九十百千万]+)\s*[章节回话集篇卷]", text or "")
    if m:
        return cn_to_int(m.group(1))
    m = re.match(r"^\s*(\d{1,5})\s*[.、:：\-]?\s*\S", text or "")
    if m:
        return int(m.group(1))
    return None


def _plain_text(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = htmllib.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


class _LinkParser(HTMLParser):
    """链接抽取：收集 <a> 的 href / 文本，并标记是否位于目录容器内。"""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
            "param", "source", "track", "wbr"}
    NOISE_RE = re.compile(r"(?:^|[\s_-])(?:nav|menu|footer|header|breadcrumb|pager|pagination|sidebar)(?:$|[\s_-])", re.I)

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.anchors = []
        self.stack = []
        self.cur = None

    def _node(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        cls = (a.get("class", "") + " " + a.get("id", "")).lower()
        parent = self.stack[-1] if self.stack else {"catalog": False, "noise": False}
        return {
            "tag": tag,
            "catalog": parent["catalog"] or bool(_CATALOG_HINT_RE.search(cls)),
            "noise": parent["noise"] or bool(self.NOISE_RE.search(cls)),
            "attrs": a,
            "cls": cls,
        }

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        node = self._node(tag, attrs)
        if tag == "a":
            self._finish()
            self.cur = {
                "href": (node["attrs"].get("href") or "").strip(),
                "title": (node["attrs"].get("title") or "").strip(),
                "text": [],
                "alt": [],
                "catalog": node["catalog"],
                "noise": node["noise"] or bool(self.NOISE_RE.search(node["cls"])),
            }
            return
        if tag == "img":
            if self.cur is not None:
                alt = (node["attrs"].get("alt") or "").strip()
                if alt:
                    self.cur["alt"].append(alt)
            return
        if tag in self.VOID:
            return
        if tag in ("nav", "footer", "header"):
            node["noise"] = True
        self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if tag in self.VOID:
            self.handle_starttag(tag, attrs)
            return
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "a":
            self._finish()
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.cur is not None:
            self.cur["text"].append(data)

    def _finish(self):
        cur, self.cur = self.cur, None
        if not cur or not cur["href"]:
            return
        text = re.sub(r"\s+", " ", "".join(cur["text"])).strip()
        if not text:
            text = cur["title"] or " ".join(cur["alt"]).strip()
        cur["text"] = text
        self.anchors.append(cur)


class _ChapterTextParser(HTMLParser):
    """抽取章节正文：收集带 content/chapter 等特征的元素文本，选最长的一块。"""

    SKIP_TAGS = {"script", "style", "noscript", "iframe", "ins", "nav", "header", "footer",
                 "aside", "form", "select", "button", "textarea", "svg", "template", "dialog"}
    NOISE_RE = re.compile(
        r"(?:^|[\s_-])(?:ad|ads|advert|sponsor|banner|comment|recommend|related|footer|header|"
        r"nav|menu|sidebar|breadcrumb|toolbar|pagination|pager|share|cookie|tip|notice)(?:$|[\s_-])", re.I)
    CONTENT_HINTS = [("chaptercontent", 6), ("chapter-content", 6), ("read-content", 6),
                     ("readcontent", 6), ("booktxt", 5), ("nr1", 5), ("content", 4),
                     ("zhengwen", 4), ("article", 3), ("reader", 2), ("txt", 2), ("text", 2)]
    BLOCK_TAGS = {"p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "tr", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.candidates = []
        self.all_text = []

    def _matches(self, tag, attrs):
        tag = tag.lower()
        a = {k.lower(): (v or "") for k, v in attrs}
        cls = (a.get("class", "") + " " + a.get("id", "")).lower()
        parent_skip = any(e["skip"] for e in self.stack)
        skip = parent_skip or tag in self.SKIP_TAGS or bool(self.NOISE_RE.search(cls))
        priority = 0
        if not skip:
            for hint, pri in self.CONTENT_HINTS:
                if hint in cls:
                    priority = pri
                    break
        return {"tag": tag, "skip": skip, "priority": priority, "buf": [], "cls": cls}

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "br":
            self._emit("\n")
            return
        if tag in ("img", "hr", "input", "meta", "link", "source", "wbr", "area", "base", "col",
                   "embed", "param", "track"):
            return
        self.stack.append(self._matches(tag, attrs))

    def handle_startendtag(self, tag, attrs):
        if tag.lower() == "br":
            self._emit("\n")
        elif tag.lower() not in ("img", "hr", "input", "meta", "link", "source", "wbr", "area",
                                 "base", "col", "embed", "param", "track"):
            self.handle_starttag(tag, attrs)
            self.handle_endtag(tag)

    def _pop_until(self, idx):
        while len(self.stack) > idx:
            node = self.stack.pop()
            text = "".join(node["buf"])
            if node["priority"] and not node["skip"]:
                self.candidates.append((node["priority"], node["cls"], text))
            if not node["skip"] and self.stack:
                self.stack[-1]["buf"].append(text)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "br":
            self._emit("\n")
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                self._pop_until(i)
                break
        if tag in self.BLOCK_TAGS:
            self._emit("\n")

    def handle_data(self, data):
        self._emit(data)

    def _emit(self, data):
        if not data:
            return
        if self.stack:
            self.stack[-1]["buf"].append(data)
        else:
            self.all_text.append(data)

    def finish(self):
        self._pop_until(0)

    def best_text(self):
        if self.candidates:
            # 优先：命中常见正文容器（chaptercontent/content/nr1 等）里最长的一块
            best_pri = max(p for p, _, _ in self.candidates)
            pool = [t for p, _, t in self.candidates if p == best_pri]
            text = _clean_book_text(max(pool, key=len))
            if len(text) >= 80:
                return text
            # 退一步：所有命中容器取最长且至少 120 字的
            pool = [t for _, _, t in self.candidates]
            text = _clean_book_text(max(pool, key=len)) if pool else ""
            if len(text) >= 120:
                return text
        return _clean_book_text("".join(self.all_text))


def _clean_book_text(text):
    text = (text or "").replace("\xa0", " ").replace("\u3000", " ")
    out = []
    for raw in re.split(r"\r?\n", text):
        line = re.sub(r"[ \t]+", " ", raw).strip()
        if not line:
            continue
        if len(line) <= 120 and _BOOK_NOISE_LINE_RE.search(line):
            continue
        out.append(line)
    return "\n".join(out)


def parse_links(html_text):
    p = _LinkParser()
    try:
        p.feed(html_text or "")
        p.close()
    except Exception:
        pass
    p._finish()
    return p.anchors


def extract_chapter_text(html_text):
    p = _ChapterTextParser()
    try:
        p.feed(html_text or "")
        p.close()
    except Exception:
        pass
    p.finish()
    return p.best_text()


def extract_chapter_title(html_text, fallback=""):
    for pat in (r"<h1[^>]*>(.*?)</h1>", r"<h2[^>]*>(.*?)</h2>"):
        m = re.search(pat, html_text or "", re.S | re.I)
        if m:
            t = _plain_text(m.group(1))
            if t and len(t) <= 80:
                return t
    return fallback


def collect_chapters(html_text, base_url):
    """从目录页/章节页抽出章节链接 [(abs_url, text)]，按章节号排序。"""
    out, seen = [], set()
    for a in parse_links(html_text):
        text = (a["text"] or "").strip()
        href = (a["href"] or "").strip()
        if not href or href.startswith(("javascript:", "#", "mailto:", "tel:", "data:")):
            continue
        if a["noise"] or not text or len(text) > 80:
            continue
        absu = urllib.parse.urljoin(base_url, href)
        if not absu.lower().startswith(("http://", "https://")):
            continue
        if text in _BOOK_NAV_WORDS:
            continue
        is_ch = bool(_CHAPTER_TEXT_RE.search(text))
        if not is_ch and a["catalog"] and not re.search(r"(?:^|/)(?:book|novel|mulu|catalog|index)(?:/|\.|$)", absu, re.I):
            # 目录容器里的链接基本就是章节（已排除导航词）
            is_ch = True
        if not is_ch:
            continue
        if absu in seen:
            continue
        seen.add(absu)
        out.append((absu, text, bool(_CHAPTER_TEXT_RE.search(text))))
    # 只有带章节号的链接足够多才按号码排序，否则保持页面顺序
    numbered = [(i, _chapter_number(text)) for i, (_, text, _flag) in enumerate(out)]
    if sum(n is not None for _, n in numbered) >= max(2, len(out) // 2):
        order = {i: n for i, n in numbered}
        out = [item for i, item in sorted(enumerate(out), key=lambda pair: (
            order[pair[0]] is None, order[pair[0]] if order[pair[0]] is not None else 0, pair[0]))]
    return [(u, t) for u, t, _f in out]


_CATALOG_TEXTS = {"目录", "章节目录", "返回目录", "全部章节", "查看目录", "章节列表", "返回书页", "回目录", "查看全部章节"}


def find_catalog_link(html_text, base_url):
    for a in parse_links(html_text):
        t = (a["text"] or "").strip()
        if not t:
            continue
        if t in _CATALOG_TEXTS or (len(t) <= 8 and "目录" in t):
            u = urllib.parse.urljoin(base_url, a["href"])
            if u.lower().startswith(("http://", "https://")):
                return u
    return None


def pick_book_title(html_text, fallback=""):
    for pat in (r"<h1[^>]*>(.*?)</h1>",
                r"<meta[^>]+property=[\"']og:title[\"'][^>]*content=[\"']([^\"']+)",
                r"<title[^>]*>(.*?)</title>"):
        m = re.search(pat, html_text or "", re.S | re.I)
        if m:
            t = _plain_text(m.group(1))
            if t:
                if pat.startswith("<title"):
                    parts = re.split(r"\s*[-_|–—]\s*", t)
                    t = parts[0].strip() or t
                if t:
                    return t[:120]
    return fallback


def do_book(url, args, log):
    os.makedirs(args.dir, exist_ok=True)
    http = HttpClient(args)
    html, final_url = fetch_page_text(http, url)
    page_url = final_url or url
    links = collect_chapters(html, page_url)

    if len(links) < 2:
        cat = find_catalog_link(html, page_url)
        if cat and cat != page_url:
            try:
                chtml, cfinal = fetch_page_text(http, cat)
                clinks = collect_chapters(chtml, cfinal or cat)
                if len(clinks) >= 2:
                    html, page_url, links = chtml, cfinal or cat, clinks
            except Exception as e:
                log.warn("打开目录失败：%s" % e)

    single = False
    if len(links) < 2:
        title = extract_chapter_title(html, "") or pick_book_title(html, url)
        links = [(page_url, title or url)]
        single = True

    book_title = args.out_name or pick_book_title(html, "")
    if not book_title:
        book_title = links[0][1] or "novel"

    start = max(1, getattr(args, "start", 1) or 1)
    end = getattr(args, "end", 0) or len(links)
    end = min(end, len(links))
    if end < start:
        raise SystemExit("章节范围无效：--start %d --end %d" % (start, end))
    selected = links[start - 1:end]
    if getattr(args, "max_chapters", 0):
        selected = selected[: args.max_chapters]
    total = len(selected)
    if not total:
        raise SystemExit("没有可下载的章节")

    name = safe_name(book_title, "novel")
    if not name.lower().endswith(".txt"):
        name += ".txt"
    target = unique_target(os.path.join(os.path.abspath(args.dir), name), None, args.force)
    delay = float(getattr(args, "delay", 0.15) or 0)

    log.info("小说：%s，%s 章，开始抓取" % (book_title, ("单章" if single else "共 %d" % total)))
    ok = 0
    try:
        with open(target, "w", encoding="utf-8") as f:
            f.write(book_title + "\n\n来源：" + page_url + "\n")
            for i, (cu, ctitle) in enumerate(selected, 1):
                if single:
                    text = extract_chapter_text(html)
                else:
                    try:
                        chext, _ = fetch_page_text(http, cu)
                        text = extract_chapter_text(chext)
                        if not text:
                            text = extract_chapter_text(html) if i == 1 and cu == page_url else ""
                        if not text:
                            log.warn("未识别到正文：%s" % cu)
                    except Exception as e:
                        log.warn("第 %d 章抓取失败（%s）：%s" % (i, e, cu))
                        text = ""
                if text:
                    f.write("\n\n" + ctitle + "\n\n" + text + "\n")
                    f.flush()
                    ok += 1
                sys.stdout.write("[小说] %d/%d %.1f%% %s\n" % (i, total, i * 100.0 / total, ctitle[:60]))
                sys.stdout.flush()
                if delay and not single:
                    time.sleep(delay)
    except BaseException:
        if ok == 0:
            try:
                os.remove(target)
            except OSError:
                pass
        raise
    if ok == 0:
        try:
            os.remove(target)
        except OSError:
            pass
        raise RuntimeError("没有抓到任何章节正文：%s" % page_url)
    log.ok("%s  %s" % (target, human(os.path.getsize(target))))
    return 0


# ------------------------------------------------------------------ 页面侦察


MEDIA_RE = re.compile(
    r"""https?://[^\s"'<>()\\\u4e00-\u9fa5]+?\.(?:m3u8|mpd|mp4|mkv|webm|flv|avi|mov|ts|"""
    r"""mp3|m4a|flac|wav|ogg|opus|aac|jpg|jpeg|png|webp|gif|zip|rar|7z|pdf|epub|apk|iso)"""
    r"""(?:\?[^\s"'<>()\\\u4e00-\u9fa5]*)?""",
    re.I)


def render_page(url, log):
    """用 Scrapling 渲染页面（可选依赖）。返回 (html, 引擎名)。"""
    try:
        from scrapling.fetchers import StealthyFetcher  # noqa
    except Exception:
        log.warn('未安装 Scrapling，回退普通 HTTP。启用渲染：py -m pip install "scrapling[fetchers]" 然后 scrapling install')
        return None
    try:
        page = StealthyFetcher.fetch(url, headless=True, network_idle=True, timeout=60000)
        html = getattr(page, "html_content", None) or getattr(page, "html", None) or str(page)
        return html
    except Exception as e:
        log.warn("Scrapling 渲染失败（%s），回退普通 HTTP" % e)
        return None


# ------------------------------------------------------------------
# 站点专属流解析（最高优先级：先于 yt-dlp 整页解析）
# 部分站点（iyplayer/樱花动漫一类）页面里没有现成 m3u8/mp4/iframe，真实流由
# 内嵌播放器配置经 /openapi/playline/<id> 接口返回。下载前先把页面链接换成
# 真实流地址；抓取首选 Scrapling 渲染，失败回退普通 HTTP。
# ------------------------------------------------------------------

_IYP_ARRAY_RE = re.compile(r'"sources"\s*:\s*\[(.*?)\]', re.S)
_IYP_SOURCE_RE = re.compile(r"\{[^{}]*\"id\"\s*:\s*\d+[^{}]*\}", re.S)


def _iyp_field(seg, key):
    mm = re.search(r'"%s"\s*:\s*(?:"([^"]*)"|(\d+))' % re.escape(key), seg)
    if not mm:
        return None
    return mm.group(1) if mm.group(1) is not None else mm.group(2)


def _iyp_sources(html):
    """从 Iyplayer 内嵌 JS 提取线路源列表：[{id,s,h,q,label}]。"""
    m = _IYP_ARRAY_RE.search(html or "")
    if not m:
        return []
    out = []
    for om in _IYP_SOURCE_RE.finditer(m.group(1)):
        seg = om.group(0)
        sid = _iyp_field(seg, "id")
        if not sid:
            continue
        q = _iyp_field(seg, "q")
        out.append({
            "id": sid, "s": _iyp_field(seg, "s") or "",
            "h": _iyp_field(seg, "h") or "",
            "q": int(q) if q and str(q).isdigit() else 0,
            "label": _iyp_field(seg, "label") or "",
        })
    return out


def _iyp_call_api(page_url, src, http):
    base = urllib.parse.urljoin(page_url, "/openapi/playline/%s" % src["id"])
    params = {"s": src["s"]}
    if src["h"]:
        params["h"] = src["h"]
    url = base + "?" + urllib.parse.urlencode(params)
    with http.open_retry(url, headers={"Referer": page_url}) as r:
        data = json.loads(decode_html(r.read(8 * 1024 * 1024), r.headers.get_content_charset()))
    real = (data.get("data") or {}).get("url") or (data.get("info") or {}).get("file")
    if real and real.lower().startswith(("http://", "https://")):
        return real
    return None


def _stream_reachable(u, referer, timeout=10):
    """探测流地址是否可访问（读前 128 字节即视为可用）。"""
    try:
        req = urllib.request.Request(u, headers={"User-Agent": DEFAULT_UA, "Referer": referer})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as r:
            r.read(128)
        return True
    except Exception:
        return False


def resolve_site_stream(url, args, log):
    """站点专属流解析：返回 (real_url, referer)；无法解析返回 None。

    仅对页面内嵌播放器（Iyplayer 一类）站点生效；其它站点直接返回 None，
    不影响既有 classify / yt-dlp / 内置分片链路。
    """
    if not url or not url.lower().startswith(("http://", "https://")):
        return None
    html = render_page(url, log)  # 首选 Scrapling 渲染
    http = HttpClient(args)
    if html is None:
        try:
            html, _ = fetch_page_text(http, url)
        except Exception as e:
            log.warn("站点页面抓取失败（%s）：%s" % (url, e))
            return None
    sources = _iyp_sources(html)
    if not sources:
        return None
    # 清晰度从高到低，逐条线路探测真实可达性，第一条可用即采用。
    sources.sort(key=lambda x: x["q"], reverse=True)
    fallback = None
    for src in sources:
        try:
            real = _iyp_call_api(url, src, http)
        except Exception as e:
            log.warn("站点线路 %s 解析失败：%s" % (src["id"], e))
            continue
        if not real:
            continue
        if _stream_reachable(real, url):
            return real, url
        fallback = real
        log.warn("站点线路 %s 流不可达，换下一条" % src["id"])
    return (fallback, url) if fallback else None


def resolve_via_cobalt(url, args, log):
    """系统级 cobalt 在线解析：返回 (direct_url, filename)；未配置/失败返回 None。

    作为其它爬虫的兜底辅助：只把页面/社媒链接解析成直链，不参与分片下载。
    实例地址取 --cobalt 或环境变量 COBALT_API，未配置则跳过，不阻断原链路。
    """
    base = (getattr(args, "cobalt", None) or os.environ.get("COBALT_API", "") or "").strip().rstrip("/")
    if not base or not url.lower().startswith(("http://", "https://")):
        return None
    vq = {"best": "max", "2160": "2160", "1440": "1440", "1080": "1080",
          "720": "720", "480": "480", "360": "360"}.get(
        (getattr(args, "quality", None) or "best").lower(), "max")
    body = {"url": url, "downloadMode": "audio" if getattr(args, "mp3", False) else "auto",
            "videoQuality": vq}
    if body["downloadMode"] == "audio":
        body["audioFormat"] = "mp3"
    req = urllib.request.Request(base + "/", data=json.dumps(body).encode("utf-8"), method="POST")
    req.add_header("Accept", "application/json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", getattr(args, "ua", None) or DEFAULT_UA)
    if getattr(args, "referer", None):
        req.add_header("Referer", args.referer)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=getattr(args, "timeout", 20)) as r:
            resp = json.loads(decode_html(r.read(8 * 1024 * 1024), r.headers.get_content_charset()))
    except Exception as e:
        log.warn("cobalt 解析失败（%s）：%s" % (base, e))
        return None
    st = resp.get("status")
    real = None
    if st in ("tunnel", "redirect"):
        real = resp.get("url")
    elif st == "local-processing":
        tun = resp.get("tunnel") or []
        real = tun[0] if tun else None
    elif st == "picker":
        pk = resp.get("picker") or []
        real = pk[0].get("url") if pk else None
    if real and real.lower().startswith(("http://", "https://")):
        return real, resp.get("filename") or ""
    return None


def do_links(url, args, log):
    html = render_page(url, log) if args.render else None
    engine = "scrapling" if html else "http"
    if html is None:
        http = HttpClient(args)
        with http.open_retry(url) as r:
            raw = r.read(8 * 1024 * 1024)
            charset = r.headers.get_content_charset() or "utf-8"
        html = raw.decode(charset, "replace")

    found = MEDIA_RE.findall(html)
    # 属性里的相对/绝对地址（video/source/a/data-src）
    for m in re.finditer(r"""<(?:video|source|audio|a|img)\b[^>]*?\b(?:src|href|data-src|data-url|poster)\s*=\s*["']([^"']+)["']""", html, re.I):
        cand = m.group(1).strip()
        if cand.lower().startswith(("javascript:", "#", "data:")):
            continue
        found.append(urllib.parse.urljoin(url, cand))

    links, seen = [], set()
    exts = {("." + x.strip().lstrip(".")).lower() for x in (args.ext or "").split(",") if x.strip()}
    for link in found:
        link = link.replace("&amp;", "&").strip()
        if not link.lower().startswith(("http://", "https://")):
            continue
        path_ext = os.path.splitext(urllib.parse.urlparse(link).path)[1].lower()
        if exts and path_ext not in exts:
            continue
        if link in seen:
            continue
        seen.add(link)
        links.append(link)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write("\n".join(links) + ("\n" if links else ""))
        log.ok("已写入 %s（%d 条）" % (args.output, len(links)))
    if args.json:
        print(json.dumps({"url": url, "engine": engine, "count": len(links), "links": links},
                         ensure_ascii=False, indent=2))
    elif not args.output:
        for link in links:
            print(link)
    if not links:
        log.warn("页面里没找到直链。可能是动态加载（加 --render）或站点把地址放在接口里")
    return 0 if links else 1


def do_probe(url, args):
    http = HttpClient(args)
    p = probe(http, url)
    print(json.dumps(p.as_dict(), ensure_ascii=False, indent=2))
    return 0


def do_doctor():
    print("mtdl %s · Python %s" % (VERSION, sys.version.split()[0]))
    for name, hint in (("yt-dlp", "py -m pip install -U yt-dlp"),
                       ("aria2c", "winget install aria2.aria2"),
                       ("ffmpeg", "winget install Gyan.FFmpeg")):
        exe = which(name)
        if not exe:
            print("  %-8s 未安装    (%s)" % (name, hint))
            continue
        ver = "?"
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10)
            ver = ((out.stdout or "") + (out.stderr or "")).strip().splitlines()[0][:48]
        except Exception:
            pass
        print("  %-8s %s" % (name, ver))
    try:
        import scrapling
        print("  %-8s %s（可选渲染）" % ("scrapling", getattr(scrapling, "__version__", "已安装")))
    except Exception:
        print("  %-8s 未安装    (可选：py -m pip install \"scrapling[fetchers]\" 后运行 scrapling install)" % "scrapling")
    for name, mod, hint in (("gallery-dl", "gallery_dl", "py -m pip install gallery-dl"),
                            ("streamlink", "streamlink", "py -m pip install streamlink")):
        try:
            m = __import__(mod)
            ver = getattr(m, "__version__", "已安装")
            print("  %-8s %s" % (name, ver))
        except Exception:
            print("  %-8s 未安装    (%s)" % (name, hint))
    cobalt = os.environ.get("COBALT_API", "").strip()
    print("  %-8s %s" % ("cobalt", cobalt if cobalt else "未配置（设 COBALT_API 或 --cobalt 启用辅助解析）"))
    return 0


# ------------------------------------------------------------------ 入口


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--referer", help="Referer 请求头")
    common.add_argument("--cookie", help="Cookie 字符串")
    common.add_argument("--ua", help="自定义 User-Agent")
    common.add_argument("-H", "--header", action="append", default=[], help='额外请求头 "K: V"')
    common.add_argument("--insecure", action="store_true", help="跳过 HTTPS 证书校验")
    common.add_argument("--timeout", type=float, default=20, help="超时秒数，默认 20")
    common.add_argument("--retry", type=int, default=3, help="重试次数，默认 3")
    common.add_argument("--limit-rate", help="限速，如 5M / 800K")
    common.add_argument("--json", action="store_true", help="输出 JSON")
    common.add_argument("--quiet", action="store_true", help="不显示进度")

    p = argparse.ArgumentParser(prog="mtdl", description="多线程下载器：yt-dlp + aria2c + 内置分片",
                               formatter_class=argparse.RawDescriptionHelpFormatter,
                               epilog="示例：\n"
                                      "  mtdl \"https://example.com/video\" -d D:\\Downloads\n"
                                      "  mtdl -i urls.txt -d D:\\Downloads -j 4\n"
                                      "  mtdl \"https://example.com/big.zip\" -n 16\n"
                                      "  mtdl links \"https://example.com/page\" --render\n"
                                      "  mtdl doctor")
    p.add_argument("--version", action="version", version="mtdl %s" % VERSION)
    sub = p.add_subparsers(dest="cmd")

    d = sub.add_parser("download", parents=[common], help="下载（默认命令）")
    d.add_argument("urls", nargs="*")
    d.add_argument("-i", "--input", action="append", default=[], help="URL 清单文件")
    d.add_argument("-d", "--dir", default=".", help="输出目录")
    d.add_argument("-n", "--threads", type=int, default=16, help="并发数，默认 16")
    d.add_argument("-j", "--jobs", type=int, default=4, help="同时下载几个直链文件，默认 4")
    d.add_argument("-q", "--quality", default="best", help="画质：best/2160/1440/1080/720/480/audio 或格式表达式（4K 需片源本身提供）")
    d.add_argument("--mp3", action="store_true", help="只取音频并转 mp3（需 ffmpeg）")
    d.add_argument("--audio-format", default="mp3", help="音频格式，默认 mp3")
    d.add_argument("--subs", action="store_true", help="下载并内嵌字幕（需 ffmpeg）")
    d.add_argument("--single", action="store_true", help="只下当前这一个，不跟随列表")
    d.add_argument("--cookie-file", help="Netscape 格式 cookies.txt")
    d.add_argument("--cookies-from-browser", help="从浏览器取 Cookie：chrome / edge / firefox")
    d.add_argument("--engine", default="auto", choices=["auto", "ytdlp", "aria2", "http",
                                                       "gallery-dl", "streamlink"],
                   help="强制指定引擎")
    d.add_argument("--cobalt", default="", help="cobalt 在线解析 API 实例地址（也可用环境变量 COBALT_API）")
    d.add_argument("--force", action="store_true", help="覆盖同名文件")
    d.add_argument("--skip-existing", action="store_true", help="已存在则跳过")
    d.add_argument("--sha256", help="下载后校验 SHA256（内置引擎）")
    d.add_argument("--dry-run", action="store_true", help="只解析能下什么，不实际下载")
    d.add_argument("--out-name", help="自定义输出文件名（不含扩展名也可）")

    l = sub.add_parser("links", parents=[common], help="从网页提取直链")
    l.add_argument("url")
    l.add_argument("--render", action="store_true", help="用 Scrapling 渲染页面（过反爬/动态加载）")
    l.add_argument("--ext", help="只看这些扩展名，如 mp4,m3u8,mp3")
    l.add_argument("-o", "--output", help="写入文件（可直接给 -i 用）")

    pr = sub.add_parser("probe", parents=[common], help="只看信息不下载")
    pr.add_argument("url")

    b = sub.add_parser("book", parents=[common], help="抓取小说（目录或单章页面）为 TXT")
    b.add_argument("url")
    b.add_argument("-d", "--dir", default=".", help="输出目录")
    b.add_argument("--out-name", help="输出文件名（可带 .txt）")
    b.add_argument("--start", type=int, default=1, help="起始章节，从 1 开始")
    b.add_argument("--end", type=int, default=0, help="结束章节，0 表示最后一章")
    b.add_argument("--max-chapters", type=int, default=0, help="最多抓取章节数，0 不限制")
    b.add_argument("--delay", type=float, default=0.15, help="章节请求间隔秒数，默认 0.15")
    b.add_argument("--force", action="store_true", help="覆盖同名文件")

    sub.add_parser("doctor", help="检查引擎")
    return p


def collect(args, log):
    urls = list(args.urls or [])
    for path in args.input or []:
        if not os.path.exists(path):
            log.error("找不到清单文件：%s" % path)
            continue
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    urls.append(line)
    seen, out = set(), []
    for u in urls:
        u = u.strip()
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("-h", "--help", "--version", "-V"):
        pass
    elif not argv:
        argv = ["doctor"]
    elif argv[0] not in ("download", "links", "probe", "doctor", "book"):
        argv = ["download"] + argv
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    sanitize_proxy_env()
    log = Log(getattr(args, "quiet", False))

    try:
        if args.cmd == "links":
            return do_links(args.url, args, log)
        if args.cmd == "probe":
            return do_probe(args.url, args)
        if args.cmd == "doctor":
            return do_doctor()
        if args.cmd == "book":
            return do_book(args.url, args, log)
        urls = collect(args, log)
        if not urls:
            log.error("没有可下载的地址")
            return 2
        args.threads = max(1, min(args.threads, 64))
        args.jobs = max(1, min(args.jobs, 16))
        return do_download(urls, args, log)
    except KeyboardInterrupt:
        log.warn("已中断。分片保留在 *.mtdl.d / *.mtdl.part，原命令重跑可续传")
        return 130
    except Exception as e:
        log.error(str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
