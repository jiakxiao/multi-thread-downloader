# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：把 app/server.py 冻结为单文件 MTDownloader.exe。

用法（在项目根目录）：
    python -m PyInstaller --noconfirm --clean build_tools/mtdl.spec
"""
import os
import sys

from PyInstaller.utils.hooks import collect_all

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = []
binaries = []
hiddenimports = []

# 依赖自带数据/二进制的包：yt-dlp（提取器 + 数据）、imageio-ffmpeg（内置 ffmpeg.exe）、
# scrapling/patchright 渲染链路（Scrapling 侦察 + 反检测 Chromium 驱动；含 driver/node.exe）。
# 浏览器二进制（Chromium 等）体积大，外置在 EXE 同级 ms-playwright 目录，不内联进本 EXE。
_BUNDLE_PKGS = (
    "yt_dlp",
    "imageio_ffmpeg",
    "gallery_dl",
    "streamlink",
    "scrapling",
    "patchright",
    "playwright_blocker",
    "browserforge",
    "apify_fingerprint_datapoints",
    "msgspec",
    "w3lib",
    "tld",
    "protego",
    "netaddr",
    "cssselect",
    "frostwork",
    "pyee",
    "anyio",
    "typing_extensions",
    "curl_cffi",
    "lxml",
    # Chromecast / AirPlay 推送库（pychromecast / pyatv）及其发现/编解码依赖
    "pychromecast",
    "casttube",
    "pyatv",
    "zeroconf",
    "ifaddr",
    "miniaudio",
    "srptools",
    "tinytag",
    "tabulate",
    "aiohttp",
    "pydantic",
    "protobuf",
)
for pkg in _BUNDLE_PKGS:
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

datas += [(os.path.join(ROOT, "app", "web"), "app/web")]
datas += [(os.path.join(ROOT, "skills", "multi-thread-downloader", "scripts", "mtdl.py"), "scripts")]
datas += [(os.path.join(ROOT, "skills", "multi-thread-downloader", "scripts", "mtdl_inspect.py"), "scripts")]

hiddenimports += [
    "mtdl", "mtdl_inspect", "tvcast", "cast_libs", "plugin_updates", "qrcode", "PIL", "PIL.Image",
    "gallery_dl", "streamlink",
    # Chromecast / AirPlay 推送库
    "pychromecast", "casttube", "pyatv", "zeroconf", "ifaddr", "miniaudio",
    "srptools", "tinytag", "tabulate", "aiohttp", "pydantic", "protobuf",
    # Scrapling / patchright 渲染链路（动态导入的 fetcher / 浏览器会话）
    "scrapling.fetchers", "scrapling.fetchers.stealth_chrome",
    "scrapling.engines._browsers._stealth",
    "patchright.sync_api", "patchright.async_api",
    "playwright_blocker", "browserforge", "apify_fingerprint_datapoints",
    "msgspec", "w3lib", "tld", "protego", "netaddr", "cssselect",
    "frostwork", "pyee",
]

a = Analysis(
    [os.path.join(ROOT, "app", "server.py")],
    pathex=[
        os.path.join(ROOT, "app"),
        os.path.join(ROOT, "skills", "multi-thread-downloader", "scripts"),
    ],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MTDownloader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(ROOT, "build_tools", "app_icon.ico"),
)
