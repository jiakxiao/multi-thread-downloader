"""插件（内置可更新组件）月度自动更新框架。

覆盖两类组件：
- `pip`：通过 PyPI JSON 比对版本，升级走当前解释器 `pip install --upgrade`。
- `portable`：从 GitHub 最新 release 取便携资产（如 scrcpy win64 zip），下载解压替换。

约束：
- 只用标准库（urllib / zipfile / subprocess），不引入新第三方后端依赖。
- 不动下载引擎 `mtdl.py`；本模块只负责自身插件的检查、下载与升级。
- 打包版（PyInstaller frozen）pip 包无法原地升级，状态会标注「打包版需重建」。
"""

from __future__ import annotations

import importlib.metadata as _md
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

CHECK_INTERVAL_DAYS = 30
UA = {"User-Agent": "mtdl-updater/1.0", "Accept": "application/vnd.github+json"}

# 首批纳入自动更新的组件；传递依赖不单独升级，避免破坏兼容。
# category: crawler=爬虫/解析线路，cast=投屏/推送线路。
PLUGINS: list[dict] = [
    {"id": "yt-dlp", "name": "yt-dlp", "kind": "pip", "category": "crawler", "pkg": "yt-dlp",
     "repo": "yt-dlp/yt-dlp", "desc": "视频/站点解析核心", "pros": "高星持续更新，解析规则跟进最快"},
    {"id": "gallery-dl", "name": "gallery-dl", "kind": "pip", "category": "crawler", "pkg": "gallery-dl",
     "repo": "mikf/gallery-dl", "desc": "图集/图片站抓取", "pros": "图库站点覆盖广"},
    {"id": "streamlink", "name": "streamlink", "kind": "pip", "category": "crawler", "pkg": "streamlink",
     "repo": "streamlink/streamlink", "desc": "直播/流媒体流提取", "pros": "直播源解析稳定"},
    {"id": "scrapling", "name": "Scrapling", "kind": "pip", "category": "crawler", "pkg": "scrapling",
     "repo": "D4Vinci/Scrapling", "desc": "反爬侦察 / 渲染抓取", "pros": "隐身浏览器，反检测"},
    {"id": "patchright", "name": "patchright", "kind": "pip", "category": "crawler", "pkg": "patchright",
     "repo": "Kaliiiiiiiiii-Vinyzu/patchright-python", "desc": "反检测浏览器驱动", "pros": "Playwright 反补丁分支"},
    {"id": "pychromecast", "name": "Chromecast 推送库", "kind": "pip", "category": "cast", "pkg": "pychromecast",
     "repo": "home-assistant-libs/pychromecast", "desc": "Google Cast 投屏", "pros": "原生 Cast 协议"},
    {"id": "pyatv", "name": "AirPlay 推送库", "kind": "pip", "category": "cast", "pkg": "pyatv",
     "repo": "postlund/pyatv", "desc": "Apple TV / AirPlay 投屏", "pros": "原生 AirPlay / RAOP"},
    {"id": "scrcpy", "name": "scrcpy", "kind": "portable", "category": "cast", "asset_prefix": "scrcpy-win64-",
     "repo": "Genymobile/scrcpy", "desc": "安卓屏显镜像到电脑", "pros": "轻量高画质低延迟，手机端免装应用"},
]

_state: dict = {
    "running": False,
    "phase": "idle",            # idle | checking | upgrading | done | failed
    "auto": False,               # True = 检查到新版本后自动安装；False = 仅检查并提示
    "last_check": 0,
    "log": [],
    "components": {},
    # GitHub 账号联动：token 仅存本地 web.json，不写日志、不下发完整值。
    # client_id / client_secret 为标准 OAuth App 预留，未配置时一键授权不可用。
    "github": {"token": "", "login": "", "name": "", "avatar_url": "",
               "client_id": "", "client_secret": ""},
}
_lock = threading.Lock()
_scheduler_started = False
_persist = lambda d: None  # 由 server 注入，持久化 last_check / auto


# ---------------------------------------------------------------- 工具
def _log(msg: str) -> None:
    line = {"at": time.strftime("%H:%M:%S"), "msg": msg}
    with _lock:
        _state["log"].append(line)
        if len(_state["log"]) > 200:
            _state["log"] = _state["log"][-200:]


def _github_token() -> str:
    return _state["github"].get("token", "")


def _request_headers(url: str) -> dict:
    headers = dict(UA)
    if "api.github.com" in url:
        tok = _github_token()
        if tok:
            headers["Authorization"] = "Bearer " + tok
    return headers


def _http_get(url: str, timeout: float = 15) -> bytes:
    req = urllib.request.Request(url, headers=_request_headers(url))
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _get_json(url: str) -> dict:
    return json.loads(_http_get(url).decode("utf-8", "replace"))


def _vt(v: str) -> list:
    v = (v or "").strip().lstrip("vV")
    out: list = []
    for x in re.split(r"[.\-+]", v):
        try:
            out.append((0, int(x)))
        except ValueError:
            out.append((1, x))
    return out


def _is_newer(latest: str, current: str) -> bool:
    if not latest or not current or latest == "unknown" or current == "unknown":
        return latest != "unknown" and current == "unknown"
    try:
        return _vt(latest) > _vt(current)
    except Exception:
        return latest != current


# ---------------------------------------------------------------- 本地版本
def _pip_version(pkg: str) -> str:
    try:
        return _md.version(pkg)
    except Exception:
        return "unknown"


def _scrcpy_dir() -> Path | None:
    cands = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "scrcpy",
        Path(os.environ.get("ProgramFiles", "")) / "scrcpy",
    ]
    for c in cands:
        if (c / "scrcpy.exe").is_file():
            return c
    return None


def _portable_version(plugin: dict) -> str:
    if plugin["id"] != "scrcpy":
        return "unknown"
    d = _scrcpy_dir()
    if not d:
        return "unknown"
    try:
        p = subprocess.run([str(d / "scrcpy.exe"), "--version"], capture_output=True,
                           timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        head = (p.stdout or p.stderr).decode("utf-8", "replace").splitlines()
        if head:
            m = re.search(r"scrcpy\s+([0-9][\w.\-]*)", head[0])
            return m.group(1) if m else "unknown"
    except Exception:
        pass
    return "unknown"


def _local_version(plugin: dict) -> str:
    return _pip_version(plugin["pkg"]) if plugin["kind"] == "pip" else _portable_version(plugin)


# ---------------------------------------------------------------- 远端版本
def _pypi_latest(pkg: str) -> str:
    data = _get_json("https://pypi.org/pypi/%s/json" % pkg)
    return str(data.get("info", {}).get("version") or "unknown")


def _github_latest(plugin: dict) -> dict:
    """返回 {version, asset_url, asset_name}；找不到资产时 version 仍可取 tag。"""
    try:
        rel = _get_json("https://api.github.com/repos/%s/releases/latest" % plugin["repo"])
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            return {"version": "unknown", "asset_url": "", "asset_name": "",
                    "error": "GitHub 接口限流，稍后重试或在抽屉授权登录"}
        if exc.code == 401:
            return {"version": "unknown", "asset_url": "", "asset_name": "",
                    "error": "GitHub 令牌已失效，请重新授权登录"}
        raise
    tag = str(rel.get("tag_name") or "unknown").lstrip("vV")
    prefix = plugin.get("asset_prefix", "")
    asset_url, asset_name = "", ""
    for a in rel.get("assets", []):
        name = a.get("name", "")
        if not prefix or name.startswith(prefix):
            asset_url = a.get("browser_download_url", "")
            asset_name = name
            break
    return {"version": tag, "asset_url": asset_url, "asset_name": asset_name}


def _remote(plugin: dict) -> dict:
    if plugin["kind"] == "pip":
        return {"version": _pypi_latest(plugin["pkg"]), "asset_url": "", "asset_name": ""}
    return _github_latest(plugin)


# ---------------------------------------------------------------- 升级动作
def _upgrade_pip(plugin: dict) -> tuple[bool, str]:
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade",
           "--disable-pip-version-check", plugin["pkg"]]
    p = subprocess.run(cmd, capture_output=True, timeout=300,
                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = (p.stdout or p.stderr).decode("utf-8", "replace")
    if p.returncode != 0:
        return False, out.strip().splitlines()[-1][:200] if out.strip() else "pip 升级失败"
    return True, "已升级到最新版"


def _upgrade_portable(plugin: dict, asset_url: str) -> tuple[bool, str]:
    if plugin["id"] != "scrcpy":
        return False, "该便携包暂不支持自动替换"
    if not asset_url:
        return False, "release 中未找到匹配的 Windows 资产"
    target = _scrcpy_dir()
    if not target:
        target = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "scrcpy"
    backup = target.with_name(target.name + "-bak")
    if target.is_dir():
        if backup.is_dir():
            shutil.rmtree(backup)
        shutil.move(str(target), str(backup))
    try:
        with tempfile.TemporaryDirectory() as td:
            zip_path = Path(td) / "pkg.zip"
            zip_path.write_bytes(_http_get(asset_url, timeout=120))
            with zipfile.ZipFile(zip_path) as zf:
                zf.extractall(td)
            inner = next((p for p in Path(td).iterdir() if p.is_dir()), None)
            src = inner if inner else Path(td)
            shutil.copytree(str(src), str(target))
        if backup.is_dir():
            shutil.rmtree(backup)
        return True, "已替换为最新便携版"
    except Exception as exc:
        if backup.is_dir() and target.is_dir():
            shutil.rmtree(target)
            shutil.move(str(backup), str(target))
        return False, "替换失败已回滚：%s" % str(exc)[:200]


# ---------------------------------------------------------------- 主流程
def _component_view(plugin: dict, current: str, remote: dict) -> dict:
    latest = remote.get("version", "unknown")
    newer = _is_newer(latest, current)
    state = "up-to-date"
    if latest == "unknown" or current == "unknown":
        state = "unknown"
    elif newer:
        state = "update-available"
    return {
        "id": plugin["id"], "name": plugin["name"], "kind": plugin["kind"],
        "category": plugin.get("category", "crawler"),
        "desc": plugin["desc"], "pros": plugin["pros"], "repo": plugin["repo"],
        "current": current, "latest": latest, "state": state,
        "message": remote.get("error", ""), "progress": 0,
    }


def _run_check() -> None:
    with _lock:
        _state["running"] = True
        _state["phase"] = "checking"
    _log("开始检查内置插件更新…")
    updated_any = False
    for plugin in PLUGINS:
        comp = _state["components"].setdefault(plugin["id"], {"id": plugin["id"]})
        try:
            current = _local_version(plugin)
            remote = _remote(plugin)
            view = _component_view(plugin, current, remote)
            comp.update(view)
            if view["state"] == "update-available":
                _log("发现 %s 新版本：%s → %s" % (plugin["name"], current, remote["version"]))
                if _state["auto"]:
                    _upgrade_component(plugin, remote)
                    updated_any = True
            else:
                _log("%s 已是最新（%s）" % (plugin["name"], current))
        except Exception as exc:
            comp.update({"state": "unknown", "current": current,
                         "message": str(exc)[:200]})
            _log("%s 检查失败：%s" % (plugin["name"], exc))
    with _lock:
        _state["last_check"] = int(time.time())
        _state["phase"] = "done"
        _state["running"] = False
    _persist_all()
    _log("检查完成。" + ("已按自动开关安装更新。" if updated_any else "无待安装更新。"))


def _upgrade_component(plugin: dict, remote: dict | None = None) -> None:
    comp = _state["components"].get(plugin["id"], {})
    comp["state"] = "updating"
    comp["progress"] = 10
    _log("正在更新 %s …" % plugin["name"])
    try:
        if remote is None:
            remote = _remote(plugin)
        if plugin["kind"] == "pip":
            if getattr(sys, "frozen", False):
                comp["state"] = "failed"
                comp["message"] = "打包版无法原地升级，需重建 EXE"
                _log("%s 为打包版，pip 升级不生效" % plugin["name"])
                return
            ok, msg = _upgrade_pip(plugin)
        else:
            ok, msg = _upgrade_portable(plugin, remote.get("asset_url", ""))
        comp["progress"] = 100
        if ok:
            comp["state"] = "updated"
            comp["current"] = remote.get("version", comp.get("latest", "unknown"))
            comp["message"] = msg
            _log("%s %s" % (plugin["name"], msg))
        else:
            comp["state"] = "failed"
            comp["message"] = msg
            _log("%s 更新失败：%s" % (plugin["name"], msg))
    except Exception as exc:
        comp["state"] = "failed"
        comp["message"] = str(exc)[:200]
        _log("%s 更新异常：%s" % (plugin["name"], exc))


# ---------------------------------------------------------------- 对外接口
def load_persisted(data: dict) -> None:
    if isinstance(data, dict):
        _state["last_check"] = int(data.get("last_check", 0) or 0)
        _state["auto"] = bool(data.get("auto", False))
        g = _state["github"]
        g["token"] = str(data.get("github_token", "") or "")
        g["client_id"] = str(data.get("github_client_id", "") or "")
        g["client_secret"] = str(data.get("github_client_secret", "") or "")


def _persist_all() -> None:
    g = _state["github"]
    _persist({"last_check": _state["last_check"], "auto": _state["auto"],
              "github_token": g["token"], "github_client_id": g["client_id"],
              "github_client_secret": g["client_secret"]})


def set_persist(cb) -> None:
    global _persist
    _persist = cb


# ---------------------------------------------------------------- GitHub 账号联动
def _fetch_github_user(token: str) -> dict:
    req = urllib.request.Request(
        "https://api.github.com/user",
        headers={"User-Agent": UA["User-Agent"], "Accept": UA["Accept"],
                 "Authorization": "Bearer " + token},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def github_status() -> dict:
    g = _state["github"]
    tok = g.get("token", "")
    masked = ("%s…%s" % (tok[:4], tok[-4:])) if len(tok) > 8 else ("••••" if tok else "")
    return {
        "authed": bool(tok), "login": g.get("login", ""), "name": g.get("name", ""),
        "avatar_url": g.get("avatar_url", ""), "masked": masked,
        "oauth_configured": bool(g.get("client_id", "")),
    }


def set_github_token(token: str) -> dict:
    token = (token or "").strip()
    if not token:
        return {"ok": False, "error": "令牌为空"}
    try:
        data = _fetch_github_user(token)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return {"ok": False, "error": "令牌无效或无权限（HTTP %d）" % exc.code}
        return {"ok": False, "error": "校验失败（HTTP %d）" % exc.code}
    except Exception as exc:
        return {"ok": False, "error": "校验失败：%s" % str(exc)[:120]}
    with _lock:
        g = _state["github"]
        g["token"] = token
        g["login"] = str(data.get("login") or "")
        g["name"] = str(data.get("name") or "")
        g["avatar_url"] = str(data.get("avatar_url") or "")
    _persist_all()
    _log("GitHub 已授权：%s" % g["login"])
    return {"ok": True, "github": github_status()}


def clear_github_token() -> dict:
    with _lock:
        g = _state["github"]
        g["token"] = ""; g["login"] = ""; g["name"] = ""; g["avatar_url"] = ""
    _persist_all()
    _log("GitHub 已退出登录")
    return {"ok": True, "github": github_status()}


def set_oauth_app(client_id: str, client_secret: str) -> None:
    with _lock:
        g = _state["github"]
        g["client_id"] = (client_id or "").strip()
        g["client_secret"] = (client_secret or "").strip()
    _persist_all()


def oauth_start_url(redirect_uri: str) -> tuple[str | None, str | None]:
    g = _state["github"]
    if not g.get("client_id"):
        return None, "未配置 OAuth App 的 client_id，一键授权不可用（可改用令牌粘贴）"
    qs = urllib.parse.urlencode({
        "client_id": g["client_id"], "redirect_uri": redirect_uri,
        "scope": "public_repo", "allow_signup": "true",
    })
    return "https://github.com/login/oauth/authorize?" + qs, None


def exchange_oauth_code(code: str, redirect_uri: str) -> dict:
    """标准 OAuth 回调：用 code 换 access_token。需已配置 OAuth App 凭证。"""
    g = _state["github"]
    if not g.get("client_id") or not g.get("client_secret"):
        return {"ok": False, "error": "未配置 OAuth App 凭证（client_id/secret），无法换取令牌"}
    if not code:
        return {"ok": False, "error": "缺少回调 code"}
    body = urllib.parse.urlencode({
        "client_id": g["client_id"], "client_secret": g["client_secret"],
        "code": code, "redirect_uri": redirect_uri,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://github.com/login/oauth/access_token", data=body,
        headers={"User-Agent": UA["User-Agent"], "Accept": "application/json",
                 "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:
        return {"ok": False, "error": "换取令牌失败：%s" % str(exc)[:120]}
    token = str(data.get("access_token") or "")
    if not token:
        return {"ok": False, "error": "GitHub 未返回访问令牌：%s" % str(data.get("error", "未知"))[:120]}
    return set_github_token(token)


def status() -> dict:
    with _lock:
        next_check = 0
        if _state["last_check"]:
            next_check = _state["last_check"] + CHECK_INTERVAL_DAYS * 86400
        comps = list(_state["components"].values())
        # 未检查过的组件先给出本地版本占位
        known = {c.get("id") for c in comps if c.get("id")}
        for p in PLUGINS:
            if p["id"] not in known:
                comps.append({
                    "id": p["id"], "name": p["name"], "kind": p["kind"],
                    "category": p.get("category", "crawler"),
                    "desc": p["desc"], "pros": p["pros"], "repo": p["repo"],
                    "current": _local_version(p), "latest": "unknown",
                    "state": "unknown", "message": "尚未检查", "progress": 0,
                })
        return {
            "running": _state["running"], "phase": _state["phase"],
            "auto": _state["auto"], "last_check": _state["last_check"],
            "next_check": next_check, "frozen": bool(getattr(sys, "frozen", False)),
            "log": list(_state["log"]), "components": comps,
            "github": github_status(),
        }


def check_now() -> None:
    with _lock:
        if _state["running"]:
            return
    threading.Thread(target=_run_check, daemon=True).start()


def upgrade(plugin_id: str) -> dict:
    plugin = next((p for p in PLUGINS if p["id"] == plugin_id), None)
    if not plugin:
        return {"ok": False, "error": "未知插件：%s" % plugin_id}
    comp = _state["components"].setdefault(plugin_id, {"id": plugin_id})
    if comp.get("state") == "updating":
        return {"ok": False, "error": "正在更新中"}
    threading.Thread(target=_upgrade_component, args=(plugin, None), daemon=True).start()
    return {"ok": True, "message": "已开始更新 %s" % plugin["name"]}


def set_auto(on: bool) -> None:
    with _lock:
        _state["auto"] = bool(on)
    _persist_all()
    _log("自动安装更新已%s" % ("开启" if on else "关闭"))


def start_scheduler() -> None:
    """后台守护线程：距上次检查满 30 天自动检查一次。"""
    global _scheduler_started
    if _scheduler_started:
        return
    _scheduler_started = True

    def _loop() -> None:
        while True:
            time.sleep(3600)
            with _lock:
                due = (not _state["running"]) and (
                    not _state["last_check"] or
                    time.time() - _state["last_check"] >= CHECK_INTERVAL_DAYS * 86400)
            if due:
                try:
                    _run_check()
                except Exception as exc:
                    _log("定时检查异常：%s" % exc)

    threading.Thread(target=_loop, daemon=True).start()
