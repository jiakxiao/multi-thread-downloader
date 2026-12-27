#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mtdl_inspect —— 网页候选内容识别（视频 / 音乐 / 小说）

给一个网页 URL，识别出页面上「能下载的指定内容」，返回候选清单：
  - 视频：播放器里的流/直链、选集列表、影片卡片（可继续展开）
  - 音乐：播放器/audio 标签/脚本里的音频地址、歌曲条目
  - 小说：小说详情/目录页（交给 `mtdl book` 抓成 TXT）、书单里的书
广告、导航、推荐位、图片等噪声会被过滤掉。

命令行：
    python mtdl_inspect.py URL [--query 关键词] [--json]
"""
import argparse
import hashlib
import html as htmllib
import json
import os
import re
import sys
import urllib.parse
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mtdl  # noqa: E402


VIDEO_EXTS = {".m3u8", ".m3u", ".mpd", ".f4m", ".ism", ".mp4", ".webm", ".mkv", ".flv",
              ".mov", ".avi", ".ts", ".m4v", ".mpg", ".wmv"}
AUDIO_EXTS = {".mp3", ".m4a", ".flac", ".wav", ".ogg", ".opus", ".aac", ".wma", ".ape"}
STREAM_EXTS = {".m3u8", ".m3u", ".mpd", ".f4m", ".ism"}
DOC_EXTS = {".zip", ".rar", ".7z", ".pdf", ".epub", ".mobi", ".apk", ".exe", ".msi", ".iso"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".ico", ".tiff"}

_EPISODE_RE = re.compile(
    r"(第\s*[0-9零〇一二两三四五六七八九十百千万]+\s*[集话期]"
    r"|\bEP?\s*\d{1,4}\b|\bEpisode\s*\d{1,4}\b"
    r"|^\s*(?:正片|预告片?|预告|花絮|番外篇?|先导片|特别篇|PV\s*\d*|OVA\s*\d*|OAD\s*\d*|完整版|高清版)\s*$)",
    re.I)
_CHAPTER_RE = re.compile(
    r"(第\s*[0-9零〇一二两三四五六七八九十百千万]+\s*[章节回卷]"
    r"|^\s*(?:序章|楔子|尾声|后记|引子|感言|序)\s*)")
_UPDATE_HINT_RE = re.compile(r"(更新至|更新到|连载至|全\s*\d+\s*集|共\s*\d+\s*集|完结)", re.I)

_EPISODE_HREF_RE = re.compile(r"[?&](?:ep|episode|e|vid|play|index|p)=\d*", re.I)
_EPISODE_PATH_RE = re.compile(r"/(?:play|episode|ep|watch|player|bofang)/", re.I)
_EPISODE_CLS_RE = re.compile(r"play-list-link|episode-link|ep-link|module-play-list|play-episode", re.I)
_EPISODE_SEG_PATH_RE = re.compile(r"/p/\d+/1/\d+", re.I)
_DETAIL_PATH_RE = re.compile(
    r"/(?:film|movie|detail|drama|anime|tv|vod|voddetail|filmdetail|video-detail|vod-detail)/\d+", re.I)
_CARD_VIDEO_PATH_RE = re.compile(
    r"/(?:film|movie|video|vod|mv|show|detail|drama|anime|tv|play|voddetail|filmdetail|"
    r"video-detail|vod-detail|bofang)/\d+", re.I)
_CARD_AUDIO_PATH_RE = re.compile(
    r"/(?:music|song|audio|album|track|gequ|yinyue|ting|listen)/\d+", re.I)
_CARD_BOOK_PATH_RE = re.compile(r"/(?:book|novel|xiaoshuo|txt|xs|shu|yuedu|read)/\d+", re.I)

_NAV_TEXTS = {"首页", "上一页", "下一页", "上一章", "下一章", "上一集", "下一集", "目录", "章节目录",
              "返回目录", "返回书页", "回目录", "详情", "查看详情", "影片详情", "立即播放", "播放", "更多",
              "全部", "全选", "登录", "注册", "搜索", "刷新", "换一换", "展开", "收起", "返回列表",
              "返回首页", "返回顶部", "下载", "客户端"}

_NOISE_TOKEN_RE = re.compile(
    r"(?:^|[\s_-])(?:ad|ads|advert|advertising|sponsor|sponsored|promo|promotion|banner|"
    r"nav|navbar|menu|footer|header|topbar|sidebar|breadcrumb|crumb|pagination|pager|"
    r"share|social|comment|comments|related|recommend|recommendation|hot|rank|ranking|"
    r"tool|tools|toolbar|tip|tips|notice|guess|popup|cookie|login|register|"
    r"site-ad|ad-slot|adsense|guanggao|footer-links)(?:$|[\s_-])", re.I)
_CATALOG_TOKEN_RE = re.compile(
    r"(?:^|[\s_-])(?:chapter|chapters|chapterlist|chapter-list|mulu|catalog|list|lists|listmain|"
    r"episode|episodes|episodelist|episode-list|playlist|play-list|line-list|lines|"
    r"film-list|filmlist|vod-list|vodlist|video-list|videolist|movie-list|movielist|"
    r"grid|cards|book-list|booklist|novel-list|novellist|archive|collection)(?:$|[\s_-])", re.I)

_SCRIPT_MEDIA_RE = re.compile(
    r"""['"`]([^'"`\s<>\\]{1,600}?\.(?:m3u8|m3u|mpd|mp4|webm|mkv|flv|mov|ts|m4a|mp3|flac|wav|ogg|opus|aac)(?:\?[^'"`\s<>\\]{0,300})?)['"`]""",
    re.I)
_APLAYER_BLOCK_RE = re.compile(r"audio\s*:\s*\[(.*?)\]", re.S)


def _abs_url(base, u):
    u = htmllib.unescape((u or "").strip())
    if not u or u.lower().startswith(("javascript:", "#", "data:", "blob:", "mailto:", "tel:")):
        return ""
    try:
        return urllib.parse.urljoin(base, u)
    except Exception:
        return ""


def _ext_of(url):
    try:
        return os.path.splitext(urllib.parse.urlparse(url).path.lower())[1]
    except Exception:
        return ""


def _hash_id(*parts):
    return hashlib.sha1("|".join(parts).encode("utf-8", "ignore")).hexdigest()[:12]


def _is_ad_url(url):
    part = urllib.parse.urlparse(url)
    path = part.path.lower()
    if re.search(r"(?:^|/)(?:site-ad|site-ad-code|ads?|advert|sponsor|promo)(?:/|[-_.])", path):
        return True
    host = (part.hostname or "").lower()
    labels = host.split(".")
    return any(lbl in ("ad", "ads", "advert", "adverts", "advertising",
                       "sponsor", "sponsored", "promo", "promotion") for lbl in labels)


class _PageParser(HTMLParser):
    """一次性把链接、媒体标签、脚本、标题、meta 收集出来，并标注噪声/目录上下文。"""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
            "param", "source", "track", "wbr"}
    RAW = {"style", "noscript", "textarea", "template"}

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base = base_url
        self.stack = []
        self.links = []
        self.media = []
        self.scripts = []
        self.meta = {}
        self.h1s = []
        self.titles = []
        self._link = None
        self._script = None
        self._h1 = None
        self._title = None
        self._raw = []

    def _ctx(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        cls = (a.get("class", "") + " " + a.get("id", "")).lower()
        parent = self.stack[-1] if self.stack else {"noise": False, "catalog": False}
        pad = " " + cls + " "
        # 注意：<aside class="player-side"> / <header class="..."> 常包着正片与选集（不是广告），
        # 只按 nav/footer 标签 + class/id 词判定噪声，避免把整块内容误当广告。
        noise = (parent["noise"] or tag in ("nav", "footer")
                 or bool(_NOISE_TOKEN_RE.search(pad)))
        catalog = (not noise) and (parent["catalog"] or bool(_CATALOG_TOKEN_RE.search(pad)))
        return {"tag": tag, "attrs": a, "cls": cls, "noise": noise, "catalog": catalog}

    def _add_media(self, tag, src, poster, ctx):
        if ctx["noise"]:
            return
        url = _abs_url(self.base, src)
        if not url:
            return
        ext = _ext_of(url)
        if ext in IMAGE_EXTS:
            return
        kind = "audio" if (tag == "audio" or ext in AUDIO_EXTS) else "video"
        self.media.append({"tag": tag, "url": url, "ext": ext, "kind": kind,
                           "poster": _abs_url(self.base, poster) if poster else ""})

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script":
            self._flush_link()
            self._script = {"type": (a.get("type") or "").lower(), "src": a.get("src") or "", "text": []}
            return
        if tag in self.RAW:
            self._raw.append(tag)
            return
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            content = (a.get("content") or "").strip()
            if key in ("og:title", "og:description", "description", "og:video", "og:video:url",
                       "og:audio", "og:audio:url", "twitter:title") and content:
                self.meta.setdefault(key, content)
            return
        if tag == "a":
            self._flush_link()
            ctx = self._ctx("a", attrs)
            href = a.get("href") or a.get("data-href") or a.get("data-url") or ""
            self._link = {"href": _abs_url(self.base, href), "title": (a.get("title") or "").strip(),
                          "epname": (a.get("data-om-name") or a.get("data-name") or a.get("data-title") or "").strip(),
                          "text": [], "alts": [], "noise": ctx["noise"], "catalog": ctx["catalog"],
                          "cls": ctx["cls"], "rel": (a.get("rel") or "").lower()}
            return
        if tag == "img":
            if self._link is not None:
                alt = (a.get("alt") or "").strip()
                if alt:
                    self._link["alts"].append(alt)
            return
        ctx = self._ctx(tag, attrs)
        if tag in ("video", "audio"):
            src = a.get("src") or a.get("data-src") or a.get("data-url") or a.get("data-video")
            if src:
                self._add_media(tag, src, a.get("poster") or "", ctx)
        elif tag == "source":
            parent_tag = ""
            for n in reversed(self.stack):
                if n["tag"] in ("video", "audio"):
                    parent_tag = n["tag"]
                    break
            src = a.get("src") or a.get("data-src")
            if parent_tag and src:
                self._add_media(parent_tag, src, "", ctx)
        if tag == "h1":
            self._h1 = {"text": []}
        if tag == "title":
            self._title = {"text": []}
        if tag not in self.VOID:
            self.stack.append(ctx)

    def handle_startendtag(self, tag, attrs):
        t = tag.lower()
        self.handle_starttag(t, attrs)
        if t not in self.VOID and t not in ("a", "script") and t not in self.RAW:
            self.handle_endtag(t)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "script":
            self._flush_script()
            return
        if self._raw:
            if tag == self._raw[-1]:
                self._raw.pop()
            return
        if tag == "a":
            self._flush_link()
            return
        if tag == "h1" and self._h1 is not None:
            text = re.sub(r"\s+", " ", "".join(self._h1["text"])).strip()
            if text:
                self.h1s.append(text)
            self._h1 = None
        elif tag == "title" and self._title is not None:
            text = re.sub(r"\s+", " ", "".join(self._title["text"])).strip()
            if text:
                self.titles.append(text)
            self._title = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self._script is not None:
            self._script["text"].append(data)
            return
        if self._raw:
            return
        if self._link is not None:
            self._link["text"].append(data)
            return
        if self._h1 is not None:
            self._h1["text"].append(data)
        if self._title is not None:
            self._title["text"].append(data)

    def _flush_link(self):
        cur, self._link = self._link, None
        if not cur:
            return
        text = re.sub(r"\s+", " ", "".join(cur["text"])).strip()
        if not text:
            text = cur["title"] or " ".join(cur["alts"]).strip()
        cur["text"] = text or cur["title"]
        if cur["href"]:
            self.links.append(cur)

    def _flush_script(self):
        cur, self._script = self._script, None
        if not cur:
            return
        cur["text"] = "".join(cur["text"])
        if cur["text"].strip():
            self.scripts.append(cur)

    def finish(self):
        self._flush_link()
        self._flush_script()


def _scan_jsonld(scripts, base_url):
    videos, audios, books = [], [], []

    def walk(o):
        if isinstance(o, list):
            for x in o:
                walk(x)
            return
        if not isinstance(o, dict):
            return
        t = o.get("@type") or ""
        t = " ".join(t) if isinstance(t, list) else str(t)
        name = o.get("name") or o.get("headline") or ""
        cu = o.get("contentUrl") or o.get("embedUrl") or ""
        u = o.get("url") or ""
        if isinstance(cu, dict):
            cu = cu.get("url") or ""
        if isinstance(u, dict):
            u = u.get("url") or ""
        if "VideoObject" in t or "Clip" in t or "TVEpisode" in t:
            if cu and _ext_of(cu) in (VIDEO_EXTS | STREAM_EXTS):
                videos.append({"url": _abs_url(base_url, cu), "title": str(name), "ext": _ext_of(cu)})
            elif u:
                videos.append({"url": _abs_url(base_url, u), "title": str(name), "ext": "",
                               "container": True})
        elif "AudioObject" in t:
            uu = cu or u
            if uu:
                audios.append({"url": _abs_url(base_url, uu), "title": str(name), "ext": _ext_of(uu)})
        elif "Book" in t or "Chapter" in t or "Novel" in t:
            if u:
                books.append({"url": _abs_url(base_url, u), "title": str(name)})
        for k in ("@graph", "itemListElement", "mainEntity", "hasPart"):
            if k in o:
                walk(o[k])

    for s in scripts:
        if s.get("type") != "application/ld+json":
            continue
        raw = (s.get("text") or "").strip()
        if not raw:
            continue
        try:
            walk(json.loads(raw))
        except Exception:
            continue
    return videos, audios, books


def _scan_scripts(scripts, base_url):
    """从内联脚本里找媒体地址和 APlayer 风格的 {name, artist, url} 条目。"""
    videos, audios, books = _scan_jsonld(scripts, base_url)
    seen = {x["url"] for x in videos + audios}

    for s in scripts:
        if s.get("type") == "application/ld+json":
            continue
        text = s.get("text") or ""
        for m in _APLAYER_BLOCK_RE.finditer(text):
            for om in re.finditer(r"\{([^{}]*)\}", m.group(1)):
                obj = om.group(1)
                um = re.search(r"""(?:url|src|audio)\s*:\s*['"]([^'"]+)['"]""", obj)
                if not um:
                    continue
                u = _abs_url(base_url, um.group(1).replace("\\/", "/"))
                if not u or u in seen:
                    continue
                ext = _ext_of(u)
                nm = re.search(r"""(?:name|title)\s*:\s*['"]([^'"]*)['"]""", obj)
                ar = re.search(r"""artist\s*:\s*['"]([^'"]*)['"]""", obj)
                title = (nm.group(1) if nm else "") + (" - " + ar.group(1) if ar and ar.group(1) else "")
                seen.add(u)
                item = {"url": u, "title": title.strip(), "ext": ext}
                (audios if ext in AUDIO_EXTS else videos).append(item)
        for m in _SCRIPT_MEDIA_RE.finditer(text):
            raw = m.group(1).replace("\\/", "/")
            u = _abs_url(base_url, raw)
            if not u or u in seen:
                continue
            ext = _ext_of(u)
            seen.add(u)
            item = {"url": u, "title": "", "ext": ext}
            (audios if ext in AUDIO_EXTS else videos).append(item)
    return videos, audios, books


def _ep_number(text):
    m = re.search(r"第\s*([0-9零〇一二两三四五六七八九十百千万]+)\s*[集话期]", text or "")
    if m:
        return mtdl.cn_to_int(m.group(1))
    m = re.search(r"(?:EP?|Episode)\s*(\d{1,4})", text or "", re.I)
    if m:
        return int(m.group(1))
    return None


def _short_title(t):
    t = (t or "").strip()
    if not t:
        return ""
    for sep in (" - ", "_", " | ", "|", "–", "—"):
        if sep in t:
            head = t.split(sep)[0].strip()
            if head:
                return head[:80]
    return t[:80]


def _mk(kind, title, url, page_url, **kw):
    c = {
        "id": _hash_id(kind, url, title or ""),
        "kind": kind,
        "title": (title or "").strip()[:160],
        "url": url,
        "pageUrl": page_url,
        "note": kw.pop("note", "") or "",
        "group": kw.pop("group", "") or "",
        "container": bool(kw.pop("container", False)),
        "isDirect": bool(kw.pop("isDirect", False)),
        "ext": kw.pop("ext", "") or "",
        "referer": kw.pop("referer", "") or "",
        "ep": kw.pop("ep", None),
    }
    c.update(kw)
    return c


def extract_candidates(url, html, base_url=None):
    final_url = base_url or url
    p = _PageParser(final_url)
    try:
        p.feed(html or "")
        p.close()
    except Exception:
        pass
    p.finish()

    page_title = p.h1s[0] if p.h1s else (
        p.meta.get("og:title") or p.meta.get("twitter:title") or (p.titles[0] if p.titles else ""))
    page_title = re.sub(r"\s+", " ", page_title).strip()
    short_title = _short_title(page_title) or "未命名"

    # ---- 直接媒体：标签 -> 脚本 -> og:video/audio
    direct_videos, direct_audios = [], []

    def add_direct(bucket, u, title="", ext=""):
        if not u or not u.lower().startswith(("http://", "https://")):
            return
        for x in bucket:
            if x["url"] == u:
                # 同一个地址可能先被标签发现（无标题），后被脚本/锚点发现（带标题），补上标题。
                if not x.get("title") and (title or "").strip():
                    x["title"] = title.strip()
                return
        ext = ext or _ext_of(u)
        if not ext or ext not in (VIDEO_EXTS | AUDIO_EXTS | STREAM_EXTS):
            return
        bucket.append({"url": u, "title": (title or "").strip(), "ext": ext})

    for m in p.media:
        add_direct(direct_audios if m["kind"] == "audio" else direct_videos, m["url"], ext=m["ext"])
    for key, bucket in (("og:video", direct_videos), ("og:video:url", direct_videos),
                        ("og:audio", direct_audios), ("og:audio:url", direct_audios)):
        if key in p.meta:
            add_direct(bucket, _abs_url(final_url, p.meta[key]))

    s_videos, s_audios, s_books = _scan_scripts(p.scripts, final_url)
    for v in s_videos:
        if v.get("container"):
            continue
        add_direct(direct_videos, v["url"], title=v.get("title") or "", ext=v.get("ext") or "")
    for a in s_audios:
        add_direct(direct_audios, a["url"], title=a.get("title") or "", ext=a.get("ext") or "")

    # ---- 链接
    anchors = []
    for a in p.links:
        if a["noise"] or not a["href"]:
            continue
        if "sponsored" in (a.get("rel") or ""):
            continue
        if _is_ad_url(a["href"]):
            continue
        anchors.append(a)
        ext = _ext_of(a["href"])
        if ext in AUDIO_EXTS:
            add_direct(direct_audios, a["href"], title=a["text"] or a["title"])
        elif ext in (VIDEO_EXTS | STREAM_EXTS):
            add_direct(direct_videos, a["href"], title=a["text"] or a["title"])

    has_direct_video = bool(direct_videos)

    # 同一 href 常被拆成「封面图 + 角标(更新至第N集) + 标题」几条锚点：
    # 汇总每个 href 最像片名/书名的标题（title 属性 > 正常文本 > 图片 alt 清洗）。
    def _clean_card_title(t):
        t = re.sub(r"\s+", " ", t or "").strip()
        t = re.sub(r"(?<!\d)(?:19|20)\d{2}(?!\d)", " ", t)
        t = re.sub(r"(?:动漫|电影|电视剧|剧集|综艺|纪录片|海报|全集|高清|TC|HD|BD)", " ", t)
        t = re.sub(r"(?:更新至|更新到|连载至|全)\s*\d+\s*[集话章]?", " ", t)
        return re.sub(r"\s+", " ", t).strip()

    best_title = {}
    for a in anchors:
        href = a["href"]
        text = (a["text"] or "").strip()
        cand, rank = "", 0
        if a.get("title"):
            cand, rank = a["title"], 3
        elif text and not _UPDATE_HINT_RE.search(text) and not _EPISODE_RE.search(text) \
                and not _CHAPTER_RE.search(text) and len(text) <= 90:
            cand, rank = text, 2
        elif a.get("alts"):
            cand, rank = _clean_card_title(a["alts"][0]), 1
        cand = re.sub(r"\s+", " ", cand).strip()
        if not cand or len(cand) > 90:
            continue
        if href not in best_title or rank > best_title[href][1]:
            best_title[href] = (cand, rank)
    title_by_href = {k: v[0] for k, v in best_title.items()}

    # ---- 选集
    episodes, seen_ep = [], set()
    for a in anchors:
        href = a["href"]
        # 集名优先取属性（title 常带片名、data-om-name 是纯集名），可见文本常只是集号数字 span。
        ep_label = (a["title"] or a.get("epname") or a["text"] or "").strip()
        if not ep_label or len(ep_label) > 60 or ep_label in _NAV_TEXTS:
            continue
        if not _EPISODE_RE.search(ep_label):
            continue
        ep_href = bool(_EPISODE_HREF_RE.search(href))
        path = urllib.parse.urlparse(href).path
        if _UPDATE_HINT_RE.search(ep_label) and not ep_href:
            continue
        if _DETAIL_PATH_RE.search(href) and not ep_href:
            continue
        ep_signal = (has_direct_video or ep_href or _EPISODE_PATH_RE.search(path)
                     or _EPISODE_CLS_RE.search(a.get("cls", "")) or _EPISODE_SEG_PATH_RE.search(path))
        if not ep_signal:
            continue
        if href in seen_ep:
            continue
        seen_ep.add(href)
        episodes.append(_mk("video", ep_label, href, final_url, note="选集 · %s" % short_title,
                            group=short_title, ep=_ep_number(ep_label), single=True))
        if len(episodes) >= 400:
            break

    # ---- 小说
    chapter_links, seen_ch = [], set()
    for a in anchors:
        text = (a["text"] or a["title"] or "").strip()
        href = a["href"]
        if not text or len(text) > 100 or text in _NAV_TEXTS:
            continue
        if _EPISODE_RE.search(text):
            continue
        if not _CHAPTER_RE.search(text):
            continue
        if href in seen_ch:
            continue
        seen_ch.add(href)
        chapter_links.append((href, text))

    reader_hint = False
    for a in p.links:
        if a["noise"]:
            continue
        t = (a["text"] or "").strip()
        if t in ("上一章", "下一章", "目录", "章节目录", "返回目录", "返回书页", "回目录"):
            reader_hint = True
            break

    book_single = None
    page_path = urllib.parse.urlparse(final_url).path
    if not episodes and not has_direct_video:
        note = ""
        if len(chapter_links) >= 2:
            note = "小说目录，共 %d 章，将合并抓取为 TXT" % len(chapter_links)
        elif reader_hint:
            note = "小说章节页，将自动找目录并抓取"
        elif _CARD_BOOK_PATH_RE.search(page_path):
            note = "小说详情/目录页，将抓取为 TXT"
        if note:
            book_single = _mk("book", short_title, final_url, final_url, note=note,
                              container=False, single=True)

    book_cards, seen_bc = [], set()
    if not book_single:
        for a in anchors:
            text = (a["text"] or a["title"] or "").strip()
            href = a["href"]
            text = title_by_href.get(href) or text
            if not text or len(text) < 1 or len(text) > 90 or text in _NAV_TEXTS:
                continue
            if _CHAPTER_RE.search(text) or _EPISODE_RE.search(text):
                continue
            if not _CARD_BOOK_PATH_RE.search(href):
                continue
            if href == final_url or href in seen_bc:
                continue
            seen_bc.add(href)
            book_cards.append(_mk("book", text, href, final_url, note="书籍条目，点击继续展开",
                                  container=True))
            if len(book_cards) >= 200:
                break
    for b in s_books:
        if b.get("url") and b["url"] != final_url and b["url"] not in seen_bc:
            seen_bc.add(b["url"])
            book_cards.append(_mk("book", b.get("title") or "书籍", b["url"], final_url,
                                  note="书籍条目（页面标注）", container=True))

    # ---- 歌曲条目（音乐列表页）
    audio_cards, seen_ac = [], set()
    if not episodes and not book_single:
        for a in anchors:
            text = (a["text"] or a["title"] or "").strip()
            href = a["href"]
            text = title_by_href.get(href) or text
            if not text or len(text) < 1 or len(text) > 80 or text in _NAV_TEXTS:
                continue
            if _EPISODE_RE.search(text):
                continue
            if not _CARD_AUDIO_PATH_RE.search(href):
                continue
            if href == final_url or href in seen_ac:
                continue
            seen_ac.add(href)
            audio_cards.append(_mk("audio", text, href, final_url, note="歌曲条目，点击继续展开",
                                   container=True))
            if len(audio_cards) >= 300:
                break

    # ---- 视频卡片（分类/列表页里的影片）
    cards, seen_cards = [], set()
    if not episodes and not book_single and not audio_cards:
        for a in anchors:
            text = (a["text"] or a["title"] or "").strip()
            href = a["href"]
            text = title_by_href.get(href) or text
            if not text or len(text) < 2 or len(text) > 90 or text in _NAV_TEXTS:
                continue
            if _EPISODE_HREF_RE.search(href):
                continue
            if not _CARD_VIDEO_PATH_RE.search(href):
                continue
            if not _CARD_VIDEO_PATH_RE.search(urllib.parse.urlparse(href).path):
                continue
            if href == final_url or href in seen_cards:
                continue
            seen_cards.add(href)
            cards.append(_mk("video", text, href, final_url, note="影片条目，点击继续展开",
                             container=True))
            if len(cards) >= 300:
                break

    # ---- 组装
    cands = []
    if episodes:
        cands.extend(episodes)
    if book_single:
        cands.insert(0, book_single)
    if not episodes:
        for i, v in enumerate(direct_videos):
            title = v.get("title") or (short_title if len(direct_videos) == 1
                                       else "%s (%d)" % (short_title, i + 1))
            cands.append(_mk("video", title, v["url"], final_url, ext=v.get("ext", ""),
                             isDirect=True, single=True, note="视频流/直链", referer=final_url))
        for i, a in enumerate(direct_audios):
            title = a.get("title") or (short_title if len(direct_audios) == 1
                                       else "%s (%d)" % (short_title, i + 1))
            cands.append(_mk("audio", title, a["url"], final_url, ext=a.get("ext", ""),
                             isDirect=True, single=True, note="音频直链", referer=final_url))
    if not episodes and not book_single:
        cands.extend(audio_cards)
        cands.extend(book_cards)
        cands.extend(cards)

    # 去重
    dedup, seen = [], set()
    for c in cands:
        key = (c["kind"], c["url"], c["title"])
        if key in seen:
            continue
        seen.add(key)
        dedup.append(c)
    cands = dedup[:500]

    # ---- 兜底：普通文件链接 -> 整页
    if not cands:
        file_cands, seen_f = [], set()
        for a in anchors:
            href = a["href"]
            ext = _ext_of(href)
            if ext in DOC_EXTS and href not in seen_f:
                seen_f.add(href)
                nm = a["text"] or a["title"] or os.path.basename(urllib.parse.urlparse(href).path)
                file_cands.append(_mk("file", nm[:80], href, final_url, ext=ext, isDirect=True,
                                      note="文件直链", referer=final_url))
                if len(file_cands) >= 50:
                    break
        cands.extend(file_cands)
    if not cands:
        cands.append(_mk("page", short_title, final_url, final_url,
                         note="未识别到明确的视频/音乐/小说，将把整页交给 yt-dlp 尝试解析",
                         single=False))

    counts = {}
    for c in cands:
        counts[c["kind"]] = counts.get(c["kind"], 0) + 1
    if episodes:
        page_kind = "video"
    elif book_single or book_cards:
        page_kind = "book"
    elif direct_audios or audio_cards:
        page_kind = "audio"
    elif direct_videos or cards:
        page_kind = "video"
    else:
        page_kind = cands[0]["kind"] if cands else "page"

    return {
        "url": final_url,
        "pageUrl": final_url,
        "pageTitle": page_title,
        "shortTitle": short_title,
        "pageKind": page_kind,
        "counts": counts,
        "total": len(cands),
        "candidates": cands,
    }


def filter_candidates(cands, query):
    q = (query or "").strip().lower()
    if not q:
        return list(cands)
    tokens = [t for t in re.split(r"\s+", q) if t]
    out = []
    for c in cands:
        hay = " ".join([c.get("title") or "", c.get("note") or "", c.get("group") or "",
                        c.get("kind") or "", str(c.get("ep") if c.get("ep") is not None else "")]).lower()
        if all(t in hay for t in tokens):
            out.append(c)
    if not out:
        out = [c for c in cands if q == str(c.get("ep"))]
    return out


def inspect_url(url, query="", timeout=20, retry=2, render=False):
    """抓取 URL 并返回候选内容字典：{url,pageTitle,pageKind,candidates,matched,...}。"""
    mtdl.sanitize_proxy_env()
    args = argparse.Namespace(referer=None, cookie=None, ua=None, header=[], insecure=False,
                              timeout=timeout, retry=retry, limit_rate=None)
    http = mtdl.HttpClient(args)
    html = None
    final_url = url
    if render:
        html = mtdl.render_page(url, mtdl.Log(quiet=True))
    if html is None:
        html, final_url = mtdl.fetch_page_text(http, url)
    data = extract_candidates(url, html, base_url=final_url)
    matched = filter_candidates(data["candidates"], query)
    data["matched"] = matched
    data["matchedCount"] = len(matched)
    return data


def _print_table(data):
    print("页面：%s" % (data.get("pageTitle") or data.get("url")))
    print("类型：%s  共 %d 个候选（匹配 %d）" % (data.get("pageKind"), data.get("total", 0),
                                          data.get("matchedCount", 0)))
    for i, c in enumerate(data.get("matched") or [], 1):
        tag = "目录" if c.get("container") else ("直链" if c.get("isDirect") else "")
        print("  %2d. [%s] %s  %s  %s" % (i, c["kind"], c["title"], c.get("note") or "", tag))
        print("      %s" % c["url"])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mtdl_inspect", description="识别网页上可下载的视频/音乐/小说候选")
    ap.add_argument("url")
    ap.add_argument("--query", "-q", default="", help="按标题关键词过滤（空格分隔多个词）")
    ap.add_argument("--render", action="store_true", help="用 Scrapling 渲染（可选）")
    ap.add_argument("--timeout", type=float, default=20)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        data = inspect_url(args.url, args.query, timeout=args.timeout, render=args.render)
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc), "candidates": []}, ensure_ascii=False))
        else:
            print("[错误] %s" % exc, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        _print_table(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
