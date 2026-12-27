"""投屏推送库线路：Chromecast (pychromecast) / AirPlay (pyatv)。

设计原则：
- 仅在对应 Python 库可导入时工作；库未安装时返回明确提示，不抛异常。
- 本机无接收设备时，发现接口安全返回空列表（不报错）。
- 外部投屏程序（Deskreen/Sunshine/Moonlight/KDE Connect/scrcpy）不走本模块，
  它们由 server.py 探测可执行文件并直接调起。
"""

import asyncio
import importlib.util
import threading

_LOCK = threading.Lock()


def _have(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def chromecast_available() -> bool:
    return _have("pychromecast")


def airplay_available() -> bool:
    return _have("pyatv")


# ---------------------------------------------------------------- Chromecast
def discover_chromecasts(timeout: float = 4.0):
    """返回 (设备列表, 错误提示)。每项 {id,name,host,port,protocol}。"""
    if not chromecast_available():
        return [], "推送库未安装"
    import pychromecast

    casts, browser = pychromecast.discover_chromecasts(timeout=timeout)
    try:
        out = []
        for c in casts:
            out.append({
                "id": str(c.device.host),
                "name": c.device.friendly_name or c.device.host,
                "host": c.device.host,
                "port": c.device.port,
                "protocol": "chromecast",
            })
        return out, ""
    finally:
        browser.stop_discovery()


def push_chromecast(dev_id: str, url: str, title: str, mime: str) -> dict:
    """把媒体 URL 推送到指定 Chromecast。"""
    if not chromecast_available():
        return {"ok": False, "error": "推送库未安装"}
    import pychromecast

    casts, browser = pychromecast.discover_chromecasts(timeout=4.0)
    try:
        target = next((c for c in casts if str(c.device.host) == dev_id), None)
        if target is None:
            return {"ok": False, "error": "设备不在线，请重新搜索"}
        target.wait()
        target.media_controller.play_media(
            url, mime or "video/mp4", title=title
        )
        return {"ok": True}
    except Exception as exc:  # 配对/网络/编解码问题统一兜底
        return {"ok": False, "error": str(exc)[:200]}
    finally:
        browser.stop_discovery()


# ------------------------------------------------------------------ AirPlay
def discover_airplay(timeout: float = 4.0):
    """返回 (设备列表, 错误提示)。每项 {id,name,host,protocol}。"""
    if not airplay_available():
        return [], "推送库未安装"
    import pyatv

    loop = asyncio.new_event_loop()
    try:
        devs = loop.run_until_complete(pyatv.scan(loop, timeout=timeout))
        out = []
        for d in devs:
            out.append({
                "id": str(d.address),
                "name": d.name or d.address,
                "host": d.address,
                "protocol": "airplay",
                "services": [str(s.protocol) for s in d.services],
            })
        return out, ""
    except Exception as exc:
        return [], str(exc)[:200]
    finally:
        loop.close()


def push_airplay(dev_id: str, url: str, title: str, mime: str) -> dict:
    """把媒体 URL 推送到指定 AirPlay / Apple TV。未配对设备会在连接阶段失败。"""
    if not airplay_available():
        return {"ok": False, "error": "推送库未安装"}
    import pyatv

    loop = asyncio.new_event_loop()

    async def _push():
        devs = await pyatv.scan(loop, timeout=4.0)
        target = next((d for d in devs if str(d.address) == dev_id), None)
        if target is None:
            return {"ok": False, "error": "设备不在线，请重新搜索"}
        atv = await pyatv.connect(target, loop)
        atv.stream.play_url(url, title=title, mime=mime)
        return {"ok": True}

    try:
        return loop.run_until_complete(_push())
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:200]}
    finally:
        loop.close()
