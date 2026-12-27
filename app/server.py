#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mtdl server —— 多线程下载器的本地网页服务

默认监听 0.0.0.0（同网段的手机/平板可直接访问，手机扫码接着看）；只想本机用时加 --host 127.0.0.1。
下载仍由既有引擎 skills/multi-thread-downloader/scripts/mtdl.py 执行。
所有文件访问都被限制在下载根目录内（realpath 校验，防目录穿越）。

手机连接：①同一 Wi-Fi 下扫码打开局域网地址；②USB 连电脑后点「USB 打开到手机」，
用 adb reverse 把手机 127.0.0.1:端口 映射到本机服务，不依赖 Wi-Fi 和防火墙。

启动：  python app/server.py            # 自动打开浏览器
        python app/server.py --port 8899 --no-browser
        python app/server.py --host 127.0.0.1   # 只允许本机访问
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import mimetypes
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False)) and hasattr(sys, "_MEIPASS")
if FROZEN:
    # PyInstaller onefile：资源解压在 sys._MEIPASS 下（web → app/web，脚本 → scripts）
    _BUNDLE = Path(getattr(sys, "_MEIPASS"))
    APP_DIR = _BUNDLE / "app"
    sys.path.insert(0, str(APP_DIR))
    sys.path.insert(0, str(_BUNDLE / "scripts"))
else:
    APP_DIR = Path(__file__).resolve().parent
    sys.path.insert(0, str(APP_DIR))
import tvcast  # noqa: E402  DLNA / UPnP 投屏（同目录 tvcast.py）
import cast_libs  # noqa: E402  Chromecast / AirPlay 推送库线路
import plugin_updates  # noqa: E402  内置插件月度自动更新框架

WEB_DIR = APP_DIR / "web"
if FROZEN:
    MTDL = _BUNDLE / "scripts" / "mtdl.py"
    INSPECT = MTDL.parent / "mtdl_inspect.py"
else:
    MTDL = APP_DIR.parent / "skills" / "multi-thread-downloader" / "scripts" / "mtdl.py"
    INSPECT = MTDL.parent / "mtdl_inspect.py"
EXE = sys.executable
CONF_DIR = Path.home() / ".mtdl"
CONF_FILE = CONF_DIR / "web.json"
DEFAULT_ROOT = Path.home() / "Downloads" / "mtdl"


def _browser_bundle_dir() -> Path | None:
    """打包版外置浏览器目录（EXE 同目录附带的 ms-playwright）；源码版返回 None，沿用系统默认缓存。

    浏览器体积大，不内联进单文件 EXE，而是随包放在 EXE 同级的 ms-playwright 目录；
    运行时通过 PLAYWRIGHT_BROWSERS_PATH 指给识别/渲染子进程。
    """
    if FROZEN:
        cand = Path(sys.executable).resolve().parent / "ms-playwright"
        if cand.is_dir():
            return cand
    return None

HOST = "0.0.0.0"
STATE = {"root": str(DEFAULT_ROOT), "threads": 16, "port": 8765,
         "updates": {"last_check": 0, "auto": False}}
TASKS: dict[str, dict] = {}
LOCK = threading.Lock()

MEDIA = {
    "video": {".mp4", ".webm", ".ogv", ".mkv", ".mov", ".m4v", ".flv", ".ts", ".avi", ".3gp"},
    "audio": {".mp3", ".m4a", ".aac", ".flac", ".opus", ".ogg", ".wav", ".wma"},
    "book": {".epub", ".txt", ".md", ".pdf", ".mobi", ".azw3"},
    "image": {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"},
}


# ---------------------------------------------------------------- 配置
def load_conf() -> None:
    try:
        if CONF_FILE.exists():
            data = json.loads(CONF_FILE.read_text(encoding="utf-8"))
            if isinstance(data.get("root"), str) and data["root"].strip():
                STATE["root"] = data["root"]
            if isinstance(data.get("threads"), int) and 1 <= data["threads"] <= 64:
                STATE["threads"] = data["threads"]
            if isinstance(data.get("updates"), dict):
                STATE["updates"] = {
                    "last_check": int(data["updates"].get("last_check", 0) or 0),
                    "auto": bool(data["updates"].get("auto", False)),
                    "github_token": str(data["updates"].get("github_token", "") or ""),
                    "github_client_id": str(data["updates"].get("github_client_id", "") or ""),
                    "github_client_secret": str(data["updates"].get("github_client_secret", "") or ""),
                }
    except Exception as exc:  # 配置坏了不影响启动
        print("[warn] 读取配置失败：%s" % exc)
    os.makedirs(STATE["root"], exist_ok=True)
    plugin_updates.load_persisted(STATE["updates"])
    plugin_updates.set_persist(lambda d: STATE.update({"updates": d}) or save_conf())


def save_conf() -> None:
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    CONF_FILE.write_text(json.dumps(STATE, ensure_ascii=False, indent=2), encoding="utf-8")


def root_path() -> Path:
    return Path(STATE["root"]).expanduser().resolve()


def safe_path(rel: str) -> Path | None:
    """把前端传来的相对路径解析为根目录内的绝对路径；越界返回 None。"""
    root = root_path()
    target = (root / rel.lstrip("/\\").replace("\\", "/")).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    return target


_LAN_CACHE = {"ip": "", "at": 0.0}
_VIRTUAL = re.compile(r"(WSL|VMware|VirtualBox|Loopback|vEthernet|Hyper-V|Bluetooth|Docker|Tailscale)", re.I)


def _ipv4_candidates() -> list[str]:
    ips: list[str] = []
    if sys.platform == "win32":
        try:
            raw = subprocess.run(["ipconfig"], capture_output=True).stdout
            text = raw.decode("gbk", "replace")
            adapter = ""
            for line in text.splitlines():
                if line and not line[0].isspace() and line.rstrip().endswith(":"):
                    adapter = line.strip()
                m = re.search(r"IPv4[^:]*:\s*([0-9]{1,3}(?:\.[0-9]{1,3}){3})", line)
                if m and not _VIRTUAL.search(adapter):
                    ips.append(m.group(1))
        except Exception:
            pass
    else:
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ips.append(info[4][0])
        except Exception:
            pass
    return [ip for ip in ips if not ip.startswith(("127.", "169.254."))]


def lan_ip() -> str:
    """挑一个真实局域网地址，跳过 WSL / Docker / VPN 等虚拟网卡；结果缓存 5 秒。"""
    now = time.time()
    if _LAN_CACHE["ip"] and now - _LAN_CACHE["at"] < 5:
        return _LAN_CACHE["ip"]

    def score(ip: str) -> int:
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        if re.match(r"^172\.(1[6-9]|2\d|3[01])\.", ip):
            return 9  # 容器 / WSL 常用段，最后考虑
        return 3

    cands = sorted(set(_ipv4_candidates()), key=score)
    ip = cands[0] if cands else ""
    if not ip:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("223.5.5.5", 80))
            ip = s.getsockname()[0]
        except Exception:
            ip = "127.0.0.1"
        finally:
            s.close()
    _LAN_CACHE.update({"ip": ip, "at": now})
    return ip


def kind_of(name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    for kind, exts in MEDIA.items():
        if ext in exts:
            return kind
    return "other"


# ---------------------------------------------------------------- 媒体探测（播放器显示真实源规格）
_FFMPEG_CACHE: dict = {"done": False, "path": None}


def _ffmpeg_bin() -> str | None:
    if _FFMPEG_CACHE["done"]:
        return _FFMPEG_CACHE["path"]
    _FFMPEG_CACHE["done"] = True
    exe = shutil.which("ffmpeg")
    if not exe:
        try:
            import imageio_ffmpeg  # type: ignore
            cand = imageio_ffmpeg.get_ffmpeg_exe()
            if cand and os.path.isfile(cand):
                exe = cand
        except Exception:
            exe = None
    _FFMPEG_CACHE["path"] = exe
    return exe


def _channels_count(layout: str) -> int:
    s = (layout or "").lower()
    if s.startswith("mono"):
        return 1
    if s.startswith("stereo"):
        return 2
    m = re.match(r"(\d)\.(\d)", s)
    if m:
        return int(m.group(1)) + int(m.group(2)) + 1
    m = re.search(r"(\d+)\s*channels", s)
    if m:
        return int(m.group(1))
    return 0


def probe_media(full: Path) -> dict:
    """用 ffmpeg -i 读出真实流信息：分辨率、fps、音频编码/声道，供播放器显示源规格。"""
    info: dict = {
        "ok": True, "name": full.name, "size": full.stat().st_size,
        "duration": 0.0, "video": None, "audio": None,
        "container": full.suffix.lower().lstrip("."), "mpegts": False,
    }
    try:
        with open(full, "rb") as fh:
            head = fh.read(1024)
        info["mpegts"] = len(head) > 400 and head[0] == 0x47 and head[188] == 0x47 and head[376] == 0x47
    except OSError:
        pass
    exe = _ffmpeg_bin()
    if not exe:
        return {"ok": False, "error": "未找到 ffmpeg，无法读取源规格", **info}
    try:
        p = subprocess.run([exe, "-hide_banner", "-i", str(full)], capture_output=True, timeout=25)
    except Exception as exc:
        return {"ok": False, "error": str(exc), **info}
    raw = p.stderr or b""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("gbk", "replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("Stream #"):
            continue
        if "Video:" in s and info["video"] is None:
            if "attached pic" in s:
                continue  # mp3/flac 的封面图不是视频流
            vm = re.search(r"Video:\s*([A-Za-z0-9_\-]+)", s)
            rm = re.search(r",\s*(\d{2,5})x(\d{2,5})", s)
            fm = re.search(r"([\d.]+)\s*fps", s) or re.search(r"([\d.]+)\s*tbr", s)
            bm = re.search(r",\s*(\d+)\s*kb/s", s)
            info["video"] = {
                "codec": vm.group(1) if vm else "",
                "width": int(rm.group(1)) if rm else 0,
                "height": int(rm.group(2)) if rm else 0,
                "fps": float(fm.group(1)) if fm else 0.0,
                "bitrateKbps": int(bm.group(1)) if bm else 0,
            }
        elif "Audio:" in s and info["audio"] is None:
            am = re.search(r"Audio:\s*([A-Za-z0-9_\-]+)", s)
            sm = re.search(r",\s*(\d+)\s*Hz,\s*([^,]+)", s)
            bm = re.search(r",\s*(\d+)\s*kb/s", s)
            layout_text = sm.group(2).strip() if sm else ""
            channels = _channels_count(layout_text)
            info["audio"] = {
                "codec": am.group(1) if am else "",
                "sampleRate": int(sm.group(1)) if sm else 0,
                "channels": layout_text,
                "channelsCount": channels,
                "bitrateKbps": int(bm.group(1)) if bm else 0,
                "surround": channels > 2,
                "spatial": bool(re.search(r"atmos|truehd|joc", s, re.I)),
            }
    return info


# ---------------------------------------------------------------- 投屏工具探测
# 外部程序：探测安装状态 + 启动调起 + 安装引导，不内嵌程序本体。
# 库（kind=library）：随后端内嵌的推送线路，探测对应 Python 库是否可导入。
# kind: mirror=屏幕镜像, stream-host=串流服务端, stream-client=串流客户端,
#       bridge=跨设备互联, tool-mirror=外设镜像, library=内嵌推送库
CAST_TOOLS = {
    "deskreen": {
        "name": "Deskreen",
        "desc": "WebRTC 屏幕镜像：手机/平板/电视用浏览器扫码即看",
        "pros": "接收端免装软件，浏览器扫码即可；WebRTC 直连低延迟",
        "kind": "mirror",
        "bins": ["deskreen", "Deskreen"],
        "cands": [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "deskreen" / "Deskreen.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Deskreen" / "Deskreen.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Deskreen" / "Deskreen.exe",
            Path("/Applications/Deskreen.app"),
            Path("/usr/bin/deskreen"),
        ],
        "url": "https://github.com/pavlobu/deskreen/releases",
    },
    "sunshine": {
        "name": "Sunshine",
        "desc": "串流服务端：把电脑画面/游戏高画质低延迟串到 Moonlight 客户端",
        "pros": "自托管开源；支持 4K / HEVC / AV1，低延迟高码率，跨平台主机",
        "kind": "stream-host",
        "bins": ["sunshine", "Sunshine"],
        "cands": [
            Path(os.environ.get("PROGRAMFILES", "")) / "Sunshine" / "Sunshine.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Sunshine" / "Sunshine.exe",
            Path("/usr/bin/sunshine"),
        ],
        "url": "https://github.com/LizardByte/Sunshine/releases",
    },
    "moonlight": {
        "name": "Moonlight",
        "desc": "串流客户端：接收 Sunshine 串流，Win / Mac / Linux / 安卓多端",
        "pros": "多端接收；配合 Sunshine 画质高、延迟低，手柄/触控适配好",
        "kind": "stream-client",
        "bins": ["moonlight", "Moonlight"],
        "cands": [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Moonlight" / "Moonlight.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Moonlight" / "Moonlight.exe",
            Path("/Applications/Moonlight.app"),
            Path("/usr/bin/moonlight"),
        ],
        "url": "https://github.com/moonlight-stream/moonlight-qt/releases",
    },
    "kdeconnect": {
        "name": "KDE Connect",
        "desc": "跨设备互联：远程输入、通知、文件互传与屏幕投射，桌面与手机/平板配对",
        "pros": "同网配对即用；跨端远程输入、通知、文件互传，隐私不出局域网",
        "kind": "bridge",
        "bins": ["kdeconnect-cli", "kdeconnect", "kdeconnectd"],
        "cands": [
            Path(os.environ.get("PROGRAMFILES", "")) / "KDE Connect" / "kdeconnect-cli.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "KDE Connect" / "kdeconnect-cli.exe",
            Path("/usr/bin/kdeconnect-cli"),
        ],
        "url": "https://github.com/KDE/kdeconnect-kde/releases",
    },
    "scrcpy": {
        "name": "scrcpy",
        "desc": "安卓设备屏幕镜像到电脑并可反向控制",
        "pros": "轻量高画质低延迟；USB / 无线均可；手机端免装应用",
        "kind": "tool-mirror",
        "bins": ["scrcpy", "scrcpy.exe"],
        "cands": [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "scrcpy" / "scrcpy.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "scrcpy" / "scrcpy.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "scrcpy.exe",
        ],
        "url": "https://github.com/Genymobile/scrcpy/releases",
    },
    "pychromecast": {
        "name": "Chromecast 推送",
        "desc": "Google Chromecast / Google Cast 设备发现与媒体推送",
        "pros": "原生 Cast 协议；局域网内把视频/音乐推到电视播放",
        "kind": "library",
        "module": "pychromecast",
        "url": "https://github.com/home-assistant-libs/pychromecast",
    },
    "pyatv": {
        "name": "AirPlay 推送",
        "desc": "Apple TV / AirPlay (RAOP) 设备发现与媒体推送",
        "pros": "原生 AirPlay 协议；推送视频/音乐到 Apple TV 与 AirPlay 接收端",
        "kind": "library",
        "module": "pyatv",
        "url": "https://github.com/postlund/pyatv",
    },
}


def _lib_available(module: str) -> bool:
    """内嵌推送库是否可导入（library 类型用）。"""
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def find_cast_tool(tool_id: str) -> str | None:
    """外部程序：PATH → 常见安装目录，返回可执行路径或 None。库类型不适用。"""
    spec = CAST_TOOLS.get(tool_id)
    if not spec or spec.get("kind") == "library":
        return None
    for b in spec.get("bins", []):
        exe = shutil.which(b)
        if exe:
            return exe
    for c in spec.get("cands", []):
        try:
            if c.exists():
                return str(c)
        except OSError:
            pass
    return None


def find_deskreen() -> str | None:
    """兼容旧调用：等价于 find_cast_tool('deskreen')。"""
    return find_cast_tool("deskreen")


def _launch_cast_tool(tool_id: str) -> tuple[dict, int]:
    """启动指定外部投屏程序；库类型不启动程序，返回线路提示。返回 (响应 dict, 状态码)。"""
    spec = CAST_TOOLS.get(tool_id)
    if not spec:
        return {"error": "未知投屏工具：%s" % tool_id}, 400
    if spec.get("kind") == "library":
        if not _lib_available(spec["module"]):
            return {"error": "推送库 %s 未安装" % spec["name"]}, 404
        return {"ok": True, "tool": tool_id, "library": True,
                "message": "%s 为内置推送线路，请在设备列表选择接收端推送" % spec["name"]}, 200
    exe = find_cast_tool(tool_id)
    if not exe:
        return {"error": "未检测到 %s，请先安装" % spec["name"]}, 404
    try:
        if exe.endswith(".app"):
            subprocess.Popen(["open", "-a", exe])
        else:
            subprocess.Popen([exe])
        return {"ok": True, "tool": tool_id}, 200
    except Exception as exc:
        return {"error": str(exc)}, 500


def cast_state() -> dict:
    tools: dict[str, dict] = {}
    for tid, spec in CAST_TOOLS.items():
        is_lib = spec.get("kind") == "library"
        available = _lib_available(spec["module"]) if is_lib else bool(find_cast_tool(tid))
        tools[tid] = {
            "installed": available, "path": "" if is_lib else (find_cast_tool(tid) or ""),
            "url": spec["url"], "name": spec["name"], "desc": spec["desc"],
            "pros": spec.get("pros", ""), "kind": spec["kind"], "library": is_lib,
        }
    # 向后兼容旧字段（deskreen / sunshine）
    desk = tools.get("deskreen", {})
    return {
        "tools": tools,
        "deskreen": desk,
        "sunshine": {"installed": tools.get("sunshine", {}).get("installed", False),
                     "url": CAST_TOOLS["sunshine"]["url"]},
        "lan": lan_ip(),
    }


# ---------------------------------------------------------------- 手机 / USB(ADB)
_PHONE_CACHE = {"at": 0.0, "data": None}


def find_adb() -> str | None:
    """找 adb：PATH → ANDROID_HOME/ANDROID_SDK_ROOT → 常见安装位置。"""
    exe = shutil.which("adb")
    if exe:
        return exe
    cands: list[Path] = []
    for env_key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env_key)
        if val:
            cands.append(Path(val) / "platform-tools" / "adb.exe")
    cands += [
        Path("D:/DevTools/android-sdk/platform-tools/adb.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Android" / "platform-tools" / "adb.exe",
    ]
    for c in cands:
        try:
            if c.is_file():
                return str(c)
        except OSError:
            pass
    return None


def _adb(adb: str, args: list[str], timeout: float = 6.0) -> tuple[int, str]:
    try:
        p = subprocess.run([adb] + args, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
        return p.returncode, out
    except Exception as exc:
        return 1, str(exc)


def _adb_devices(adb: str) -> list[dict]:
    rc, out = _adb(adb, ["devices", "-l"], timeout=6)
    devs: list[dict] = []
    if rc != 0:
        return devs
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            m = re.search(r"model:(\S+)", line)
            devs.append({"serial": parts[0], "model": (m.group(1) if m else parts[0]), "state": "device"})
    return devs


def _phone_wifi_ip(adb: str, serial: str) -> str:
    rc, out = _adb(adb, ["-s", serial, "shell", "ip -4 addr show wlan0"], timeout=5)
    m = re.search(r"inet ((?:\d{1,3}\.){3}\d{1,3})", out) if rc == 0 else None
    return m.group(1) if m else ""


def _phone_reversed(adb: str, serial: str, port: int) -> bool:
    rc, out = _adb(adb, ["-s", serial, "reverse", "--list"], timeout=5)
    return rc == 0 and ("tcp:%d" % port) in out


def phone_state(refresh: bool = False) -> dict:
    """已连接的安卓手机 + USB 反向隧道状态（缓存 3 秒）。"""
    now = time.time()
    port = STATE.get("port", 8765)
    if not refresh and _PHONE_CACHE["data"] is not None and now - _PHONE_CACHE["at"] < 3:
        return _PHONE_CACHE["data"]
    adb = find_adb()
    data = {"adb": adb or "", "devices": [], "reverse": False, "port": port}
    if adb:
        devs = _adb_devices(adb)
        for d in devs:
            d["wifiIp"] = _phone_wifi_ip(adb, d["serial"])
            d["reverse"] = _phone_reversed(adb, d["serial"], port)
        data["devices"] = devs
        data["reverse"] = any(d["reverse"] for d in devs)
    _PHONE_CACHE.update({"at": now, "data": data})
    return data


def phone_open(serial: str = "", rel: str = "", mode: str = "usb") -> dict:
    """在手机浏览器打开工作台或某个文件。

    mode="usb"：adb reverse 把手机 127.0.0.1:端口 映射到本机（USB 线，不依赖 Wi-Fi / 防火墙）；
    mode="lan"：用局域网地址打开（手机和电脑同一 Wi-Fi，需要电脑防火墙放行）。
    """
    adb = find_adb()
    if not adb:
        return {"ok": False, "error": "未找到 adb（Android SDK platform-tools），请安装后重试"}
    devs = _adb_devices(adb)
    if not devs:
        return {"ok": False, "error": "没有检测到已授权 USB 调试的安卓手机（请插好数据线并在手机上允许调试）"}
    serial = serial or devs[0]["serial"]
    if serial not in [d["serial"] for d in devs]:
        return {"ok": False, "error": "指定的手机不在线：%s" % serial}
    port = STATE.get("port", 8765)
    tail = ("?path=" + urllib.parse.quote(rel, safe="")) if rel else ""
    if mode == "lan":
        url = "http://%s:%d/%s" % (lan_ip(), port, tail)
    else:
        rc, out = _adb(adb, ["-s", serial, "reverse", "tcp:%d" % port, "tcp:%d" % port], timeout=8)
        if rc != 0:
            return {"ok": False, "error": "adb reverse 失败：%s" % out.strip()[:200]}
        url = "http://127.0.0.1:%d/%s" % (port, tail)
    cmd = "am start -a android.intent.action.VIEW -d '%s'" % url.replace("'", "'\\''")
    rc2, out2 = _adb(adb, ["-s", serial, "shell", cmd], timeout=12)
    if rc2 != 0 and "Error type 3" in out2:
        return {"ok": False, "error": "手机无法打开链接：%s" % out2.strip()[:200]}
    return {"ok": True, "url": url, "serial": serial, "mode": mode, "adbOut": out2.strip()[:200],
            "state": phone_state(True)}


def phone_reverse(serial: str = "", on: bool = True) -> dict:
    """开启 / 关闭 USB 反向端口映射（adb reverse tcp:端口 tcp:端口）。"""
    adb = find_adb()
    if not adb:
        return {"ok": False, "error": "未找到 adb"}
    devs = _adb_devices(adb)
    if not devs:
        return {"ok": False, "error": "没有检测到已授权的安卓手机"}
    serial = serial or devs[0]["serial"]
    port = STATE.get("port", 8765)
    if on:
        rc, out = _adb(adb, ["-s", serial, "reverse", "tcp:%d" % port, "tcp:%d" % port], timeout=8)
        ok = rc == 0
    else:
        rc, out = _adb(adb, ["-s", serial, "reverse", "--remove", "tcp:%d" % port], timeout=8)
        ok = rc == 0
    return {"ok": ok, "error": "" if ok else out.strip()[:200], "serial": serial,
            "state": phone_state(True)}


# ---------------------------------------------------------------- Windows 防火墙
FIREWALL_RULE = "mtdl-web 8765"


def firewall_rule_exists() -> bool:
    """是否已存在放行本端口入站的防火墙规则（仅限定 LocalSubnet）。"""
    if sys.platform != "win32":
        return True
    try:
        p = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule",
                            "name=" + FIREWALL_RULE], capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        raw = p.stdout or b""
        try:
            out = raw.decode("utf-8")
        except UnicodeDecodeError:
            out = raw.decode("gbk", "replace")
        out += (p.stderr or b"").decode("utf-8", "replace")
        return p.returncode == 0 and ("允许" in out or "Allow" in out)
    except Exception:
        return False


def firewall_fix() -> dict:
    """以管理员身份添加一条入站规则（只允许本地子网访问服务端口），会弹 UAC 确认框。"""
    if sys.platform != "win32":
        return {"ok": True, "note": "非 Windows，无需处理"}
    if firewall_rule_exists():
        return {"ok": True, "already": True}
    port = STATE.get("port", 8765)
    ps = ("New-NetFirewallRule -DisplayName '%s' -Direction Inbound -Action Allow -Protocol TCP "
          "-LocalPort %d -RemoteAddress LocalSubnet -Profile Any" % (FIREWALL_RULE, port))
    try:
        import tempfile
        script_path = Path(tempfile.gettempdir()) / "mtdl_firewall_fix.ps1"
        script_path.write_text(ps + "\r\n", encoding="utf-8-sig")
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
             "Start-Process powershell -Verb RunAs -WindowStyle Hidden -ArgumentList "
             "'-NoProfile','-ExecutionPolicy','Bypass','-File','%s'" % str(script_path)],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:
        return {"ok": False, "error": "无法发起管理员授权：%s" % exc}
    for _ in range(40):
        time.sleep(0.5)
        if firewall_rule_exists():
            return {"ok": True}
    return {"ok": False,
            "error": "未检测到放行结果（UAC 弹窗可能被取消）；请手动允许 TCP %d 端口，或用 USB 数据线直连" % port}


# ---------------------------------------------------------------- 投到电视（DLNA / UPnP）
_TV_CACHE = {"at": 0.0, "devices": [], "error": ""}
_TV_LOCK = threading.Lock()
_TV_CAST = {"id": "", "name": "", "path": "", "state": "", "at": 0.0}
_TV_ACTIONS = {
    "play": ("Play", {"InstanceID": 0, "Speed": 1}),
    "pause": ("Pause", {"InstanceID": 0}),
    "stop": ("Stop", {"InstanceID": 0}),
}

# 手机播放页 /m?path=... 里的「📺 投到电视」按钮与底部面板（__REL__ 会替换成该文件相对路径的 JSON）
def tv_list(refresh: bool = False, timeout: float = 2.3) -> dict:
    """搜索同一 Wi-Fi 里支持 DLNA 投屏的电视（结果缓存 25 秒）。"""
    with _TV_LOCK:
        stale = not _TV_CACHE["devices"] or (time.time() - _TV_CACHE["at"]) > 25
        if refresh or stale:
            try:
                ifaces = _ipv4_candidates() or [lan_ip()]
                devices = tvcast.discover(timeout=timeout, interfaces=ifaces)
                _TV_CACHE.update({"devices": devices, "error": "", "at": time.time()})
            except Exception as exc:
                _TV_CACHE.update({"error": str(exc), "at": time.time()})
        devices = list(_TV_CACHE["devices"])
        err = _TV_CACHE["error"]
    pub = [{
        "id": d["id"], "name": d["name"], "model": d.get("model") or "",
        "manufacturer": d.get("manufacturer") or "", "room": d.get("room") or "",
    } for d in devices]
    return {
        "ok": True, "devices": pub, "count": len(pub), "error": err,
        "lan": lan_ip(), "port": STATE.get("port", 8765), "host": socket.gethostname(),
        "current": dict(_TV_CAST) if _TV_CAST["id"] else None,
    }


def _tv_device(dev_id: str) -> dict | None:
    with _TV_LOCK:
        for d in _TV_CACHE["devices"]:
            if d["id"] == dev_id:
                return d
    return None


def tv_cast(payload: dict) -> dict:
    """让选中的电视播放下载目录里的一个视频/音乐文件。"""
    rel = (payload.get("path") or "").strip()
    full = safe_path(rel)
    if full is None or not full.is_file():
        return {"ok": False, "error": "先在文件树里点开一个视频或音乐文件"}
    if kind_of(full.name) not in ("video", "audio"):
        return {"ok": False, "error": "只有视频 / 音乐文件能投到电视"}
    dev_id = (payload.get("id") or "").strip()
    if not dev_id:
        return {"ok": False, "error": "先选择一台电视"}
    dev = _tv_device(dev_id)
    if dev is None:
        tv_list(refresh=True)
        dev = _tv_device(dev_id)
    if dev is None:
        return {"ok": False, "error": "这台电视不在线了，点「刷新」重新搜索"}
    port = STATE.get("port", 8765)
    url = "http://%s:%d/api/stream?path=%s" % (lan_ip(), port, urllib.parse.quote(rel, safe=""))
    mime = tvcast.mime_for(full.name)
    try:
        info = tvcast.cast(dev, url, title=full.name, mime=mime, size=full.stat().st_size)
    except Exception as exc:
        return {"ok": False, "error": "电视没有接受投屏：%s" % exc}
    _TV_CAST.update({"id": dev_id, "name": dev["name"], "path": rel,
                     "state": info.get("state", ""), "at": time.time()})
    return {"ok": True, "url": url, "mime": mime, "state": info.get("state", ""),
            "device": {"id": dev_id, "name": dev["name"]}}


def tv_action(payload: dict) -> dict:
    """控制电视播放：play / pause / stop / status。"""
    act = (payload.get("action") or "status").strip().lower()
    dev_id = (payload.get("id") or _TV_CAST.get("id") or "").strip()
    dev = _tv_device(dev_id) if dev_id else None
    if dev is None:
        return {"ok": False, "error": "没有正在投屏的电视"}
    try:
        if act in _TV_ACTIONS:
            name, args = _TV_ACTIONS[act]
            tvcast.soap(dev, name, args)
            time.sleep(0.15)
        info = tvcast.transport_info(dev)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    state = info.get("state", "")
    if dev_id == _TV_CAST.get("id"):
        _TV_CAST["state"] = state
    return {"ok": True, "state": state, "device": {"id": dev_id, "name": dev.get("name", "")}}


def lib_devices(protocol: str, timeout: float = 4.0) -> dict:
    """发现 Chromecast / AirPlay 接收设备（库线路）。"""
    protocol = (protocol or "").strip().lower()
    if protocol == "chromecast":
        devices, err = cast_libs.discover_chromecasts(timeout)
    elif protocol == "airplay":
        devices, err = cast_libs.discover_airplay(timeout)
    else:
        return {"ok": False, "error": "未知协议：%s" % protocol}
    return {"ok": True, "protocol": protocol, "devices": devices, "error": err,
            "lan": lan_ip(), "port": STATE.get("port", 8765)}


def lib_cast(payload: dict) -> dict:
    """把下载目录里的媒体推送到 Chromecast / AirPlay 设备（库线路）。"""
    protocol = (payload.get("protocol") or "").strip().lower()
    rel = (payload.get("path") or "").strip()
    dev_id = (payload.get("id") or "").strip()
    full = safe_path(rel)
    if full is None or not full.is_file():
        return {"ok": False, "error": "先在文件树里点开一个视频或音乐文件"}
    if kind_of(full.name) not in ("video", "audio"):
        return {"ok": False, "error": "只有视频 / 音乐文件能投屏"}
    if not dev_id:
        return {"ok": False, "error": "先选择一台设备"}
    port = STATE.get("port", 8765)
    url = "http://%s:%d/api/stream?path=%s" % (lan_ip(), port, urllib.parse.quote(rel, safe=""))
    mime = tvcast.mime_for(full.name)
    if protocol == "chromecast":
        res = cast_libs.push_chromecast(dev_id, url, full.name, mime)
    elif protocol == "airplay":
        res = cast_libs.push_airplay(dev_id, url, full.name, mime)
    else:
        return {"ok": False, "error": "未知协议：%s" % protocol}
    if res.get("ok"):
        res.update({"url": url, "mime": mime, "device": {"id": dev_id}})
    return res


# ---------------------------------------------------------------- 文件树
def _is_temp_name(name: str) -> bool:
    """下载中的临时文件/临时目录：完成前不出现在文件树里。"""
    n = name.lower()
    if n.startswith(".") or n == "state.json":
        return True
    return (n.endswith((".mtdl.part", ".mtdl.d", ".part", ".ytdl", ".aria2"))
            or ".part-frag" in n or ".ytdl." in n)


def build_tree(rel: str = "", depth: int = 0) -> list[dict]:
    base = safe_path(rel)
    if base is None or not base.is_dir() or depth > 6:
        return []
    out: list[dict] = []
    try:
        entries = sorted(base.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError:
        return []
    for p in entries:
        # 跳过隐藏项与引擎的临时文件/分片目录（yt-dlp 的 .part / .part-FragN / .ytdl，内置引擎的 .mtdl.d）
        if _is_temp_name(p.name):
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        child_rel = (Path(rel) / p.name).as_posix() if rel else p.name
        node = {
            "name": p.name,
            "path": child_rel,
            "dir": p.is_dir(),
            "kind": "dir" if p.is_dir() else kind_of(p.name),
            "size": 0 if p.is_dir() else st.st_size,
            "mtime": int(st.st_mtime),
        }
        if p.is_dir():
            node["children"] = build_tree(child_rel, depth + 1)
        out.append(node)
    return out


# ---------------------------------------------------------------- 本机目录浏览（改下载路径用）
def _list_drives() -> list[dict]:
    """列出本机磁盘（Windows 返回每个盘符；其他系统返回根与用户目录）。"""
    out: list[dict] = []
    if sys.platform == "win32":
        letters: list[str] = []
        try:
            import ctypes
            mask = ctypes.windll.kernel32.GetLogicalDrives()
            letters = [chr(65 + i) for i in range(26) if mask & (1 << i)]
        except Exception:
            letters = [c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(c + ":\\")]
        for letter in letters:
            root = letter + ":\\"
            label = ""
            try:
                import ctypes
                buf = ctypes.create_unicode_buffer(261)
                if ctypes.windll.kernel32.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0):
                    label = buf.value.strip()
            except Exception:
                label = ""
            name = ("%s (%s:)" % (label, letter)) if label else ("本地磁盘 (%s:)" % letter)
            out.append({"name": name, "path": root, "dir": True})
    else:
        out.append({"name": "/", "path": "/", "dir": True})
        home = str(Path.home())
        if home != "/":
            out.append({"name": "用户目录 (~)", "path": home, "dir": True})
    return out


def fs_list(path: str = "") -> dict:
    """浏览本机目录：path 为空 → 磁盘列表；否则 → 该目录下的子文件夹。"""
    raw = (path or "").strip().strip('"')
    if not raw:
        return {"ok": True, "path": "", "parent": "", "dirs": _list_drives()}
    p = Path(raw).expanduser()
    try:
        p = p.resolve()
    except OSError:
        pass
    if not p.is_dir():
        return {"ok": False, "error": "目录不存在：%s" % raw, "path": str(p), "parent": "", "dirs": []}
    parent = str(p.parent) if p.parent != p else ""
    dirs: list[dict] = []
    try:
        with os.scandir(p) as it:
            entries = list(it)
    except PermissionError:
        return {"ok": False, "error": "没有权限读取该目录", "path": str(p), "parent": parent, "dirs": []}
    except OSError as exc:
        return {"ok": False, "error": str(exc), "path": str(p), "parent": parent, "dirs": []}
    for e in entries:
        try:
            if e.name.startswith(".") or not e.is_dir():
                continue
            if sys.platform == "win32":
                try:
                    st = e.stat(follow_symlinks=False)
                    if getattr(st, "st_file_attributes", 0) & 0x2:  # 隐藏目录不展示
                        continue
                except OSError:
                    pass
            dirs.append(e.name)
        except OSError:
            continue
    dirs.sort(key=lambda n: n.lower())
    return {"ok": True, "path": str(p), "parent": parent,
            "dirs": [{"name": n, "path": str(p / n), "dir": True} for n in dirs]}


def newest_file(since: float) -> str | None:
    root = root_path()
    best, best_t = None, since - 1
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and not _is_temp_name(d)]
        for fn in filenames:
            if _is_temp_name(fn):
                continue
            fp = Path(dirpath) / fn
            try:
                t = fp.stat().st_mtime
            except OSError:
                continue
            if t > best_t:
                best, best_t = fp, t
    if not best:
        return None
    try:
        return best.relative_to(root).as_posix()
    except ValueError:
        return None


# ---------------------------------------------------------------- 爬取任务
_PROXY_KEYS = ("http_proxy", "https_proxy", "all_proxy", "ftp_proxy",
               "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY")


def _engine_env() -> dict:
    """给子进程干净环境：清掉连不上的代理变量，并固定子进程 stdout 为 UTF-8。

    子进程的输出被管道接走时，Windows 下 Python 默认用 GBK 编码，服务端按 UTF-8
    读会把中文标题读成乱码（下载记进度、文件名都会受影响），所以这里强制 UTF-8。
    """
    env = dict(os.environ)
    for k in _PROXY_KEYS:
        v = env.get(k)
        if not v:
            continue
        try:
            u = urllib.parse.urlparse(v if "://" in v else "http://" + v)
            s = socket.create_connection((u.hostname, u.port or 80), timeout=0.35)
            s.close()
        except Exception:
            env.pop(k, None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    browser_dir = _browser_bundle_dir()
    if browser_dir is not None:
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_dir)
    return env


def _out_name(title: str) -> str:
    t = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", title or "")
    t = re.sub(r"\s+", " ", t).strip(" .")
    return t[:80]


def _as_int(v) -> int:
    """宽松转整数；空/非法返回 0。"""
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _mtdl_cmd(*parts: str) -> list[str]:
    """下载引擎命令前缀：打包版走 exe 自身子命令，源码版走 mtdl.py。"""
    if FROZEN:
        return [EXE, "--engine", *parts]
    return [sys.executable, str(MTDL), *parts]


def _inspect_cmd(*parts: str) -> list[str]:
    """候选识别引擎命令前缀：打包版走 exe 自身子命令，源码版走 mtdl_inspect.py。"""
    if FROZEN:
        return [EXE, "--inspect", *parts]
    return [sys.executable, str(INSPECT), *parts]


def _run_inspect(url: str, query: str = "") -> dict:
    """调 mtdl_inspect 识别页面上可下载的视频/音乐/小说候选。"""
    if not FROZEN and not INSPECT.is_file():
        raise RuntimeError("缺少候选识别引擎：%s" % INSPECT.name)
    cmd = _inspect_cmd(url, "--json", "--timeout", "22", "--render")
    if query:
        cmd += ["--query", query]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=90, env=_engine_env(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    out = (proc.stdout or "").strip()
    if not out:
        raise RuntimeError(((proc.stderr or "").strip() or "识别进程没有输出")[-300:])
    try:
        data = json.loads(out)
    except ValueError:
        raise RuntimeError(out[-300:])
    if data.get("ok") is False:
        raise RuntimeError(data.get("error") or "页面识别失败")
    return data


def _item_cmd(task: dict, item: dict) -> list[str]:
    """为一个候选拼出引擎命令：视频/音乐走 download，小说走 book。"""
    url = (item.get("url") or task["url"]).strip()
    kind = (item.get("kind") or task.get("kind") or "").lower()
    title = _out_name(item.get("title") or task.get("title") or "")
    root = str(root_path())
    threads = str(task.get("threads") or STATE["threads"])
    if kind == "book":
        cmd = _mtdl_cmd("book", url, "-d", root)
        if title:
            cmd += ["--out-name", title]
        start = _as_int(item.get("start"))
        end = _as_int(item.get("end"))
        if start and start >= 1:
            cmd += ["--start", str(start)]
        if end and end >= 1:
            cmd += ["--end", str(end)]
        return cmd
    cmd = _mtdl_cmd("download", url, "-d", root, "-n", threads)
    if task.get("audio"):
        cmd += ["--mp3"]
    if task.get("quality") and task["quality"] != "best":
        cmd += ["-q", task["quality"]]
    eng = task.get("engine")
    # scrapling 是反爬侦察/渲染层（识别阶段已强制 --render），不是独立下载线路；
    # 引擎 --engine 仅接受 ytdlp/gallery-dl/streamlink/aria2/http，scrapling 回退自动路由。
    if eng and eng not in ("auto", "scrapling"):
        cmd += ["--engine", eng]
    if task.get("cobalt"):
        cmd += ["--cobalt", task["cobalt"]]
    ref = item.get("referer") or task.get("referer")
    if ref:
        cmd += ["--referer", ref]
    if title:
        cmd += ["--out-name", title]
    return cmd


def _exec_cmd(cmd: list[str], task: dict, offset: float, scale: float) -> list[str]:
    """跑一条引擎命令，实时把进度/完成路径写回 task；返回本次新增的文件（相对根目录）。"""
    task["cmd"] = " ".join(cmd[2:])
    task["message"] = "正在解析…"
    task["updated"] = time.time()
    started = time.time()
    found: list[str] = []
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", bufsize=1, env=_engine_env(),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert proc.stdout is not None
    for raw in proc.stdout:
        line = raw.strip()
        if not line:
            continue
        m = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", line)
        if m:
            try:
                task["progress"] = min(100.0, offset + scale * float(m.group(1)) / 100.0)
            except ValueError:
                pass
        fm = re.search(r"^\[完成\]\s+(.+?)\s{2,}", line)
        if fm:
            p = Path(fm.group(1).strip())
            try:
                rel = p.resolve().relative_to(root_path()).as_posix()
                if rel not in found:
                    found.append(rel)
            except (ValueError, OSError):
                pass
        task["message"] = line[:160]
        task["updated"] = time.time()
    code = proc.wait()
    if code != 0:
        raise RuntimeError(task.get("message") or "引擎退出码 %d" % code)
    if not found:
        nf = newest_file(started)
        if nf:
            found.append(nf)
    return found


def run_task(task: dict) -> None:
    items = task.get("items") or [{
        "url": task["url"], "kind": task.get("kind") or "",
        "title": task.get("title") or "", "referer": task.get("referer") or "",
    }]
    n = max(1, len(items))
    files: list[str] = list(task.get("files") or [])
    try:
        for i, item in enumerate(items):
            cmd = _item_cmd(task, item)
            got = _exec_cmd(cmd, task, offset=100.0 * i / n, scale=100.0 / n)
            for rel in got:
                if rel not in files:
                    files.append(rel)
            task["files"] = list(files)
            if files:
                task["file"] = files[0]
        if task.get("status") == "cancelled":
            task["message"] = "已取消"
        else:
            task["status"] = "done"
            task["progress"] = 100.0
            task["message"] = ("已下载 %d 个文件" % len(files)) if n > 1 else "已下载完成"
    except Exception as exc:
        task["status"] = "failed"
        task["message"] = "失败：%s" % (str(exc) or "未知错误")[:200]
    finally:
        task["ended"] = time.time()


TASK_Q: "queue.Queue[str]" = queue.Queue()
_WORKER: threading.Thread | None = None


def _worker_loop() -> None:
    """单线程串行执行：一次只跑一个下载任务（内置引擎并发限制在单任务内）。"""
    while True:
        tid = TASK_Q.get()
        try:
            with LOCK:
                task = TASKS.get(tid)
            if not task or task.get("status") == "cancelled":
                continue
            with LOCK:
                task["status"] = "running"
                task["message"] = "开始下载…"
                task["updated"] = time.time()
            run_task(task)
        except Exception as exc:
            if task is not None:
                task["status"] = "failed"
                task["message"] = "任务异常：%s" % exc
                task["ended"] = time.time()
        finally:
            TASK_Q.task_done()


def _ensure_worker() -> None:
    global _WORKER
    if _WORKER is None or not _WORKER.is_alive():
        _WORKER = threading.Thread(target=_worker_loop, daemon=True, name="mtdl-worker")
        _WORKER.start()


def _clean_items(payload: dict, fallback_url: str) -> list[dict]:
    raw = payload.get("items")
    out: list[dict] = []
    if isinstance(raw, list):
        for it in raw[:200]:
            if not isinstance(it, dict):
                continue
            u = (it.get("url") or "").strip()
            if not u.lower().startswith(("http://", "https://")):
                continue
            item = {
                "url": u,
                "kind": (it.get("kind") or "").lower(),
                "title": (it.get("title") or "").strip()[:160],
                "referer": (it.get("referer") or "").strip() or fallback_url,
            }
            start, end = _as_int(it.get("start")), _as_int(it.get("end"))
            if start >= 1:
                item["start"] = start
            if end >= 1:
                item["end"] = end
            out.append(item)
    if not out:
        out.append({"url": fallback_url, "kind": (payload.get("kind") or "").lower(),
                    "title": (payload.get("title") or "").strip()[:160],
                    "referer": (payload.get("referer") or "").strip()})
    return out


def start_task(payload: dict) -> tuple[dict | None, str]:
    url = (payload.get("url") or "").strip()
    items = _clean_items(payload, url)
    if not items or not all(i["url"].lower().startswith(("http://", "https://")) for i in items):
        return None, "请输入以 http:// 或 https:// 开头的网址"
    task = {
        "id": "%d%03d" % (int(time.time() * 1000), int(time.time_ns() % 997)),
        "url": url,
        "kind": (payload.get("kind") or "").lower(),
        "title": (payload.get("title") or "").strip()[:160],
        "referer": (payload.get("referer") or "").strip(),
        "items": items,
        "quality": payload.get("quality") or "best",
        "audio": bool(payload.get("audio")),
        "engine": payload.get("engine") or "auto",
        "cobalt": (payload.get("cobalt") or "").strip(),
        "threads": int(payload.get("threads") or STATE["threads"]),
        "status": "queued",
        "progress": 0.0,
        "message": "排队中…",
        "file": None,
        "files": [],
        "started": time.time(),
        "updated": time.time(),
    }
    with LOCK:
        TASKS[task["id"]] = task
        if len(TASKS) > 200:  # 只留最近的任务
            keep = sorted(TASKS, key=lambda x: TASKS[x]["started"])[-150:]
            for k in list(TASKS):
                if k not in keep and TASKS[k].get("status") not in ("running", "queued"):
                    TASKS.pop(k, None)
    _ensure_worker()
    TASK_Q.put(task["id"])
    return task, ""


def task_view(task: dict) -> dict:
    """返回给前端的任务副本（去掉内部字段）。"""
    return {k: v for k, v in task.items() if k not in ("items", "ends")}


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "mtdl-web"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 静音默认日志
        pass

    # ---- 工具
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _redirect(self, target: str):
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _oauth_redirect_uri(self) -> str:
        host = self.headers.get("Host") or "127.0.0.1:8765"
        return "http://%s/api/github/oauth/callback" % host

    def _static(self, rel: str):
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            return self._json({"error": "forbidden"}, 403)
        if not target.is_file():
            return self._json({"error": "not found"}, 404)
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_file(self, full: Path):
        size = full.stat().st_size
        ctype = mimetypes.guess_type(str(full))[0] or "application/octet-stream"
        if ctype == "text/plain":
            ctype = "text/plain; charset=utf-8"
        start, end, code = 0, size - 1, 200
        rng = self.headers.get("Range")
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng.strip())
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = int(m.group(2))
                if end >= size:
                    end = size - 1
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        try:
            with open(full, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def _qr(self, text: str):
        """本地生成二维码 PNG（python qrcode + Pillow），不再依赖外网二维码服务。"""
        try:
            import qrcode
            img = qrcode.make(text[:600])
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            data = buf.getvalue()
        except Exception as exc:
            return self._json({"error": "二维码生成失败：%s" % exc}, 500)
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _mobile(self, _rel: str = ""):
        """手机版工作台：单页应用 mobile.html（?path= 路由由前端脚本解析）。"""
        page = WEB_DIR / "mobile.html"
        if not page.is_file():
            return self._json({"error": "缺少手机版页面 mobile.html"}, 500)
        try:
            data = page.read_bytes()
        except OSError as exc:
            return self._json({"error": "读取手机版页面失败：%s" % exc}, 500)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")
        except Exception:
            return {}

    # ---- GET
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            return self._static("index.html")
        if path.startswith("/static/"):
            return self._static(path[len("/static/"):])
        if path == "/favicon.ico":
            # 204 不能带 body，否则会破坏 keep-alive 连接，导致后续资源加载失败
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path == "/api/state":
            return self._json({
                "root": STATE["root"], "threads": STATE["threads"],
                "cast": cast_state(), "engine": (EXE if FROZEN else str(MTDL)),
                "engineExists": FROZEN or MTDL.is_file(), "frozen": FROZEN,
            })
        if path == "/api/phone":
            return self._json(phone_state(refresh=(qs.get("refresh") or [""])[0] == "1"))
        if path == "/api/tv/list":
            return self._json(tv_list(refresh=(qs.get("refresh") or [""])[0] == "1"))
        if path == "/api/cast/devices":
            return self._json(lib_devices((qs.get("protocol") or [""])[0]))
        if path == "/api/updates":
            return self._json(plugin_updates.status())
        if path == "/api/github/oauth/start":
            redirect_uri = (qs.get("redirect_uri") or [""])[0].strip() or self._oauth_redirect_uri()
            url, err = plugin_updates.oauth_start_url(redirect_uri)
            if err:
                return self._json({"ok": False, "error": err, "oauth_configured": False}, 200)
            return self._json({"ok": True, "url": url, "redirect_uri": redirect_uri})
        if path == "/api/github/oauth/callback":
            code = (qs.get("code") or [""])[0].strip()
            redirect_uri = (qs.get("redirect_uri") or [""])[0].strip() or self._oauth_redirect_uri()
            res = plugin_updates.exchange_oauth_code(code, redirect_uri)
            target = "/?github=" + ("authorized" if res.get("ok") else "failed")
            return self._redirect(target)
        if path == "/m":
            return self._mobile((qs.get("path") or [""])[0])
        if path == "/api/qr":
            text = (qs.get("text") or [""])[0].strip()
            if not text:
                return self._json({"error": "缺少 text 参数"}, 400)
            return self._qr(text)
        if path == "/api/files":
            return self._json({"root": STATE["root"], "tree": build_tree()})
        if path == "/api/fs":
            # 只在服务本机可用：给前端「改路径」的内嵌目录树用，避免把整个文件系统暴露给局域网设备
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                return self._json({"ok": False, "error": "只能在本机上浏览目录"}, 403)
            return self._json(fs_list((qs.get("path") or [""])[0]))
        if path == "/api/tasks":
            with LOCK:
                items = sorted(
                    TASKS.values(),
                    key=lambda t: (0 if t.get("status") == "running" else 1 if t.get("status") == "queued" else 2,
                                   -t["started"]),
                )[:20]
                items = [task_view(t) for t in items]
            return self._json({"tasks": items})
        if path == "/api/task":
            tid = (qs.get("id") or [""])[0]
            with LOCK:
                t = TASKS.get(tid)
            return self._json(task_view(t) if t else {"error": "no such task"}, 200 if t else 404)
        if path == "/api/stream":
            rel = (qs.get("path") or [""])[0]
            full = safe_path(rel)
            if full is None or not full.is_file():
                return self._json({"error": "文件不存在或路径非法"}, 404)
            return self._send_file(full)
        if path == "/api/media-info":
            rel = (qs.get("path") or [""])[0]
            full = safe_path(rel)
            if full is None or not full.is_file():
                return self._json({"ok": False, "error": "文件不存在或路径非法"}, 404)
            return self._json(probe_media(full))
        if path == "/api/text":
            rel = (qs.get("path") or [""])[0]
            full = safe_path(rel)
            if full is None or not full.is_file():
                return self._json({"error": "文件不存在或路径非法"}, 404)
            try:
                data = full.read_bytes()[:2_000_000]
                for enc in ("utf-8", "gb18030", "utf-16"):
                    try:
                        return self._json({"text": data.decode(enc)})
                    except UnicodeDecodeError:
                        continue
                return self._json({"text": data.decode("utf-8", "replace")})
            except OSError as exc:
                return self._json({"error": str(exc)}, 500)
        if path == "/api/reveal":
            rel = (qs.get("path") or [""])[0]
            full = root_path() if not rel else safe_path(rel)
            if full is None or not full.exists():
                return self._json({"error": "路径不存在"}, 404)
            try:
                if sys.platform == "win32":
                    if full.is_dir():
                        os.startfile(str(full))  # noqa: S606
                    else:
                        subprocess.Popen(["explorer", "/select,", str(full)])
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", "-R" if full.is_file() else "", str(full)])
                else:
                    subprocess.Popen(["xdg-open", str(full.parent if full.is_file() else full)])
                return self._json({"ok": True})
            except Exception as exc:
                return self._json({"error": str(exc)}, 500)
        if path == "/api/cast/launch":
            tool = (qs.get("tool") or ["deskreen"])[0]
            res, code = _launch_cast_tool(tool)
            return self._json(res, code)
        return self._json({"error": "not found", "path": path}, 404)

    # ---- POST
    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        body = self._body()

        if path == "/api/delete":
            rel = (body.get("path") or "").strip()
            if not rel:
                return self._json({"error": "缺少文件路径"}, 400)
            full = safe_path(rel)
            if full is None:
                return self._json({"error": "路径非法"}, 400)
            if full == root_path():
                return self._json({"error": "不能删除下载根目录"}, 400)
            if not full.exists():
                return self._json({"error": "文件不存在"}, 404)
            is_dir = full.is_dir()
            try:
                if is_dir:
                    # 删除文件夹：连同其中的内容一起（根目录在内，已在上面挡掉）
                    shutil.rmtree(full)
                else:
                    os.remove(full)  # 彻底删除：不进回收站
            except OSError as exc:
                return self._json({"error": "删除失败：%s" % exc}, 400)
            return self._json({"ok": True, "path": rel, "name": full.name, "dir": is_dir})
        if path == "/api/mkdir":
            parent_rel = (body.get("path") or "").strip().strip("/\\")
            name = (body.get("name") or "").strip()
            if not name:
                return self._json({"error": "缺少文件夹名称"}, 400)
            if name in (".", "..") or "/" in name or "\\" in name:
                return self._json({"error": "文件夹名称不能包含路径分隔符"}, 400)
            if re.search(r'[<>:"|?*]', name) or name.endswith((".", " ")):
                return self._json({"error": "文件夹名称包含非法字符"}, 400)
            if len(name) > 100:
                return self._json({"error": "文件夹名称太长"}, 400)
            stem = name.split(".")[0].upper()
            if stem in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(COM|LPT)[1-9]", stem):
                return self._json({"error": "这是系统保留名称，换一个"}, 400)
            parent = safe_path(parent_rel) if parent_rel else root_path()
            if parent is None:
                return self._json({"error": "路径非法"}, 400)
            if not parent.exists() or not parent.is_dir():
                return self._json({"error": "上级文件夹不存在"}, 404)
            target = parent / name
            if target.exists():
                return self._json({"error": "已存在同名文件或文件夹"}, 400)
            try:
                target.mkdir()
            except OSError as exc:
                return self._json({"error": "新建文件夹失败：%s" % exc}, 400)
            child_rel = (Path(parent_rel) / name).as_posix() if parent_rel else name
            return self._json({"ok": True, "path": child_rel, "name": name})
        if path == "/api/config":
            new_root = (body.get("root") or "").strip()
            if not new_root:
                return self._json({"error": "路径为空"}, 400)
            p = Path(new_root).expanduser()
            try:
                p.mkdir(parents=True, exist_ok=True)
                p = p.resolve()
            except OSError as exc:
                return self._json({"error": "无法创建目录：%s" % exc}, 400)
            STATE["root"] = str(p)
            if isinstance(body.get("threads"), int) and 1 <= body["threads"] <= 64:
                STATE["threads"] = body["threads"]
            save_conf()
            return self._json({"ok": True, "root": STATE["root"]})
        if path == "/api/inspect":
            u = (body.get("url") or "").strip()
            if not u.lower().startswith(("http://", "https://")):
                return self._json({"ok": False, "error": "请先填写以 http:// 或 https:// 开头的网页链接"},
                                  400)
            q = (body.get("query") or "").strip()
            try:
                data = _run_inspect(u, q)
            except Exception as exc:
                return self._json({"ok": False, "error": "页面识别失败：%s" % exc, "url": u,
                                   "candidates": [], "total": 0}, 200)
            data["ok"] = True
            return self._json(data)
        if path == "/api/crawl":
            task, err = start_task(body)
            if task is None:
                return self._json({"error": err}, 400)
            return self._json({"task": task_view(task)})
        if path == "/api/firewall/fix":
            res = firewall_fix()
            return self._json(res, 200 if res.get("ok") else 400)
        if path == "/api/phone/open":
            res = phone_open((body.get("serial") or "").strip(), (body.get("path") or "").strip(),
                             "lan" if body.get("mode") == "lan" else "usb")
            return self._json(res, 200 if res.get("ok") else 400)
        if path == "/api/phone/reverse":
            res = phone_reverse((body.get("serial") or "").strip(), bool(body.get("on", True)))
            return self._json(res, 200 if res.get("ok") else 400)
        if path == "/api/tv/cast":
            res = tv_cast(body)
            return self._json(res, 200 if res.get("ok") else 400)
        if path == "/api/cast/push":
            res = lib_cast(body)
            return self._json(res, 200 if res.get("ok") else 400)
        if path == "/api/tv/action":
            res = tv_action(body)
            return self._json(res, 200 if res.get("ok") else 400)
        if path == "/api/cast/launch":
            tool = (body.get("tool") or "deskreen").strip()
            res, code = _launch_cast_tool(tool)
            return self._json(res, code)
        if path == "/api/updates/check":
            plugin_updates.check_now()
            return self._json({"ok": True, "message": "正在检查更新…"})
        if path == "/api/updates/upgrade":
            res = plugin_updates.upgrade((body.get("id") or "").strip())
            return self._json(res, 200 if res.get("ok") else 400)
        if path == "/api/updates/auto":
            plugin_updates.set_auto(bool(body.get("on", False)))
            return self._json({"ok": True, "auto": plugin_updates.status()["auto"]})
        if path == "/api/github/login":
            res = plugin_updates.set_github_token(body.get("token", ""))
            return self._json(res, 200 if res.get("ok") else 400)
        if path == "/api/github/logout":
            res = plugin_updates.clear_github_token()
            return self._json(res)
        if path == "/api/github/oauth-app":
            plugin_updates.set_oauth_app(body.get("client_id", ""), body.get("client_secret", ""))
            return self._json({"ok": True, "github": plugin_updates.github_status()})
        return self._json({"error": "not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # 打包版：同一个 exe 充当「子进程引擎」（下载 / 候选识别 / yt-dlp）
    if argv and argv[0] in ("--engine", "--inspect", "--ytdlp"):
        mode, rest = argv[0], argv[1:]
        try:
            if mode == "--engine":
                import mtdl
                return int(mtdl.main(rest) or 0)
            if mode == "--inspect":
                import mtdl_inspect
                return int(mtdl_inspect.main(rest) or 0)
            import yt_dlp
            return int(yt_dlp.main(rest) or 0)
        except SystemExit as exc:  # argparse 帮助 / 参数错误
            return int(exc.code or 0) if isinstance(exc.code, int) else 1
        except Exception as exc:
            print("[error] %s" % exc, file=sys.stderr)
            return 1
    ap = argparse.ArgumentParser(description="mtdl 本地网页服务")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default=HOST,
                    help="监听地址：默认 0.0.0.0（手机/局域网可访问）；只想本机用可写 127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)

    STATE["port"] = args.port
    load_conf()
    plugin_updates.start_scheduler()
    if not FROZEN and not MTDL.is_file():
        print("[warn] 未找到下载引擎：%s" % MTDL)
    if not WEB_DIR.joinpath("index.html").is_file():
        print("[error] 缺少前端文件：%s" % WEB_DIR)
        return 2
    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as exc:
        print("[error] 端口 %d 不可用：%s" % (args.port, exc))
        return 2
    url = "http://%s:%d/" % ("127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host, args.port)
    print("mtdl web 已启动")
    print("  本机：%s" % url)
    print("  局域网：http://%s:%d/  （手机/平板同网可直接访问）" % (lan_ip(), args.port))
    print("  手机 USB：插好数据线（开启 USB 调试）后，在右侧「投屏 → USB 打开到手机」一键打开")
    print("  下载目录：%s" % STATE["root"])
    print("  停止：Ctrl+C")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
