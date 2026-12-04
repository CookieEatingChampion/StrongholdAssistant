# -*- coding: utf-8 -*-
"""视频阵容采集：公开来源 -> 字幕或关键帧 -> 结构和证据校验 -> 本地阵容库。

在 weishu/ 下运行：
    app/.venv/Scripts/python tools/video_research.py discover
    app/.venv/Scripts/python tools/video_research.py ingest URL
    app/.venv/Scripts/python tools/video_research.py list
    app/.venv/Scripts/python tools/video_research.py batch --limit 5
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import hashlib
import html
import http.cookiejar
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from urllib import error, request
from urllib.parse import urlencode
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
sys.path.insert(0, str(APP))
from weishu_app.infrastructure.game_catalog import Game  # noqa: E402
from weishu_app.application.lineup_roles import infer_lineup_roles  # noqa: E402
from weishu_app.infrastructure.lineup_store import READY_STATES, connect, tag_versions  # noqa: E402

DEFAULT_QUERIES = (
    "明日方舟 卫戍协议 规程 阵容 推荐 攻略 视频",
    "卫戍协议 规程 盟约 阵容 站位 攻略",
    "卫戍协议 规程 高难 阵容 B站",
)
BILI_QUERIES = (
    "卫戍协议 规程 一图流 阵容",
    "卫戍协议 规程 公式化运营 阵容",
    "卫戍协议 规程 完整阵容 攻略",
)
# 10 个主盟约，用于「卫戍协议 + 主盟约」定向搜索
BILI_MAIN_BONDS = ("卡西米尔", "炎", "维多利亚", "谢拉格", "阿戈尔",
                   "叙拉古", "乌萨斯", "伊比利亚", "莱塔尼亚", "萨尔贡")
BILI_BROAD_QUERIES = BILI_QUERIES + tuple(
    f"卫戍协议 规程 {bond} 阵容" for bond in BILI_MAIN_BONDS)
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def video_priority(title: str, description: str = "") -> tuple[int, str]:
    text = title + " " + description[:500]
    if not all(word in text for word in ("卫戍协议", "规程")):
        return 0, ""
    score = 10
    kind = ""
    if "一图流" in title:
        score += 35
        kind = "一图流"
    if any(word in title for word in ("阵容", "公式化", "轮椅")):
        score += 15
    if any(word in text for word in ("开局", "开头", "前置", "完整名单")):
        score += 8
        kind = kind or "前置信息候选"
    return score, kind


def _bili_session():
    """访问一次首页拿到 buvid3 等匿名 cookie，官方搜索接口才不返回 412。"""
    jar = http.cookiejar.CookieJar()
    opener = request.build_opener(request.HTTPCookieProcessor(jar))
    opener.open(request.Request("https://www.bilibili.com/",
                                headers={"User-Agent": BROWSER_UA}), timeout=30).read()
    return opener


def _bili_search_api(opener, query: str, limit: int) -> list[dict]:
    q = urlencode({"search_type": "video", "keyword": query,
                   "page": 1, "page_size": max(1, min(limit, 50))})
    raw = opener.open(request.Request(
        "https://api.bilibili.com/x/web-interface/search/type?" + q,
        headers={"User-Agent": BROWSER_UA, "Accept": "application/json",
                 "Referer": "https://search.bilibili.com/"}), timeout=30).read()
    payload = json.loads(raw.decode("utf-8", "replace"))
    if payload.get("code") != 0:
        raise RuntimeError(f"code={payload.get('code')} {payload.get('message')}")
    return ((payload.get("data") or {}).get("result") or [])


def _duration_seconds(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    total = 0.0
    for part in str(value or "").split(":"):
        if part.strip().isdigit():
            total = total * 60 + int(part)
    return total


def _clean_title(value: str) -> str:
    return html.unescape(re.sub(r"</?em[^>]*>", "", value or ""))


def _bili_search_ytdlp(query: str, limit: int) -> list[dict]:
    """备用通道：yt-dlp 的 bilisearch（近期常被 412 拦截）。"""
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True,
                           "extract_flat": "in_playlist", "playlistend": limit,
                           "socket_timeout": 20, "retries": 1}) as ydl:
        result = ydl.extract_info(f"bilisearch{limit}:{query}", download=False)
    out = []
    for entry in result.get("entries", []):
        raw = " ".join(str(entry.get(key) or "")
                       for key in ("url", "webpage_url", "id"))
        match = re.search(r"BV[0-9A-Za-z]+", raw)
        if not match:
            continue
        out.append({"bvid": match.group(0),
                    "title": re.sub(r"<[^>]+>", "", entry.get("title") or ""),
                    "description": entry.get("description") or "",
                    "uploader": entry.get("uploader") or "",
                    "uploader_id": str(entry.get("uploader_id") or ""),
                    "published_at": published_at(entry),
                    "view_count": int(entry.get("view_count") or 0),
                    "duration": float(entry.get("duration") or 0)})
    return out


def _bili_search(opener, query: str, limit: int) -> list[dict]:
    items = []
    for attempt in range(2):
        if opener is None:
            break
        try:
            for row in _bili_search_api(opener, query, limit):
                bvid = row.get("bvid") or ""
                if not bvid:
                    continue
                items.append({
                    "bvid": bvid,
                    "title": _clean_title(row.get("title") or ""),
                    "description": row.get("description") or "",
                    "uploader": row.get("author") or "",
                    "uploader_id": str(row.get("mid") or ""),
                    "published_at": (datetime.fromtimestamp(row["pubdate"], timezone.utc)
                                     .isoformat(timespec="seconds")
                                     if row.get("pubdate") else ""),
                    "view_count": int(row.get("play") or 0),
                    "duration": _duration_seconds(row.get("duration")),
                })
            break
        except Exception as exc:
            if attempt == 0:
                time.sleep(1.5)
                try:
                    opener = _bili_session()
                except Exception:
                    pass
                continue
            print(f"接口搜索受限：{query}：{exc}")
    if not items:
        try:
            items = _bili_search_ytdlp(query, limit)
        except Exception as exc:
            print(f"搜索受限：{query}：{str(exc).splitlines()[0]}")
    return items


def discover_bilibili(queries: list[str], limit: int = 20) -> int:
    """只取 B 站搜索列表元数据，不下载视频或调用大模型。"""
    db = connect()
    added = 0
    found: set[str] = set()
    opener = None
    try:
        try:
            opener = _bili_session()
        except Exception as exc:
            print(f"B 站会话初始化失败，改用 yt-dlp：{exc}")
        for query in queries:
            for item in _bili_search(opener, query, limit):
                url = "https://www.bilibili.com/video/" + item["bvid"]
                score, kind = video_priority(item["title"], item["description"])
                if not score:
                    continue
                found.add(url)
                cursor = db.execute("""INSERT OR IGNORE INTO videos
                    (url,title,description,published_at,discovered_at,query,
                     uploader,uploader_id,view_count,duration,discovery_score,content_format)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (url, item["title"], item["description"], item["published_at"],
                     now(), query, item["uploader"], item["uploader_id"],
                     item["view_count"], item["duration"], score, kind))
                added += cursor.rowcount
                db.execute("""UPDATE videos SET discovery_score=MAX(discovery_score,?),
                             content_format=CASE WHEN content_format='' THEN ? ELSE content_format END
                             WHERE url=?""", (score, kind, url))
            tag_versions(db)
            db.commit()
            print(f"搜索完成：{query}")
    finally:
        db.close()
    print(f"本次搜索得到 {len(found)} 条独立候选视频，新增入库 {added} 条；后续可直接批量自动提取")
    return len(found)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def published_at(info: dict) -> str:
    if info.get("timestamp"):
        return datetime.fromtimestamp(info["timestamp"], timezone.utc).isoformat()
    date = info.get("upload_date") or ""
    if len(date) == 8 and date.isdecimal():
        return f"{date[:4]}-{date[4:6]}-{date[6:]}"
    return date


def config(name: str) -> str:
    value = os.environ.get(name)
    if value:
        return value.strip()
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, val = line.partition("=")
            if sep and key.strip() == name:
                return val.strip().strip('"\'')
    return ""


def post_json(url: str, payload: dict, key: str, timeout: int = 60) -> dict:
    req = request.Request(url, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                          {"Authorization": f"Bearer {key}",
                           "Content-Type": "application/json"})
    with request.urlopen(req, timeout=timeout) as response:
        return json.load(response)


def discover(queries: list[str], limit: int) -> int:
    key = config("TAVILY_API_KEY")
    if not key:
        raise RuntimeError("缺少 TAVILY_API_KEY；请设置环境变量或 weishu/.env")
    db = connect()
    added = 0
    new_urls: list[str] = []
    try:
        for query in queries:
            result = post_json("https://api.tavily.com/search", {
                "query": query, "search_depth": "basic", "max_results": limit,
                "include_domains": ["bilibili.com", "youtube.com"],
                "include_answer": False, "include_raw_content": False,
            }, key)
            for item in result.get("results", []):
                url = item.get("url", "").split("?")[0].rstrip("/")
                title = item.get("title") or ""
                description = item.get("content") or ""
                if (not re.search(r"bilibili\.com/video/BV\w+|youtube\.com/watch|youtu\.be/", url)
                        or "规程" not in title):
                    continue
                priority, kind = video_priority(title, description)
                cursor = db.execute("""
                    INSERT OR IGNORE INTO videos
                    (url, title, description, published_at, discovered_at, query,
                     discovery_score, content_format)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (url, title or url, description,
                      item.get("published_date") or "", now(), query, priority, kind))
                added += cursor.rowcount
                if cursor.rowcount and "bilibili.com/video/" in url:
                    new_urls.append(url)
        tag_versions(db)
        db.commit()
        total = db.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
    finally:
        db.close()
    print(f"新增视频 {added} 条，库中共 {total} 条")
    for url in new_urls[:min(5, len(new_urls))]:
        try:
            register(url)
        except Exception as exc:
            print(f"来源元数据暂未补齐：{url}：{exc}")
    return added


def register(url: str) -> str:
    """登记指定 B 站视频，并保存作者、播放及粉丝数供来源筛选。"""
    match = re.search(r"bilibili\.com/video/(BV[0-9A-Za-z]+)", url)
    if not match:
        raise ValueError("目前只支持 B 站 BV 视频链接")
    canonical = "https://www.bilibili.com/video/" + match.group(1)
    try:
        import yt_dlp
    except ImportError as exc:
        raise RuntimeError("视频读取需要 yt-dlp：pip install -r requirements-tools.txt") from exc
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True,
                           "noplaylist": True, "skip_download": True}) as ydl:
        info = ydl.extract_info(canonical, download=False)
    if not info:
        raise RuntimeError("未读到视频元数据")
    uploader_id = str(info.get("uploader_id") or "")
    followers = 0
    if uploader_id.isdecimal():
        req = request.Request(
            f"https://api.bilibili.com/x/relation/stat?vmid={uploader_id}",
            headers={"User-Agent": "Mozilla/5.0",
                     "Referer": "https://www.bilibili.com/"})
        try:
            with request.urlopen(req, timeout=15) as response:
                payload = json.load(response)
            if payload.get("code") == 0:
                followers = int(payload.get("data", {}).get("follower") or 0)
        except (error.URLError, ValueError, KeyError):
            pass
    published = published_at(info)
    db = connect()
    try:
        db.execute("""
            INSERT INTO videos
            (url, title, description, published_at, discovered_at, query,
             uploader, uploader_id, follower_count, view_count, duration)
            VALUES (?, ?, ?, ?, ?, '用户提供', ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                title=excluded.title, description=excluded.description,
                published_at=excluded.published_at, uploader=excluded.uploader,
                uploader_id=excluded.uploader_id,
                follower_count=excluded.follower_count,
                view_count=excluded.view_count, duration=excluded.duration
        """, (canonical, info.get("title") or canonical,
              info.get("description") or "", published, now(),
              info.get("uploader") or "", uploader_id, followers,
              int(info.get("view_count") or 0), float(info.get("duration") or 0)))
        tag_versions(db)
        db.commit()
    finally:
        db.close()
    print(f"已登记：{info.get('title') or canonical}｜作者 {info.get('uploader') or '未知'}"
          f"｜粉丝 {followers}｜播放 {int(info.get('view_count') or 0)}")
    return canonical


def preview_bytes(path: Path) -> bytes:
    from PIL import Image

    with Image.open(path) as source:
        image = source.convert("RGB")
        image.thumbnail((900, 520))
        output = BytesIO()
        image.save(output, "JPEG", quality=83, optimize=True)
        return output.getvalue()


def collect_comments(url: str, limit: int = 8) -> int:
    """保存少量公开评论作为旁证，每条保留可点击的原评论定位。"""
    bvid = re.search(r"/video/(BV[0-9A-Za-z]+)", url)
    if not bvid:
        return 0

    def read_api(path: str) -> dict:
        req = request.Request("https://api.bilibili.com" + path,
                              headers={"User-Agent": "Mozilla/5.0",
                                       "Referer": "https://www.bilibili.com/"})
        with request.urlopen(req, timeout=12) as response:
            payload = json.load(response)
        if payload.get("code") != 0:
            raise RuntimeError(f"公开接口返回 {payload.get('code')}")
        return payload.get("data") or {}

    detail = read_api("/x/web-interface/view?bvid=" + bvid.group(1))
    if not detail.get("aid"):
        return 0
    replies = read_api(f"/x/v2/reply?type=1&sort=2&ps=20&oid={int(detail['aid'])}")
    selected = []
    for reply in replies.get("replies") or []:
        message = re.sub(r"\s+", " ", reply.get("content", {}).get("message", "")).strip()
        rpid = str(reply.get("rpid_str") or reply.get("rpid") or "")
        if (not rpid.isdecimal() or not 12 <= len(message) <= 240 or
                not any(word in message for word in ("盟约", "叠层", "禁用", "转职", "阵容", "实测", "替换"))):
            continue
        selected.append({"source": "comment", "kind": "玩家侧证", "text": message,
                         "url": url + "#reply" + rpid, "id": rpid})
        if len(selected) >= limit:
            break
    db = connect()
    try:
        row = db.execute("SELECT research_notes FROM videos WHERE url=?", (url,)).fetchone()
        if not row:
            return 0
        notes = json.loads(row["research_notes"])
        prior = {item.get("id") for item in notes if item.get("source") == "comment"}
        fresh = [item for item in selected if item["id"] not in prior]
        db.execute("UPDATE videos SET research_notes=? WHERE url=?",
                   (json.dumps(notes + fresh, ensure_ascii=False), url))
        db.commit()
        return len(fresh)
    finally:
        db.close()


def enrich(limit: int = 20) -> int:
    """补全旧来源的作者和热度信息，便于优先审核成熟创作者。"""
    db = connect()
    try:
        urls = [row[0] for row in db.execute(
            "SELECT url FROM videos WHERE follower_count=0 AND url LIKE '%bilibili.com/video/BV%' "
            "ORDER BY discovery_score DESC, view_count DESC LIMIT ?", (limit,))]
    finally:
        db.close()
    completed = 0
    for url in urls:
        try:
            register(url)
            completed += 1
        except Exception as exc:
            print(f"跳过来源：{url}：{exc}")
    print(f"已补全 {completed}/{len(urls)} 条来源")
    return completed


def add_note(url: str, stamp: float, source: str, kind: str, content: str) -> None:
    """把核对过的策略结论和证据点独立保存在本地来源库。"""
    if stamp < 0 or source not in ("speech", "frame") or kind not in (
            "strategy", "caution", "lineup") or not content.strip():
        raise ValueError("研究摘记的时间、来源、类别或内容无效")
    db = connect()
    try:
        row = db.execute("SELECT research_notes,duration FROM videos WHERE url=?",
                         (url,)).fetchone()
        if not row:
            raise ValueError("视频不在来源库中；先执行 register")
        if row["duration"] and stamp > row["duration"] + 5:
            raise ValueError("证据时间超过视频时长")
        notes = json.loads(row["research_notes"])
        note = {"time": stamp, "source": source, "kind": kind,
                "text": content.strip()}
        if note not in notes:
            notes.append(note)
        db.execute("UPDATE videos SET research_notes=? WHERE url=?",
                   (json.dumps(notes, ensure_ascii=False), url))
        db.commit()
        print(f"已保存研究摘记：{stamp:.0f} 秒 {content.strip()}")
    finally:
        db.close()


def _run(args: list[str]) -> None:
    result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=600)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout)[-900:])


def _yt_dlp(url: str, folder: Path, *args: str) -> None:
    try:
        import yt_dlp  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("视频读取需要 yt-dlp：pip install -r requirements-tools.txt") from exc
    _run([sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-progress",
          "--socket-timeout", "20", "--retries", "1",
          "-o", str(folder / "source.%(ext)s"), *args, url])


def _ffmpeg() -> str:
    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise RuntimeError("音频/抽帧需要 imageio-ffmpeg：pip install -r requirements-tools.txt") from exc
    return imageio_ffmpeg.get_ffmpeg_exe()


def _seconds(timestamp: str) -> float:
    bits = timestamp.replace(",", ".").split(":")
    return sum(float(v) * 60 ** i for i, v in enumerate(reversed(bits)))


def parse_vtt(path: Path) -> list[dict]:
    segments = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig", errors="replace")):
        lines = block.strip().splitlines()
        time_line = next((line for line in lines if " --> " in line), "")
        if not time_line:
            continue
        stamp = time_line.split(" --> ", 1)[0].strip()
        content = lines[lines.index(time_line) + 1:]
        text = re.sub(r"<[^>]+>", "", " ".join(content)).strip()
        if text and (not segments or segments[-1]["text"] != text):
            segments.append({"time": round(_seconds(stamp), 1), "text": text})
    return segments


def get_subtitles(url: str, folder: Path) -> list[dict]:
    _yt_dlp(url, folder, "--skip-download", "--write-subs", "--write-auto-subs",
            "--sub-langs", "zh.*,en.*", "--sub-format", "vtt/best")
    files = sorted(folder.glob("source*.vtt"),
                   key=lambda p: ("zh" not in p.name.lower(), p.name))
    return parse_vtt(files[0]) if files else []


def _transcribe(audio: Path) -> list[dict]:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError("无字幕视频需要 faster-whisper：pip install -r requirements-tools.txt") from exc
    model_dir = ROOT / ".tools" / "whisper"
    model_dir.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(config("WEISHU_WHISPER_MODEL") or "small",
                         device="cpu", compute_type="int8",
                         download_root=str(model_dir))
    chunks, _ = model.transcribe(str(audio), language="zh", vad_filter=True,
                                 beam_size=5)
    return [{"time": round(part.start, 1), "text": part.text.strip()}
            for part in chunks if part.text.strip()]


def get_transcript(url: str, folder: Path) -> list[dict]:
    try:
        subtitles = get_subtitles(url, folder)
        if subtitles:
            return subtitles
    except RuntimeError as exc:
        print(f"字幕读取失败，改用语音转写：{exc}")
    _yt_dlp(url, folder, "-f", "bestaudio", "--skip-unavailable-fragments")
    audio_files = [p for p in folder.glob("source.*") if p.suffix.lower() not in
                   (".vtt", ".json", ".mp4", ".webm")]
    if not audio_files:
        audio_files = [p for p in folder.glob("source.*") if p.suffix.lower() in (".mp4", ".webm")]
    if not audio_files:
        raise RuntimeError("未取得视频音轨")
    return _transcribe(audio_files[0])


def get_frames(url: str, folder: Path) -> list[tuple[float, Path]]:
    _yt_dlp(url, folder, "-f", "bestvideo[height<=480]/best[height<=480]",
            "--skip-unavailable-fragments")
    videos = [p for p in folder.glob("source.*") if p.suffix.lower() in
              (".mp4", ".webm", ".mkv")]
    if not videos:
        return []
    probe = subprocess.run([_ffmpeg(), "-i", str(videos[0])], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
    match = re.search(r"Duration:\s*([\d:.]+)", probe.stderr)
    duration = _seconds(match.group(1)) if match else 540.0
    step = max(20.0, duration / 12)
    _run([_ffmpeg(), "-y", "-i", str(videos[0]), "-vf",
          f"fps=1/{step:.3f},scale=960:-1",
          "-frames:v", "12", str(folder / "frame_%02d.jpg")])
    return [(i * step, p) for i, p in enumerate(sorted(folder.glob("frame_*.jpg")))]


def distinct_frames(frames: list[tuple[float, Path]]) -> list[tuple[float, Path]]:
    """合并几乎不变的讲解画面，保留最后一帧及其真实时间戳。"""
    try:
        from PIL import Image, ImageChops, ImageStat
    except ImportError as exc:
        raise RuntimeError("关键帧去重需要 Pillow：pip install -r requirements-tools.txt") from exc
    selected: list[tuple[float, Path]] = []
    previous = None
    for stamp, path in frames:
        with Image.open(path) as source:
            miniature = source.convert("L").resize((64, 64))
        if previous is None:
            selected.append((stamp, path))
        elif ImageStat.Stat(ImageChops.difference(previous, miniature)).mean[0] < 7:
            selected[-1] = (stamp, path)
        else:
            selected.append((stamp, path))
        previous = miniature
    return selected[:12]


def load_frames(folder: str) -> list[tuple[float, Path]]:
    """外部关键帧以秒数命名时保留真实时间，否则沿用每帧间隔30秒。"""
    paths = list(Path(folder).glob("*.jpg"))
    frames = [(float(path.stem) if path.stem.isdecimal() else float(i * 30), path)
              for i, path in enumerate(sorted(paths))]
    return sorted(frames, key=lambda item: item[0])


LINEUP_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"lineups": {
        "type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "title": {"type": "string"},
                "name": {"type": "string"},
                "opening_strategy": {"type": "string"},
                "operator_names": {"type": "array", "items": {"type": "string"}},
                "core_names": {"type": "array", "items": {"type": "string"}},
                "alternative_names": {"type": "array", "items": {"type": "string"}},
                "target_bonds": {"type": "array", "items": {"type": "string"}},
                "required_bonds": {"type": "array", "items": {"type": "string"}},
                "stacking_bonds": {"type": "array", "items": {"type": "string"}},
                "stacker_names": {"type": "array", "items": {"type": "string"}},
                "finisher_names": {"type": "array", "items": {"type": "string"}},
                "equipment": {"type": "array", "items": {"type": "string"}},
                "notes": {"type": "string"},
                "confidence": {"type": "number"},
                "evidence": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False,
                    "properties": {"time": {"type": "number"},
                                   "source": {"type": "string", "enum": ["speech", "frame"]},
                                   "description": {"type": "string"}},
                    "required": ["time", "source", "description"]}},
            },
            "required": ["title", "operator_names", "core_names", "alternative_names",
                         "target_bonds", "equipment", "notes", "confidence", "evidence"]}},
    },
    "required": ["lineups"],
}

SPEECH_ALIASES = {
    "地铃": "地灵", "地陵": "地灵", "浙光": "折光",
    "副奏": "复奏", "空闲": "空弦", "车尔泥": "车尔尼",
    "黑箭": "黑键", "维埃娜": "薇薇安娜", "维约安娜": "薇薇安娜",
    "奶羊": "纯烬艾雅法拉", "树羊": "艾雅法拉", "术羊": "艾雅法拉",
    "奥数": "奥术", "精淮": "精准",
}


def focused_transcript(segments: list[dict], max_windows: int = 4) -> str:
    """优先保留明确介绍阵容的语音段，连同前后名单和时间戳。"""
    anchors = []
    for segment in segments:
        words = segment["text"]
        score = (5 if "最终" in words or "大成" in words else
                 3 if "阵容" in words and any(t in words for t in ("构成", "组成", "推荐")) else
                 1 if "阵容" in words else 0)
        if score:
            anchors.append((score, float(segment["time"])))
    windows: list[tuple[float, float]] = []
    for _, stamp in sorted(anchors, key=lambda item: (-item[0], item[1])):
        if any(start <= stamp <= end for start, end in windows):
            continue
        windows.append((max(0.0, stamp - 5), stamp + 36))
        if len(windows) >= max_windows:
            break
    chosen = [segment for segment in segments
              if not windows or any(start <= segment["time"] <= end
                                    for start, end in windows)]
    lines = []
    for segment in chosen:
        words = segment["text"]
        for error_text, canonical in SPEECH_ALIASES.items():
            words = words.replace(error_text, canonical)
        lines.append(f"[{segment['time']:.0f}s] {words}")
    return "\n".join(lines)[:12000]


def explicit_roster_from_speech(segments: list[dict], game: Game) -> list[dict]:
    """口述明确标记最终阵容时，提取出现的干员与对应时间点。"""
    transcript = focused_transcript(segments, max_windows=1)
    anchor = next((int(match.group(1)) for line in transcript.splitlines()
                   if ("最终" in line or "大成" in line)
                   and (match := re.match(r"\[(\d+)s\]", line))), None)
    if anchor is None:
        return []
    names = sorted({operator.name for operator in game.operators.values()
                    if len(operator.name) >= 2},
                   key=len, reverse=True)
    name_pattern = re.compile("|".join(re.escape(name) for name in names))
    members: list[str] = []
    evidence: list[dict] = []
    for line in transcript.splitlines():
        match = re.match(r"\[(\d+)s\] (.*)", line)
        if not match:
            continue
        if not anchor <= int(match.group(1)) <= anchor + 22:
            continue
        found = list(dict.fromkeys(name_pattern.findall(match.group(2))))
        for name in found:
            if name not in members:
                members.append(name)
        if found:
            evidence.append({"time": float(match.group(1)), "source": "speech",
                             "description": "口述：" + "、".join(found)})
    if not 6 <= len(members) <= 12 or len(evidence) < 2:
        return []
    return [{"title": "最终阵容（口述）",
             "operator_names": members, "core_names": members,
             "alternative_names": [], "target_bonds": [], "required_bonds": [],
             "stacking_bonds": [], "stacker_names": [], "finisher_names": [],
             "equipment": [],
             "notes": "从明确介绍最终阵容的语音生成；请对照画面核实成员和目标盟约。",
             "confidence": 0.55, "evidence": evidence[:8]}]


def _ollama_chat(prompt: str, images: list[str] | None = None,
                 schema: dict | None = None, max_tokens: int = 1024) -> str:
    endpoint = (config("WEISHU_OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
    if not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::\d+)?", endpoint):
        raise ValueError("WEISHU_OLLAMA_URL 仅支持本机 Ollama 地址")
    payload = {
        "model": config("WEISHU_OLLAMA_MODEL") or "qwen3-vl:4b-instruct",
        "messages": [{"role": "user", "content": prompt, "images": images or []}],
        "stream": False, "think": False,
        "options": {"temperature": 0.1, "num_ctx": 8192,
                    "num_predict": max_tokens},
    }
    if config("WEISHU_OLLAMA_NUM_GPU"):
        payload["options"]["num_gpu"] = int(config("WEISHU_OLLAMA_NUM_GPU"))
    if schema:
        payload["format"] = schema
    req = request.Request(endpoint + "/api/chat",
                          json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                          {"Content-Type": "application/json"})
    try:
        with request.urlopen(req, timeout=900) as response:
            result = json.load(response)
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Ollama 返回 HTTP {exc.code}：{detail}") from exc
    except Exception as exc:
        raise RuntimeError("Ollama 调用失败；确认本机服务已启动且视觉模型已下载："
                           f"{exc}") from exc
    content = result.get("message", {}).get("content", "").strip()
    if not content:
        raise RuntimeError("Ollama 未返回内容")
    return content


def lineup_display_name(explicit: str, required: list[str], stacking: list[str],
                        target: list[str], game: Game) -> str:
    """优先用模型给的简称；否则按「副盟约 · 主盟约」拼一个稳定名字。"""
    explicit = (explicit or "").strip()
    if explicit:
        return explicit
    kinds = {bond.name: bond.kind for bond in game.bonds}
    bonds: list[str] = []
    for name in list(required) + list(stacking) + list(target):
        if name and name not in bonds:
            bonds.append(name)
    sub_bonds = [b for b in bonds if kinds.get(b) != "主盟约"]
    main_bonds = [b for b in bonds if kinds.get(b) == "主盟约"]
    parts = sub_bonds + main_bonds
    return "·".join(parts)


def _ocr_lines(path: Path) -> list[str]:
    """用项目自带的 PP-OCRv5 读一帧，返回文本行。"""
    from weishu_app.infrastructure.ocr import ocr_image

    lines = ocr_image(str(path))
    return [item["text"].strip() for item in lines
            if item.get("score", 0) >= 0.5 and item.get("text", "").strip()]


def frame_ocr_notes(frames: list[tuple[float, Path]], game: Game,
                    max_frames: int = 16) -> tuple[str, list[tuple[float, list[str]]]]:
    """关键帧 OCR → (给模型看的文字块, [(时间, 该帧出现的干员名)])。"""
    try:
        import weishu_app.infrastructure.ocr  # noqa: F401
    except Exception as exc:
        print(f"OCR 不可用，回退视觉模型：{exc}")
        return "", []
    names = [op.name for op in game.operators.values()]
    notes: list[str] = []
    found: list[tuple[float, list[str]]] = []
    for stamp, path in distinct_frames(frames)[:max_frames]:
        try:
            texts = _ocr_lines(path)
        except Exception as exc:
            print(f"OCR 失败，回退视觉模型：{exc}")
            return "", []
        hits: list[str] = []
        for text in texts:
            for name in names:
                if name in text and name not in hits:
                    hits.append(name)
        if hits:
            found.append((stamp, hits))
        keep = [t for t in texts if len(t) <= 24][:12]
        if keep:
            notes.append(f"[{stamp:.0f}s] " + " | ".join(keep))
    return "\n".join(notes), found


def bonds_from_roster(members: list[str], game: Game) -> tuple[list[str], list[str], list[str]]:
    """按上场名单反推可激活的盟约：主盟约取第一个达标的，副盟约取达标的前两个。"""
    from collections import Counter

    counts: Counter = Counter()
    for cid in set(members):
        for bond in set(game.operators[cid].bonds):
            counts[bond] += 1
    bonds = {bond.name: bond for bond in game.bonds}
    mains, subs = [], []
    for name, count in counts.most_common():
        bond = bonds.get(name)
        if not bond or count < bond.need:
            continue
        (mains if bond.kind == "主盟约" else subs).append(name)
    target = mains[:1] + subs[:2]
    return target[:1], subs[:2], target


def opening_from_speech(segments: list[dict], game: Game) -> str:
    """从字幕里找「开局 / 起手 / 前期 / 升本」那几句，拼成一句开局策略。"""
    keywords = ("开局", "起手", "前期", "前3", "前三", "头三", "升本", "升到", "节奏")
    first = [s.get("text", "").strip() for s in segments
             if any(w in s.get("text", "") for w in ("开局", "起手"))]
    picked = [t for t in first if 6 <= len(t) <= 40][:1]
    for segment in segments:
        text = segment.get("text", "").strip()
        if text in picked or not 6 <= len(text) <= 40:
            continue
        if any(word in text for word in keywords) and len(picked) < 2:
            picked.append(text)
    return "；".join(picked)[:80]


def roster_from_ocr(hits: list[tuple[float, list[str]]]) -> list[dict]:
    """某一帧直接读出了 6 个以上干员名时，直接成一套草稿。"""
    if not hits:
        return []
    best = max(hits, key=lambda item: len(item[1]))
    if len(best[1]) < 6:
        return []
    stamp, names = best
    return [{"title": "画面名单（OCR）", "name": "", "opening_strategy": "",
             "operator_names": names, "core_names": names, "alternative_names": [],
             "target_bonds": [], "required_bonds": [], "stacking_bonds": [],
             "stacker_names": [], "finisher_names": [], "equipment": [],
             "notes": f"由第 {stamp:.0f} 秒的关键帧 OCR 直接读出名单，需人工核对盟约与核心。",
             "confidence": 0.5,
             "evidence": [{"time": stamp, "source": "frame",
                           "description": "OcrCapture: " + "、".join(names)}]}]


def _extract(segments: list[dict], frames: list[tuple[float, Path]], game: Game,
             load_visual=None) -> list[dict]:
    explicit = explicit_roster_from_speech(segments, game)
    if explicit:
        return explicit
    transcript = focused_transcript(segments, max_windows=1)
    prompt = (
        "请从视频证据提取实际推荐的卫戍协议阵容，不要把干员池、对手或随口提及的干员当作阵容成员。"
        "只写有字幕或画面证据的内容；信息不全时省略该套阵容，不得补猜。"
        "同一阵容名单可能跨越相邻语音片段，中间穿插技能说明；"
        "可根据'然后是'等连接词合并，但不要拼接不同时期的阵容。"
        "语音识别常有错字，下面已将常见干员别名归一化，仍需结合上下文判断。"
        "operator_names 是完整上场名单，core_names 是不可替换的核心成员，"
        "alternative_names 是讲解中明确提到的替换候选。"
        "required_bonds 是不能被禁用的前置盟约，stacking_bonds 是主要叠层盟约，"
        "stacker_names 是核心叠层干员，finisher_names 是最终终端干员；"
        "这些字段没有直接证据时填空数组。"
        "name 是这套阵容的简称：用「副盟约·主盟约」拼接，例如「坚守·维多利亚」"
        "「奥术·精准·莱塔尼亚」；没有盟约线索时留空。"
        "opening_strategy 是讲解里明确给出的开局打法（起手干员、前几回合或升本节奏），"
        "一两句话，没有证据就留空。"
        "时间戳使用秒数，证据逐条指向语音或关键帧。"
        "没有确切证据时返回空的 lineups 数组。严格返回 JSON。"
        "名称必须取自下面的本地词表。\n"
        "干员：" + "、".join(o.name for o in game.operators.values()) + "\n"
        "盟约：" + "、".join(b.name for b in game.bonds) + "\n"
        "字幕/转写：\n" + transcript)
    if transcript:
        text_result = json.loads(_ollama_chat(
            prompt + "\n先仅根据语音提取最多一套证据最完整的最终阵容。"
            "如果口述列出完整名单，就按相邻语音片段合并。",
            schema=LINEUP_SCHEMA, max_tokens=2000))
        if isinstance(text_result, dict) and text_result.get("lineups"):
            return text_result["lineups"]
    if load_visual:
        frames.extend(load_visual())
    if not frames:
        return []

    ocr_text, ocr_hits = frame_ocr_notes(frames, game)
    if ocr_text:
        result = json.loads(_ollama_chat(
            prompt + "\n画面 OCR 文字（来自关键帧，可能有识别错字）：\n" + ocr_text,
            schema=LINEUP_SCHEMA, max_tokens=2000))
        if isinstance(result, dict) and result.get("lineups"):
            return result["lineups"]
        direct = roster_from_ocr(ocr_hits)
        if direct:
            print(f"OCR 直接读出 {len(direct[0]['operator_names'])} 名干员，生成草稿")
            return direct
        return []

    # OCR 不可用时的兜底：原来的视觉模型路径
    frame_notes = []
    for stamp, path in distinct_frames(frames):
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        note = _ollama_chat(
            "这是明日方舟卫戍协议视频的一帧。仅记录画面中清楚可见的上场阵容、干员名、"
            "盟约、装备及文字；看不清就说看不清。不要推测，也不要把备选干员池当成阵容。"
            "请用简短中文描述。",
            [encoded], max_tokens=180)
        frame_notes.append(f"[{stamp:.0f}s] {note}")
    result = json.loads(_ollama_chat(
        prompt + "\n关键帧观察：\n" + "\n".join(frame_notes),
        schema=LINEUP_SCHEMA, max_tokens=2000))
    if not isinstance(result, dict) or not isinstance(result.get("lineups"), list):
        raise RuntimeError("本地模型未返回可解析的阵容列表")
    return result["lineups"]


def _name_ids(names: list[str], game: Game) -> list[str]:
    lookup = {op.name: cid for cid, op in game.operators.items()}
    unknown = [name for name in names if name not in lookup]
    if unknown:
        raise ValueError("未知干员：" + "、".join(unknown))
    return [lookup[name] for name in names]


@contextmanager
def scratch_video():
    work = (APP / "debug" / "video_tmp").resolve()
    work.mkdir(parents=True, exist_ok=True)
    folder = work / f"weishu_video_{uuid4().hex}"
    folder.mkdir()
    try:
        yield folder
    finally:
        resolved = folder.resolve()
        if resolved.parent == work and resolved == folder:
            shutil.rmtree(resolved, ignore_errors=True)


def ingest(url: str, transcript_file: str = "", frames_dir: str = "",
           force: bool = False) -> int:
    game = Game()
    conn = connect()
    row = conn.execute("SELECT title, transcript, transcript_hash FROM videos WHERE url = ?",
                       (url,)).fetchone()
    if not row:
        conn.close()
        raise ValueError("视频不在来源库中；先执行 discover")
    try:
        with scratch_video() as folder:
            if transcript_file:
                path = Path(transcript_file)
                if path.suffix.lower() == ".vtt":
                    segments = parse_vtt(path)
                elif path.suffix.lower() == ".json":
                    segments = json.loads(path.read_text(encoding="utf-8"))
                    if not isinstance(segments, list) or any(
                            not isinstance(s, dict) or not isinstance(s.get("time"), (int, float))
                            or not isinstance(s.get("text"), str) for s in segments):
                        raise ValueError("转写 JSON 应为包含 time 和 text 的片段列表")
                else:
                    segments = [{"time": 0.0, "text": path.read_text(encoding="utf-8")}]
            elif row["transcript"] and not force:
                segments = json.loads(row["transcript"])
            else:
                try:
                    segments = get_transcript(url, folder)
                except Exception as exc:
                    print(f"字幕或音轨暂不可用，尝试画面：{exc}")
                    segments = []
            digest = hashlib.sha256(json.dumps(segments, ensure_ascii=False).encode()).hexdigest()
            existing = conn.execute("SELECT COUNT(*) FROM lineups WHERE video_url=?", (url,)).fetchone()[0]
            if digest == row["transcript_hash"] and existing and not force:
                print("视频内容未变化，跳过模型提取")
                return 0
            conn.execute("UPDATE videos SET transcript=?, transcript_hash=?, status='transcribed', error='' "
                         "WHERE url=?", (json.dumps(segments, ensure_ascii=False), digest, url))
            conn.commit()
            frames = load_frames(frames_dir) if frames_dir else []
            extracted = _extract(segments, frames, game,
                                 None if frames_dir else lambda: get_frames(url, folder))
            previews = {}
            for item in extracted:
                if not isinstance(item, dict):
                    continue
                for evidence in item.get("evidence") or []:
                    if not isinstance(evidence, dict) or evidence.get("source") != "frame" or not frames:
                        continue
                    stamp = evidence.get("time")
                    if not isinstance(stamp, (int, float)):
                        continue
                    time, frame = min(frames, key=lambda pair: abs(pair[0] - stamp))
                    if abs(time - stamp) <= 2:
                        previews[id(item)] = preview_bytes(frame)
                        break
        known_bonds = {b.name for b in game.bonds}
        accepted = []
        for item in extracted:
            try:
                if not isinstance(item, dict):
                    raise ValueError("阵容结构不正确")
                members = _name_ids(item["operator_names"], game)
                core = _name_ids(item["core_names"], game)
                alternatives = _name_ids(item["alternative_names"], game)
                # Roles come from the current operator catalog, not the LLM's guess.
                stackers, finishers = infer_lineup_roles(members, game)
                required = item.get("required_bonds") or item["target_bonds"]
                stacking = item.get("stacking_bonds") or []
                if not (required or stacking or item["target_bonds"]):
                    main_bonds, sub_bonds, target_bonds = bonds_from_roster(members, game)
                    if main_bonds:
                        required = main_bonds
                        stacking = sub_bonds
                        item["target_bonds"] = target_bonds
                if not item.get("opening_strategy"):
                    item["opening_strategy"] = opening_from_speech(segments, game)
                if not members or len(members) > 16 or not set(core).issubset(members):
                    raise ValueError("阵容为空或核心不在阵容中")
                if not set(stackers + finishers).issubset(members):
                    raise ValueError("叠层或终端干员不在上场名单")
                if not set(item["target_bonds"] + required + stacking).issubset(known_bonds):
                    raise ValueError("目标盟约不在当前赛季数据中")
                if not item["evidence"]:
                    raise ValueError("缺少时间戳证据")
                for evidence in item["evidence"]:
                    stamp = float(evidence["time"])
                    if not evidence["description"].strip():
                        raise ValueError("证据描述为空")
                    if evidence["source"] == "frame":
                        valid = any(abs(stamp - time) <= 2 for time, _ in frames)
                    elif evidence["source"] == "speech":
                        valid = any(abs(stamp - segment["time"]) <= 8 for segment in segments)
                    else:
                        valid = False
                    if not valid:
                        raise ValueError("证据时间点不在已取得的语音或画面内")
                accepted.append((item, members, core, alternatives, stackers,
                                 finishers, required, stacking))
            except (KeyError, TypeError, ValueError) as exc:
                print(f"跳过一套不完整阵容：{exc}")
        for index, (item, members, core, alternatives, stackers,
                    finishers, required, stacking) in enumerate(accepted):
            display = lineup_display_name(item.get("name", ""), required, stacking,
                                          item["target_bonds"], game)
            conn.execute("""
                INSERT INTO lineups
                (video_url, variant, title, operator_ids, core_ids, alternative_ids,
                target_bonds, equipment, notes, evidence, confidence, status, extracted_at,
                required_bonds, stacking_bonds, stacker_ids, finisher_ids, preview_jpeg,
                lineup_name, opening_strategy)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ready', ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(video_url, variant) DO UPDATE SET
                    title=excluded.title, operator_ids=excluded.operator_ids,
                    core_ids=excluded.core_ids, alternative_ids=excluded.alternative_ids,
                    target_bonds=excluded.target_bonds, equipment=excluded.equipment,
                    notes=excluded.notes, evidence=excluded.evidence,
                    confidence=excluded.confidence, status='ready', extracted_at=excluded.extracted_at,
                    required_bonds=excluded.required_bonds,
                    stacking_bonds=excluded.stacking_bonds,
                    stacker_ids=excluded.stacker_ids, finisher_ids=excluded.finisher_ids,
                    preview_jpeg=COALESCE(excluded.preview_jpeg,lineups.preview_jpeg),
                    lineup_name=excluded.lineup_name,
                    opening_strategy=excluded.opening_strategy
            """, (url, index, display or item["title"],
                  json.dumps(members), json.dumps(core),
                  json.dumps(alternatives), json.dumps(item["target_bonds"], ensure_ascii=False),
                  json.dumps(item["equipment"], ensure_ascii=False), item["notes"],
                  json.dumps(item["evidence"], ensure_ascii=False),
                  max(0.0, min(1.0, float(item["confidence"]))), now(),
                  json.dumps(required, ensure_ascii=False),
                  json.dumps(stacking, ensure_ascii=False),
                  json.dumps(stackers), json.dumps(finishers), previews.get(id(item)),
                  display, (item.get("opening_strategy") or "").strip()))
        conn.execute(f"""UPDATE videos SET status=CASE WHEN EXISTS (
            SELECT 1 FROM lineups WHERE video_url=? AND status IN {READY_STATES}
        ) THEN 'ready' ELSE 'reference' END, error='' WHERE url=?""", (url, url))
        tag_versions(conn)
        conn.commit()
        print(f"已入库 {len(accepted)} 套阵容｜{row['title']}")
        return len(accepted)
    finally:
        conn.close()


def add_lineup(url: str, title: str, operator_names: list[str], core_names: list[str],
               target_bonds: list[str], evidence_texts: list[str],
               equipment: list[str], notes: str, required_bonds: list[str] | None = None,
               stacking_bonds: list[str] | None = None,
               stacker_names: list[str] | None = None,
               finisher_names: list[str] | None = None,
               preview: Path | None = None, name: str = "",
               opening_strategy: str = "") -> int:
    """直接录入有时间点证据的阵容。"""
    game = Game()
    members = _name_ids(operator_names, game)
    core = _name_ids(core_names, game)
    inferred_stackers, inferred_finishers = infer_lineup_roles(members, game)
    # Explicitly verified video roles can supplement conservative trait rules.
    stackers = list(dict.fromkeys(_name_ids(stacker_names or [], game) + inferred_stackers))
    finishers = list(dict.fromkeys(_name_ids(finisher_names or [], game) + inferred_finishers))
    required_bonds = required_bonds if required_bonds is not None else target_bonds
    stacking_bonds = stacking_bonds or []
    if not members or not set(core).issubset(members):
        raise ValueError("成员不能为空，核心干员必须属于上场成员")
    if not set(stackers + finishers).issubset(members):
        raise ValueError("叠层和终端干员必须属于上场成员")
    if any(b not in {bond.name for bond in game.bonds}
           for b in target_bonds + required_bonds + stacking_bonds):
        raise ValueError("目标盟约不在本赛季数据中")
    evidence = []
    for value in evidence_texts:
        try:
            stamp, source, description = value.split(":", 2)
            stamp = float(stamp)
        except ValueError as exc:
            raise ValueError("证据格式应为 秒数:frame或speech:说明") from exc
        if stamp < 0 or source not in ("frame", "speech") or not description.strip():
            raise ValueError("证据时间、来源或说明无效")
        evidence.append({"time": stamp, "source": source, "description": description.strip()})
    if not evidence:
        raise ValueError("至少提供一条原视频时间点证据")
    conn = connect()
    try:
        video = conn.execute("SELECT duration FROM videos WHERE url=?", (url,)).fetchone()
        if not video:
            raise ValueError("视频不在来源库中；先执行 discover")
        if video["duration"] and any(item["time"] > video["duration"] + 5
                                     for item in evidence):
            raise ValueError("证据时间超过视频时长")
        variant = conn.execute("SELECT COALESCE(MAX(variant),-1)+1 FROM lineups "
                               "WHERE video_url=?", (url,)).fetchone()[0]
        cursor = conn.execute("""
            INSERT INTO lineups
            (video_url, variant, title, operator_ids, core_ids, alternative_ids,
            target_bonds, equipment, notes, evidence, confidence, status, extracted_at,
             required_bonds, stacking_bonds, stacker_ids, finisher_ids, preview_jpeg,
             lineup_name, opening_strategy)
            VALUES (?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, 0.8, 'ready', ?, ?, ?, ?, ?, ?, ?, ?)
        """, (url, variant, title, json.dumps(members), json.dumps(core),
              json.dumps(target_bonds, ensure_ascii=False),
              json.dumps(equipment, ensure_ascii=False), notes,
              json.dumps(evidence, ensure_ascii=False), now(),
              json.dumps(required_bonds, ensure_ascii=False),
              json.dumps(stacking_bonds, ensure_ascii=False),
              json.dumps(stackers), json.dumps(finishers),
              preview_bytes(preview) if preview else None,
              lineup_display_name(name, required_bonds, stacking_bonds, target_bonds, game)
              or title,
              opening_strategy.strip()))
        conn.execute("UPDATE videos SET status='ready' WHERE url=?", (url,))
        tag_versions(conn)
        conn.commit()
        print(f"已录入阵容 #{cursor.lastrowid}")
        return cursor.lastrowid
    finally:
        conn.close()


def query_lineups(bonds: list[str], limit: int = 20) -> None:
    """按盟约查已入库阵容（JSON 文本匹配，库很小，够用）。"""
    db = connect()
    try:
        rows = db.execute(f"""
            SELECT l.id, l.lineup_name, l.title, l.opening_strategy,
                   l.required_bonds, l.stacking_bonds, l.target_bonds,
                   l.confidence, v.uploader, v.title AS video_title, v.url
            FROM lineups l JOIN videos v ON v.url = l.video_url
            WHERE l.status IN {READY_STATES}
            ORDER BY l.confidence DESC, l.id""").fetchall()
    finally:
        db.close()
    picked = []
    for row in rows:
        haystack = " ".join([row["required_bonds"], row["stacking_bonds"],
                             row["target_bonds"], row["lineup_name"]])
        if bonds and not all(bond in haystack for bond in bonds):
            continue
        picked.append(row)
    if not picked:
        print("没有匹配的阵容" + (f"（盟约：{'、'.join(bonds)}）" if bonds else ""))
        return
    for row in picked[:limit]:
        merged = []
        for field in ("required_bonds", "stacking_bonds", "target_bonds"):
            for name in json.loads(row[field]):
                if name not in merged:
                    merged.append(name)
        bonds_text = " / ".join(merged)
        print(f"#{row['id']} {row['lineup_name'] or row['title']}")
        if row["opening_strategy"]:
            print(f"   开局：{row['opening_strategy']}")
        print(f"   盟约：{bonds_text or '未注明'}｜作者：{row['uploader'] or '未知'}"
              f"｜置信度 {row['confidence']:.0%}")
        print(f"   {row['url']}")
    print(f"共 {len(picked)} 套")


def publish() -> Path:
    """把审核后的本地库同步给 dist，无需重新打包程序。"""
    source = APP / "data" / "recommendations.sqlite"
    dist = APP / "dist"
    targets = [dist / name / "recommendations.sqlite" for name in ("StrongholdAssistant", "卫戍模拟器")
               if (dist / name / f"{name}.exe").is_file()]
    if not source.is_file() or not targets:
        raise RuntimeError("找不到来源数据库或打包版 exe")
    with connect(str(source)) as src:
        # 分发版可能已收到玩家评分；同步候选库前合并回开发库。
        known = {row[0] for row in src.execute("SELECT id FROM lineups")}
        for target in targets:
            if not target.is_file():
                continue
            with connect(str(target)) as dst:
                for row in dst.execute("SELECT * FROM lineup_ratings"):
                    if row["lineup_id"] not in known:
                        continue
                    old = src.execute("""SELECT updated_at FROM lineup_ratings
                                      WHERE lineup_id=? AND reviewer=?""",
                                      (row["lineup_id"], row["reviewer"])).fetchone()
                    if old is None or row["updated_at"] > old["updated_at"]:
                        src.execute("""INSERT OR REPLACE INTO lineup_ratings
                            (lineup_id,reviewer,score,comment,updated_at) VALUES (?,?,?,?,?)""",
                            tuple(row[key] for key in ("lineup_id", "reviewer", "score",
                                                       "comment", "updated_at")))
        src.commit()
        for target in targets:
            with connect(str(target)) as dst:
                src.backup(dst)
            print(f"已同步阵容库到 {target}")
    return targets[0]


def batch(limit: int, since: str = "", search: bool = False, force: bool = False) -> None:
    """可重复执行的小批量入口，单个视频失败不影响其他来源。"""
    if since:
        cutoff = datetime.fromisoformat(since)
        if cutoff.tzinfo is None:
            raise ValueError("--since 请带时区，例如 2026-11-30T16:00:00+08:00")
        since = cutoff.astimezone(timezone.utc).isoformat()
    if search:
        if not discover_bilibili(list(BILI_BROAD_QUERIES), max(30, limit)):
            try:
                discover(list(DEFAULT_QUERIES), max(8, limit))
            except Exception as exc:
                print(f"搜索源暂不可用，继续处理已保存的视频：{exc}")
    db = connect()
    try:
        urls = [row[0] for row in db.execute("""
            SELECT url FROM videos
            WHERE url LIKE 'https://www.bilibili.com/video/BV%'
              AND (?='' OR datetime(published_at)>=datetime(?))
              AND (? OR status NOT IN ('ready','approved'))
            ORDER BY discovery_score DESC, follower_count DESC, view_count DESC LIMIT ?
        """, (since, since, force, limit))]
    finally:
        db.close()
    total = comments = failed = 0
    for url in urls:
        try:
            comments += collect_comments(url)
        except Exception as exc:
            print(f"评论暂未取得：{url}｜{exc}")
        try:
            total += ingest(url, force=force)
        except Exception as exc:
            failed += 1
            print(f"本次未提取：{url}｜{exc}")
            db = connect()
            try:
                db.execute("UPDATE videos SET error=? WHERE url=?", (str(exc)[:1000], url))
                db.commit()
            finally:
                db.close()
    print(f"批次处理 {len(urls)} 条视频，入库 {total} 套，新增 {comments} 条评论侧证，"
          f"{failed} 条提取失败")


def main() -> None:
    parser = argparse.ArgumentParser(description="卫戍协议视频阵容研究")
    sub = parser.add_subparsers(dest="command", required=True)
    discover_cmd = sub.add_parser("discover", help="用 Tavily 搜索视频来源")
    discover_cmd.add_argument("--query", action="append", default=[])
    discover_cmd.add_argument("--limit", type=int, default=8)
    bili_cmd = sub.add_parser("discover-bili", help="批量搜索 B 站视频候选，不下载视频")
    bili_cmd.add_argument("--query", action="append", default=[])
    bili_cmd.add_argument("--limit", type=int, default=50)
    bili_cmd.add_argument("--bond", action="append", default=[],
                          help="按主盟约定向搜索，如 --bond 坚守；可重复")
    queue_cmd = sub.add_parser("queue", help="查看优先核查的候选视频")
    queue_cmd.add_argument("--limit", type=int, default=30)
    register_cmd = sub.add_parser("register", help="登记指定视频及作者公开信息")
    register_cmd.add_argument("url")
    enrich_cmd = sub.add_parser("enrich", help="补全已有来源的作者和热度信息")
    enrich_cmd.add_argument("--limit", type=int, default=20)
    note_cmd = sub.add_parser("note", help="保存视频研究摘记及时间点")
    note_cmd.add_argument("url")
    note_cmd.add_argument("--time", type=float, required=True)
    note_cmd.add_argument("--source", choices=("speech", "frame"), required=True)
    note_cmd.add_argument("--kind", choices=("strategy", "caution", "lineup"),
                          required=True)
    note_cmd.add_argument("--text", required=True)
    notes_cmd = sub.add_parser("notes", help="查看视频研究摘记")
    notes_cmd.add_argument("url")
    ingest_cmd = sub.add_parser("ingest", help="下载字幕/关键帧并提取阵容草稿")
    ingest_cmd.add_argument("url")
    ingest_cmd.add_argument("--transcript", default="", help="已有字幕 VTT 或转写文本")
    ingest_cmd.add_argument("--frames", default="", help="已有关键帧 JPG 文件夹")
    ingest_cmd.add_argument("--force", action="store_true", help="重新提取相同视频")
    batch_cmd = sub.add_parser("batch", help="批量采集评论并提取阵容，校验后直接入库")
    batch_cmd.add_argument("--limit", type=int, default=5)
    batch_cmd.add_argument("--since", default="", help="仅处理此时间之后发布的内容，带时区")
    batch_cmd.add_argument("--search", action="store_true", help="先搜索新的候选视频")
    batch_cmd.add_argument("--force", action="store_true", help="重新提取已存在的阵容")
    add_cmd = sub.add_parser("add", help="直接录入有时间点证据的阵容")
    add_cmd.add_argument("url")
    add_cmd.add_argument("--title", required=True)
    add_cmd.add_argument("--operator", action="append", required=True, help="可重复指定上场干员")
    add_cmd.add_argument("--core", action="append", default=[])
    add_cmd.add_argument("--bond", action="append", default=[])
    add_cmd.add_argument("--required-bond", action="append", default=[])
    add_cmd.add_argument("--stacking-bond", action="append", default=[])
    add_cmd.add_argument("--stacker", action="append", default=[])
    add_cmd.add_argument("--finisher", action="append", default=[])
    add_cmd.add_argument("--equipment", action="append", default=[])
    add_cmd.add_argument("--evidence", action="append", required=True,
                         help="秒数:frame或speech:说明")
    add_cmd.add_argument("--notes", default="")
    add_cmd.add_argument("--name", default="", help="阵容简称，如 坚守·维多利亚")
    add_cmd.add_argument("--opening", default="", help="推荐开局策略")
    add_cmd.add_argument("--preview", type=Path, help="与画面证据对应的本地关键帧")
    query_cmd = sub.add_parser("query", help="按盟约查询已入库阵容")
    query_cmd.add_argument("--bond", action="append", default=[],
                           help="盟约名，可重复；多个时要求同时满足")
    query_cmd.add_argument("--limit", type=int, default=20)
    sub.add_parser("list", help="查看来源和阵容草稿")
    sub.add_parser("publish", help="把数据库同步到 dist，无需重新打包")
    show_cmd = sub.add_parser("show", help="查看阵容证据")
    show_cmd.add_argument("id", type=int)
    approve_cmd = sub.add_parser("approve", help="核对后批准阵容进入推荐")
    approve_cmd.add_argument("id", type=int)
    rate_cmd = sub.add_parser("rate", help="记录玩家对已入库阵容的 1～5 分评价")
    rate_cmd.add_argument("id", type=int)
    rate_cmd.add_argument("--reviewer", required=True)
    rate_cmd.add_argument("--score", required=True, type=int)
    rate_cmd.add_argument("--comment", default="")
    args = parser.parse_args()
    if hasattr(args, "url"):
        match = re.search(r"bilibili\.com/video/(BV[0-9A-Za-z]+)", args.url)
        if match:
            args.url = "https://www.bilibili.com/video/" + match.group(1)
    if args.command == "discover":
        discover(args.query or list(DEFAULT_QUERIES), args.limit)
    elif args.command == "discover-bili":
        queries = list(args.query)
        queries += [f"卫戍协议 规程 {bond} 阵容" for bond in args.bond]
        discover_bilibili(queries or list(BILI_BROAD_QUERIES), args.limit)
    elif args.command == "query":
        query_lineups(args.bond, args.limit)
    elif args.command == "register":
        register(args.url)
    elif args.command == "enrich":
        enrich(args.limit)
    elif args.command == "note":
        add_note(args.url, args.time, args.source, args.kind, args.text)
    elif args.command == "notes":
        db = connect()
        try:
            row = db.execute("SELECT title,research_notes FROM videos WHERE url=?",
                             (args.url,)).fetchone()
            if not row:
                raise ValueError("视频不在来源库中")
            print(row["title"])
            print(json.dumps(json.loads(row["research_notes"]), ensure_ascii=False, indent=2))
        finally:
            db.close()
    elif args.command == "ingest":
        ingest(args.url, args.transcript, args.frames, args.force)
    elif args.command == "batch":
        if args.limit < 1:
            raise ValueError("--limit 至少为 1")
        batch(args.limit, args.since, args.search, args.force)
    elif args.command == "add":
        add_lineup(args.url, args.title, args.operator, args.core, args.bond,
                   args.evidence, args.equipment, args.notes,
                   args.required_bond or None, args.stacking_bond,
                   args.stacker, args.finisher, args.preview,
                   args.name, args.opening)
    elif args.command == "rate":
        from weishu_app.infrastructure.lineup_store import rate_lineup
        rate_lineup(args.id, args.reviewer, args.score, args.comment)
        print(f"已记录阵容 #{args.id} 的 {args.score} 分评价")
    elif args.command == "publish":
        publish()
    else:
        db = connect()
        try:
            if args.command == "list":
                for row in db.execute("""SELECT v.title, v.url, v.status, v.uploader,
                    v.follower_count, v.view_count, v.published_at,
                    COUNT(l.id) AS lineups FROM videos v LEFT JOIN lineups l ON l.video_url=v.url
                    GROUP BY v.url ORDER BY v.follower_count DESC, v.view_count DESC,
                    v.discovered_at DESC"""):
                    source = (f"｜{row['uploader']} 粉丝 {row['follower_count']} "
                              f"播放 {row['view_count']}｜{row['published_at']}"
                              if row["uploader"] else "")
                    print(f"{row['status']:10} {row['lineups']} 套  {row['title']}{source}"
                          f"\n  {row['url']}")
                for row in db.execute("SELECT id, status, title FROM lineups ORDER BY id"):
                    print(f"  #{row['id']} [{row['status']}] {row['title']}")
            elif args.command == "queue":
                for source in db.execute("SELECT url,title,description FROM videos").fetchall():
                    score, kind = video_priority(source["title"], source["description"])
                    db.execute("UPDATE videos SET discovery_score=?,content_format=? WHERE url=?",
                               (score, kind, source["url"]))
                db.commit()
                for row in db.execute("""SELECT title,url,content_format,discovery_score,
                    uploader,follower_count,view_count,duration FROM videos
                    WHERE status='discovered' ORDER BY discovery_score DESC,
                    follower_count DESC, view_count DESC LIMIT ?""", (args.limit,)):
                    print(f"{row['discovery_score']:2} {row['content_format'] or '普通'} "
                          f"{row['title']}｜{row['uploader']}｜粉丝 {row['follower_count']} "
                          f"播放 {row['view_count']}｜{row['duration']:.0f} 秒\n  {row['url']}")
            elif args.command == "show":
                row = db.execute("SELECT * FROM lineups WHERE id=?", (args.id,)).fetchone()
                if not row:
                    raise ValueError("阵容 ID 不存在")
                result = dict(row)
                preview = result.pop("preview_jpeg", None)
                result["preview_bytes"] = len(preview) if preview else 0
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command == "approve":
                row = db.execute("SELECT evidence, operator_ids, video_url FROM lineups WHERE id=?",
                                 (args.id,)).fetchone()
                if not row or not json.loads(row["evidence"]) or not json.loads(row["operator_ids"]):
                    raise ValueError("阵容缺少成员或证据，不能批准")
                db.execute("UPDATE lineups SET status='approved' WHERE id=?", (args.id,))
                db.execute("UPDATE videos SET status='approved' WHERE url=?",
                           (row["video_url"],))
                db.commit()
                print(f"阵容 #{args.id} 已批准")
        finally:
            db.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
