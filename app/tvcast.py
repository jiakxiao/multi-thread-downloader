#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DLNA / UPnP 投屏（SSDP 发现 + AVTransport 控制）。

只依赖 Python 标准库：
  1. 用 SSDP M-SEARCH 在局域网里找 MediaRenderer / AVTransport 设备；
  2. 读取设备描述 XML（LOCATION），解析 AVTransport / RenderingControl 的 controlURL；
  3. 通过 SOAP 调用 SetAVTransportURI / Play / Pause / Stop / GetTransportInfo 等动作；
  4. 所有 HTTP 请求用 http.client 直连电视 IP，不走系统代理（避免代理隧道把局域网流量带偏）。

命令行自测：
    python app/tvcast.py discover            # 列出局域网里能投屏的电视
"""
from __future__ import annotations

import hashlib
import html as _html
import http.client
import os
import re
import socket
import ssl
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

SSDP_ADDR = ("239.255.255.250", 1900)
MSEARCH_STS = (
    "urn:schemas-upnp-org:device:MediaRenderer:1",
    "urn:schemas-upnp-org:service:AVTransport:1",
    "ssdp:all",
)

# HTTP 流媒体常见 MIME（电视的 protocolInfo 用得上）
MIME_BY_EXT = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/mp4",
    ".ts": "video/mp2t",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".flv": "video/x-flv",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wma": "audio/x-ms-wma",
}

_UNIT_NOTE = "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000"


def mime_for(name: str) -> str:
    """按文件扩展名给电视一个合理的 MIME 类型。"""
    ext = os.path.splitext(name or "")[1].lower()
    return MIME_BY_EXT.get(ext, "video/mp4")


# ---------------------------------------------------------------- XML 小工具
def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _child_text(node, name: str) -> str:
    for c in list(node):
        if _localname(c.tag) == name:
            return (c.text or "").strip()
    return ""


def parse_description(xml_bytes: bytes, location: str) -> list[dict]:
    """解析设备描述 XML，返回所有带 AVTransport 服务的设备。

    每项：{id, name, model, manufacturer, room, location, udn,
           avType, avControl, rcType, rcControl}
    """
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        text = xml_bytes.decode("utf-8", "replace")
        text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1).lstrip("\ufeff \r\n\t")
        root = ET.fromstring(text)

    # URLBase 存在时作为相对 controlURL 的基准
    base = location
    url_base = _child_text(root, "URLBase")
    if url_base:
        base = urljoin(location, url_base)

    # 根设备 friendlyName，给没有名字的嵌入设备兜底
    root_device = None
    for el in root.iter():
        if _localname(el.tag) == "device":
            root_device = el
            break
    root_name = _child_text(root_device, "friendlyName") if root_device is not None else ""

    devices: list[dict] = []
    seen_control: set[str] = set()
    for dev in root.iter():
        if _localname(dev.tag) != "device":
            continue
        av_type = av_control = rc_type = rc_control = ""
        for sl in list(dev):
            if _localname(sl.tag) != "serviceList":
                continue
            for svc in list(sl):
                if _localname(svc.tag) != "service":
                    continue
                stype = _child_text(svc, "serviceType")
                ctl = _child_text(svc, "controlURL")
                if not stype or not ctl:
                    continue
                ctl_url = urljoin(base, ctl)
                if "AVTransport" in stype and not av_control:
                    av_type, av_control = stype, ctl_url
                elif "RenderingControl" in stype and not rc_control:
                    rc_type, rc_control = stype, ctl_url
        if not av_control or av_control in seen_control:
            continue
        seen_control.add(av_control)
        dtype = _child_text(dev, "deviceType")
        if "MediaRenderer" not in dtype and "AVTransport" not in dtype:
            # 根设备或其它设备自带了 AVTransport 也算（部分电视这样实现）
            pass
        name = _child_text(dev, "friendlyName") or root_name or _child_text(dev, "modelName") or "电视"
        udn = _child_text(dev, "UDN") or (_child_text(root_device, "UDN") if root_device is not None else "")
        ident = hashlib.sha1((udn or av_control or location).encode("utf-8", "replace")).hexdigest()[:12]
        devices.append({
            "id": ident,
            "name": name,
            "model": _child_text(dev, "modelName"),
            "manufacturer": _child_text(dev, "manufacturer"),
            "room": _child_text(dev, "roomName"),
            "location": location,
            "udn": udn,
            "avType": av_type,
            "avControl": av_control,
            "rcType": rc_type,
            "rcControl": rc_control,
        })
    return devices


# ---------------------------------------------------------------- HTTP（直连，不走代理）
def _http_request(url: str, method: str = "GET", body: bytes | None = None,
                  headers: dict | None = None, timeout: float = 3.0) -> tuple[int, bytes]:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("不支持的地址：%s" % url)
    if u.scheme == "https":
        ctx = ssl._create_unverified_context()
        conn = http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=timeout, context=ctx)
    else:
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    path = (u.path or "/") + (("?" + u.query) if u.query else "")
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read(1024 * 512)
        return resp.status, data
    finally:
        conn.close()


# ---------------------------------------------------------------- SSDP 发现
def _parse_msearch_response(text: str) -> dict:
    out = {"location": "", "usn": "", "st": "", "server": ""}
    for line in text.splitlines():
        key, sep, val = line.partition(":")
        if not sep:
            continue
        k = key.strip().lower()
        v = val.strip()
        if k == "location":
            out["location"] = v
        elif k == "usn":
            out["usn"] = v
        elif k == "st":
            out["st"] = v
        elif k == "server":
            out["server"] = v
    return out


def ssdp_search(timeout: float = 2.4, interfaces: list[str] | None = None) -> list[dict]:
    """发 M-SEARCH，返回去重后的响应（location/usn/st/server/addr）。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.settimeout(0.3)
    try:
        try:
            sock.bind(("", 0))
        except OSError:
            pass
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 4)
        except OSError:
            pass

        payloads = []
        for st in MSEARCH_STS:
            payloads.append((
                "M-SEARCH * HTTP/1.1\r\n"
                "HOST: 239.255.255.250:1900\r\n"
                'MAN: "ssdp:discover"\r\n'
                "MX: 2\r\n"
                "ST: %s\r\n"
                "USER-AGENT: Windows/10 UPnP/1.0 mtdl/2.4\r\n\r\n" % st
            ).encode("utf-8"))

        # 往每个局域网网卡都发一遍，避免多网卡（VPN/TUN）选错出口
        ifaces = [ip for ip in (interfaces or []) if ip]
        if not ifaces:
            ifaces = [None]
        for iface in ifaces:
            if iface:
                try:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(iface))
                except OSError:
                    pass
            for p in payloads:
                try:
                    sock.sendto(p, SSDP_ADDR)
                except OSError:
                    pass
            time.sleep(0.03)

        found: dict[str, dict] = {}
        deadline = time.time() + max(0.4, timeout)
        while time.time() < deadline:
            try:
                data, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            text = data.decode("utf-8", "replace")
            if not text.upper().startswith("HTTP/1.1 200"):
                continue
            info = _parse_msearch_response(text)
            loc = info["location"]
            if not loc:
                continue
            if loc not in found:
                info["addr"] = addr[0] if addr else ""
                found[loc] = info
        return list(found.values())
    finally:
        sock.close()


def _probe_location(location: str, timeout: float = 2.4) -> list[dict]:
    try:
        status, data = _http_request(location, timeout=timeout)
        if status != 200 or not data:
            return []
        return parse_description(data, location)
    except Exception:
        return []


def discover(timeout: float = 2.4, interfaces: list[str] | None = None) -> list[dict]:
    """发现局域网里支持 DLNA/UPnP 投屏的设备（带 AVTransport 服务）。"""
    responses = ssdp_search(timeout=timeout, interfaces=interfaces)
    locations = list(dict.fromkeys(r["location"] for r in responses))
    if not locations:
        return []
    devices: dict[str, dict] = {}
    # 描述文件并发拉取，避免一台电视超时拖慢整体
    with ThreadPoolExecutor(max_workers=min(8, len(locations))) as pool:
        for found in pool.map(_probe_location, locations):
            for d in found:
                devices.setdefault(d["id"], d)
    return list(devices.values())


# ---------------------------------------------------------------- SOAP 控制
_SOAP_ENV = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
    's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
    "<s:Body><u:%s xmlns:u=\"%s\">%s</u:%s></s:Body></s:Envelope>"
)


def _xml_escape(v) -> str:
    return _html.escape(str(v), quote=True)


def _soap_error(text: str) -> str:
    code = re.search(r"<errorCode>\s*(-?\d+)\s*</errorCode>", text)
    desc = re.search(r"<errorDescription>\s*(.*?)\s*</errorDescription>", text, re.S)
    if code:
        return "UPnP 错误 %s%s" % (code.group(1), ("：" + _html.unescape(desc.group(1))) if desc else "")
    return ""


def soap(dev: dict, action: str, args: dict | None = None,
         service: str = "AVTransport", timeout: float = 5.0) -> str:
    """调用电视上的一个 SOAP 动作，返回响应 XML 文本。"""
    stype = dev.get("avType") if service == "AVTransport" else dev.get("rcType")
    ctl = dev.get("avControl") if service == "AVTransport" else dev.get("rcControl")
    if not stype or not ctl:
        raise RuntimeError("这台电视没有提供 %s 服务" % service)
    body_args = "".join("<%s>%s</%s>" % (k, _xml_escape(v), k) for k, v in (args or {}).items())
    envelope = _SOAP_ENV % (action, stype, body_args, action)
    headers = {
        "Content-Type": 'text/xml; charset="utf-8"',
        "SOAPACTION": '"%s#%s"' % (stype, action),
        "Connection": "close",
    }
    status, data = _http_request(ctl, "POST", envelope.encode("utf-8"), headers, timeout=timeout)
    text = data.decode("utf-8", "replace")
    if status >= 400:
        raise RuntimeError(_soap_error(text) or ("电视返回 HTTP %d" % status))
    return text


def _tag_value(text: str, tag: str) -> str:
    m = re.search(r"<(?:[\w-]+:)?%s[^>]*>(.*?)</(?:[\w-]+:)?%s>" % (re.escape(tag), re.escape(tag)),
                  text, re.S | re.I)
    return _html.unescape(m.group(1).strip()) if m else ""


def transport_info(dev: dict) -> dict:
    """查询当前播放状态：PLAYING / PAUSED_PLAYBACK / STOPPED / TRANSITIONING 等。"""
    text = soap(dev, "GetTransportInfo", {"InstanceID": 0})
    state = _tag_value(text, "CurrentTransportState") or _tag_value(text, "TransportState")
    return {
        "state": state,
        "status": _tag_value(text, "CurrentTransportStatus") or _tag_value(text, "TransportStatus"),
        "stateText": state,
    }


def didl_metadata(url: str, title: str, mime: str, size: int | None = None) -> str:
    """构造 SetAVTransportURI 需要的 DIDL-Lite 元数据。"""
    klass = "object.item.audioItem.musicTrack" if (mime or "").startswith("audio/") else "object.item.videoItem"
    proto = "http-get:*:%s:%s" % (mime or "video/mp4", _UNIT_NOTE)
    size_attr = (' size="%d"' % int(size)) if size else ""
    item_id = hashlib.sha1(url.encode("utf-8", "replace")).hexdigest()[:16]
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
        '<item id="%s" parentID="0" restricted="1">'
        "<dc:title>%s</dc:title>"
        "<upnp:class>%s</upnp:class>"
        '<res%s protocolInfo="%s">%s</res>'
        "</item></DIDL-Lite>"
    ) % (item_id, _xml_escape(title or "video"), klass, size_attr, _xml_escape(proto), _xml_escape(url))


def cast(dev: dict, url: str, title: str = "", mime: str = "video/mp4",
         size: int | None = None) -> dict:
    """让电视播放 url（先 SetAVTransportURI，再 Play）。返回传输状态。"""
    meta = didl_metadata(url, title, mime, size)
    # 部分电视在正在播放别的媒体时会拒绝 SetAVTransportURI，先 Stop 一下（失败忽略）
    try:
        soap(dev, "Stop", {"InstanceID": 0}, timeout=3.0)
    except Exception:
        pass
    soap(dev, "SetAVTransportURI", {
        "InstanceID": 0,
        "CurrentURI": url,
        "CurrentURIMetaData": meta,
    })
    time.sleep(0.15)
    soap(dev, "Play", {"InstanceID": 0, "Speed": 1})
    time.sleep(0.25)
    try:
        return transport_info(dev)
    except Exception:
        return {"state": ""}


# ---------------------------------------------------------------- CLI 自测
def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print("用法: python tvcast.py discover [timeout]")
        return 0
    if argv[0] != "discover":
        print("未知子命令：%s" % argv[0])
        return 2
    timeout = float(argv[1]) if len(argv) > 1 else 2.4
    t0 = time.time()
    devs = discover(timeout=timeout)
    print("发现 %d 台可投屏设备（%.1fs）" % (len(devs), time.time() - t0))
    for d in devs:
        print("  [%s] %s | %s %s | %s" % (d["id"], d["name"], d.get("manufacturer", ""),
                                          d.get("model", ""), d.get("avControl", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
