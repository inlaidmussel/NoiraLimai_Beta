"""
Assistant/yandex_music_importer.py - Импорт плейлистов и альбомов Яндекс.Музыки в MP3-плеер Ноиры.

Возможности:
- Парсинг публичных ссылок Яндекс.Музыки (/users/<owner>/playlists/<id>, /playlists/<uuid>, /album/<id>, /artist/<id>/tracks).
- Поддержка приватных плейлистов и раздела «Мне нравится» через чистый вход в Яндекс в изолированном профиле Chrome (CDP).
- Быстрый потоковый импорт (записи ymstream://...) с разрешением аудиопотока через yt-dlp по требованию + кэш с TTL.
- Скачивание потоковых треков плейлиста в оффлайн MP3 (yt-dlp + FFmpeg).
"""

from __future__ import annotations

import html
import json
import logging
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("YandexMusicImporter")

ASSISTANT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ASSISTANT_DIR.parent

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_YM_URL_RE = re.compile(
    r"https?://(?:www\.|m\.)?music\.yandex\.(?:ru|by|kz|ua|com|uz)/[^\s<>\"']+",
    re.IGNORECASE,
)

# Внутрисессионный кэш аудио-потоков: normalized_query -> (stream_url, expires_monotonic)
_STREAM_CACHE_LOCK = threading.Lock()
_STREAM_CACHE: Dict[str, Tuple[str, float]] = {}
_STREAM_TTL_SEC = 1800.0


def extract_yandex_music_url(text: str) -> str:
    m = _YM_URL_RE.search(text or "")
    return m.group(0).rstrip(".,);!?'\"") if m else ""


def is_yandex_music_url(url: str) -> bool:
    return bool(_YM_URL_RE.fullmatch((url or "").strip()))


def make_stream_entry(title: str, query: str = "", source_url: str = "") -> str:
    clean_title = (title or "").strip() or "Без названия"
    clean_query = (query or clean_title).strip()
    qs = urllib.parse.urlencode(
        {"title": clean_title, "q": clean_query, "src": (source_url or "").strip()},
        doseq=False,
    )
    return f"ymstream://track?{qs}"


def is_stream_entry(entry: str) -> bool:
    return str(entry or "").strip().startswith("ymstream://")


def parse_stream_entry(entry: str) -> Dict[str, str]:
    raw = str(entry or "").strip()
    if not raw.startswith("ymstream://"):
        return {"title": Path(raw).stem if raw else "", "q": "", "src": ""}
    parsed = urllib.parse.urlparse(raw)
    qs = urllib.parse.parse_qs(parsed.query)
    title = (qs.get("title") or [""])[0].strip() or "Трек (Поток)"
    query = (qs.get("q") or [title])[0].strip()
    src = (qs.get("src") or [""])[0].strip()
    return {"title": title, "q": query, "src": src}


def get_track_display_title(entry: str) -> str:
    if is_stream_entry(entry):
        return parse_stream_entry(entry)["title"]
    p = Path(str(entry or ""))
    return p.stem if p.name else "Трек не выбран"


def _fetch_text(url: str, timeout: float = 8.0, accept_json: bool = False) -> Tuple[int, str]:
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
        "Referer": "https://music.yandex.ru/",
    }
    if accept_json:
        headers["Accept"] = "application/json, text/plain, */*"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(3000000).decode("utf-8", errors="ignore")
            return int(getattr(resp, "status", 200)), raw
    except urllib.error.HTTPError as he:  # type: ignore[attr-defined]
        body = ""
        try:
            body = he.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        return int(he.code), body


def _extract_tracks_from_json_obj(data: Any) -> Tuple[str, List[Dict[str, str]]]:
    title = ""
    tracks: List[Dict[str, str]] = []
    seen = set()

    def _add_track(t_obj: Dict[str, Any]) -> None:
        t_name = str(t_obj.get("title") or "").strip()
        if not t_name:
            return
        artists_raw = t_obj.get("artists") or []
        artists: List[str] = []
        for a in artists_raw:
            if isinstance(a, dict) and a.get("name"):
                artists.append(str(a["name"]).strip())
            elif isinstance(a, str) and a.strip():
                artists.append(a.strip())
        full_label = f"{', '.join(artists)} - {t_name}" if artists else t_name
        key = full_label.lower()
        if key not in seen:
            seen.add(key)
            tracks.append({"title": full_label, "query": full_label})

    if isinstance(data, dict):
        pl = data.get("playlist") or data.get("result") or data.get("album") or data
        if isinstance(pl, dict):
            title = str(pl.get("title") or data.get("title") or "").strip()
            raw_list = pl.get("tracks") or []
            if not raw_list and isinstance(pl.get("volumes"), list):
                for vol in pl["volumes"]:
                    if isinstance(vol, list):
                        raw_list.extend(vol)
            for item in raw_list:
                if not isinstance(item, dict):
                    continue
                tr = item.get("track") if isinstance(item.get("track"), dict) else item
                if isinstance(tr, dict):
                    _add_track(tr)
            if not tracks and isinstance(data.get("tracks"), list):
                for item in data["tracks"]:
                    if isinstance(item, dict):
                        tr = item.get("track") if isinstance(item.get("track"), dict) else item
                        if isinstance(tr, dict):
                            _add_track(tr)
    return title, tracks


def extract_tracks_from_yandex_payload(raw_text: str) -> Tuple[str, List[Dict[str, str]]]:
    """Разбирает JSON API или HTML страницы Яндекс.Музыки -> (название, список {title, query})."""
    raw = (raw_text or "").strip()
    if not raw:
        return "", []

    try:
        parsed_json = json.loads(raw)
        title, tracks = _extract_tracks_from_json_obj(parsed_json)
        if tracks:
            return title or "Яндекс.Музыка", tracks
    except Exception:
        pass

    title = "Яндекс.Музыка"
    m_title = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]+)"', raw, re.IGNORECASE)
    if m_title:
        title = html.unescape(m_title.group(1)).strip()
    else:
        m_h1 = re.search(r"<title>([^<]+)</title>", raw, re.IGNORECASE)
        if m_h1:
            t_cand = html.unescape(m_h1.group(1)).split("—")[0].split("|")[0].strip()
            if t_cand:
                title = t_cand

    tracks: List[Dict[str, str]] = []
    seen = set()
    # Встроенный JSON в <script> / __NEXT_DATA__
    for m_tr in re.finditer(
        r'"title"\s*:\s*"([^"\\]{2,140})"[^}]{0,320}"artists"\s*:\s*\[\s*\{[^}]*"name"\s*:\s*"([^"\\]{1,100})"',
        raw,
    ):
        t_name = html.unescape(m_tr.group(1)).strip()
        artist = html.unescape(m_tr.group(2)).strip()
        label = f"{artist} - {t_name}" if artist else t_name
        low = label.lower()
        if low not in seen:
            seen.add(low)
            tracks.append({"title": label, "query": label})

    return title, tracks


def get_yandex_profile_dir(root_dir: Optional[Path] = None) -> Path:
    base = Path(root_dir) if root_dir else PROJECT_ROOT
    return base / "browser_profiles" / "yandex_music"


def has_yandex_session(root_dir: Optional[Path] = None) -> bool:
    p = get_yandex_profile_dir(root_dir)
    if not p.exists():
        return False
    try:
        return any(p.iterdir())
    except Exception:
        return False


def open_yandex_login_window(root_dir: Optional[Path] = None, timeout_sec: int = 240) -> Tuple[bool, str]:
    """Открывает чистый Chrome без флагов автоматизации для входа в аккаунт Яндекса (для приватных плейлистов)."""
    try:
        from shared.gemini_web_bridge import (
            _find_browser_executables,
            _find_free_port,
            _get_cdp_pages_count,
            _terminate_process,
            _terminate_profile_browsers,
            _wait_cdp_ready,
        )
    except Exception as exc:
        return False, f"Не удалось загрузить CDP-модуль браузера: {exc}"

    profile_dir = get_yandex_profile_dir(root_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    _terminate_profile_browsers(profile_dir)

    executables = _find_browser_executables()
    if not executables:
        return False, "На компьютере не найден установленный Google Chrome или Microsoft Edge."

    login_url = "https://passport.yandex.ru/auth?retpath=" + urllib.parse.quote("https://music.yandex.ru/", safe="")
    proc: Optional[subprocess.Popen] = None
    port = 0
    for _, exe_path in executables:
        port = _find_free_port()
        try:
            proc = subprocess.Popen(
                [
                    str(exe_path),
                    f"--user-data-dir={profile_dir}",
                    f"--remote-debugging-port={port}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--new-window",
                    "--window-size=1180,820",
                    login_url,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if _wait_cdp_ready(port, timeout_sec=12.0, proc=proc, user_data_dir=profile_dir):
                break
        except Exception:
            pass
        _terminate_process(proc)
        _terminate_profile_browsers(profile_dir)
        proc = None

    if proc is None:
        return False, "Не удалось открыть окно браузера для входа в Яндекс."

    try:
        deadline = time.monotonic() + max(45, int(timeout_sec))
        dead_ticks = 0
        empty_ticks = 0
        while time.monotonic() < deadline:
            cnt = _get_cdp_pages_count(port)
            if cnt is None:
                dead_ticks += 1
                if dead_ticks >= 3:
                    break
            elif cnt == 0:
                empty_ticks += 1
                if empty_ticks >= 2:
                    break
            else:
                dead_ticks = 0
                empty_ticks = 0
            time.sleep(0.4)
    finally:
        _terminate_process(proc)
        _terminate_profile_browsers(profile_dir)

    return True, "Сессия Яндекс.Музыки сохранена! Теперь можно импортировать приватные плейлисты."


def _fetch_via_yandex_browser(url: str, root_dir: Optional[Path] = None) -> Tuple[str, List[Dict[str, str]]]:
    """Читает приватный плейлист/коллекцию через сохранённый профиль Яндекс в headless Chrome."""
    profile_dir = get_yandex_profile_dir(root_dir)
    if not has_yandex_session(root_dir):
        return "", []
    try:
        from playwright.sync_api import sync_playwright
        from shared.gemini_web_bridge import (
            _find_browser_executables,
            _find_free_port,
            _terminate_process,
            _terminate_profile_browsers,
            _wait_cdp_ready,
        )
    except Exception:
        return "", []

    executables = _find_browser_executables()
    if not executables:
        return "", []

    _terminate_profile_browsers(profile_dir)
    proc = None
    port = 0
    for _, exe_path in executables:
        port = _find_free_port()
        try:
            proc = subprocess.Popen(
                [
                    str(exe_path),
                    f"--user-data-dir={profile_dir}",
                    f"--remote-debugging-port={port}",
                    "--headless=new",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--window-size=1280,860",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if _wait_cdp_ready(port, timeout_sec=12.0, proc=proc, user_data_dir=profile_dir):
                break
        except Exception:
            pass
        _terminate_process(proc)
        _terminate_profile_browsers(profile_dir)
        proc = None

    if proc is None:
        return "", []

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            try:
                ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                page.wait_for_timeout(3200)
                # Пробуем вытащить треки напрямую из DOM Яндекс.Музыки (работает и для SPA / React)
                dom_res = page.evaluate(
                    """() => {
                        const titleEl = document.querySelector('h1, [class*="PlaylistTitle"], [class*="PageHeader"] h1');
                        const h1 = titleEl ? (titleEl.innerText || '').trim() : '';
                        const rows = [];
                        const seen = new Set();
                        // Набор селекторов треков в старом и новом интерфейсе Яндекс.Музыки
                        const trackEls = document.querySelectorAll('[data-test-id="track"], .d-track, [class*="CommonTrack_root"], [class*="Track_root"]');
                        for (const row of trackEls) {
                            const tEl = row.querySelector('[class*="Track_title"], .d-track__title, a[href*="/track/"]');
                            const aEls = row.querySelectorAll('[class*="Artists_link"], .d-track__artists a, a[href*="/artist/"]');
                            const title = tEl ? (tEl.innerText || '').trim() : '';
                            const artists = Array.from(aEls).map(a => (a.innerText || '').trim()).filter(Boolean);
                            if (title) {
                                const label = artists.length ? `${artists.join(', ')} - ${title}` : title;
                                const k = label.toLowerCase();
                                if (!seen.has(k)) {
                                    seen.add(k);
                                    rows.push({title: label, query: label});
                                }
                            }
                        }
                        return {h1, rows, html: document.documentElement ? document.documentElement.outerHTML.slice(0, 600000) : ''};
                    }"""
                )
                if isinstance(dom_res, dict):
                    rows = dom_res.get("rows") or []
                    if rows:
                        return str(dom_res.get("h1") or "Яндекс.Музыка"), rows
                    html_txt = str(dom_res.get("html") or "")
                    if html_txt:
                        t_html, tr_html = extract_tracks_from_yandex_payload(html_txt)
                        if tr_html:
                            return (dom_res.get("h1") or t_html or "Яндекс.Музыка"), tr_html
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as exc:
        logger.debug(f"Headless Yandex browser fetch failed: {exc}")
    finally:
        _terminate_process(proc)
        _terminate_profile_browsers(profile_dir)
    return "", []


def fetch_yandex_playlist(
    url: str,
    limit: int = 200,
    root_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Загружает список треков из ссылки Яндекс.Музыки.
    Сначала пробует быстрые публичные API/HTML; при приватном доступе использует профиль браузера Яндекс.
    """
    clean_url = (url or "").strip()
    if not clean_url or "music.yandex." not in clean_url.lower():
        return {
            "ok": False,
            "title": "",
            "tracks": [],
            "requires_login": False,
            "error": "Укажите корректную ссылку Яндекс.Музыки (https://music.yandex.ru/...).",
        }

    candidates: List[Tuple[str, bool]] = []
    m_user_pl = re.search(r"/users/([^/]+)/playlists/(\d+)", clean_url)
    m_uuid = re.search(
        r"/playlists/((?:lk\.)?[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
        clean_url,
        re.IGNORECASE,
    )
    m_album = re.search(r"/album/(\d+)", clean_url)
    m_artist = re.search(r"/artist/(\d+)", clean_url)

    if m_user_pl:
        candidates.append(
            (f"https://music.yandex.ru/handlers/playlist.jsx?owner={m_user_pl.group(1)}&kinds={m_user_pl.group(2)}", True)
        )
    if m_uuid:
        uid = m_uuid.group(1)
        candidates.append((f"https://api.music.yandex.net/playlist/{uid}", True))
        if uid.lower().startswith("lk."):
            candidates.append((f"https://music.yandex.ru/handlers/playlist.jsx?uuid={uid}", True))
    if m_album:
        candidates.append((f"https://music.yandex.ru/handlers/album.jsx?album={m_album.group(1)}", True))
    if m_artist:
        candidates.append((f"https://music.yandex.ru/handlers/artist.jsx?artist={m_artist.group(1)}&what=tracks", True))
    candidates.append((clean_url, False))

    auth_blocked = False
    best_title = ""
    for endpoint, want_json in candidates:
        try:
            code, raw = _fetch_text(endpoint, timeout=8.0, accept_json=want_json)
            if code in (401, 403):
                auth_blocked = True
                continue
            if code >= 400 or not raw:
                continue
            t_found, tracks = extract_tracks_from_yandex_payload(raw)
            if t_found and not best_title:
                best_title = t_found
            if tracks:
                return {
                    "ok": True,
                    "title": best_title or t_found or "Яндекс.Музыка",
                    "tracks": tracks[:limit],
                    "requires_login": False,
                    "error": "",
                }
        except Exception as exc:
            logger.debug(f"Yandex endpoint {endpoint} failed: {exc}")

    # Если публично не получилось — пробуем через авторизованную сессию Яндекса в профиле браузера
    if has_yandex_session(root_dir):
        b_title, b_tracks = _fetch_via_yandex_browser(clean_url, root_dir=root_dir)
        if b_tracks:
            return {
                "ok": True,
                "title": b_title or best_title or "Яндекс.Музыка",
                "tracks": b_tracks[:limit],
                "requires_login": False,
                "error": "",
            }

    needs_login = auth_blocked or not has_yandex_session(root_dir)
    err_msg = (
        "Не удалось прочитать треки (плейлист закрыт настройками приватности или требует входа в Яндекс). "
        "Откройте доступ по ссылке в Яндекс.Музыке или нажмите «🌐 Войти в Яндекс»."
        if needs_login
        else "Не найдено ни одного трека по этой ссылке. Проверьте URL плейлиста/альбома."
    )
    return {
        "ok": False,
        "title": best_title,
        "tracks": [],
        "requires_login": needs_login,
        "error": err_msg,
    }


def _ensure_ytdlp_thread_safe() -> None:
    """Отключает вызов platform.win32_ver() внутри windows_enable_vt_mode (Python 3.14 + Qt thread WMI abort)."""
    try:
        import sys
        import yt_dlp.utils._utils as _yt_u  # type: ignore
        _noop = lambda: None
        if getattr(_yt_u, "windows_enable_vt_mode", None) is not _noop:
            _yt_u.windows_enable_vt_mode = _noop
        _yt_mod = sys.modules.get("yt_dlp.YoutubeDL")
        if _yt_mod is not None and hasattr(_yt_mod, "windows_enable_vt_mode"):
            _yt_mod.windows_enable_vt_mode = _noop
    except Exception:
        pass


def resolve_audio_stream_url(search_query: str) -> Tuple[bool, str, str]:
    """Находит прямую аудио-ссылку через yt-dlp для потокового воспроизведения трека."""
    clean_q = (search_query or "").strip()
    if not clean_q:
        return False, "", "Пустой запрос трека."

    cache_key = clean_q.lower()
    now = time.monotonic()
    with _STREAM_CACHE_LOCK:
        hit = _STREAM_CACHE.get(cache_key)
        if hit and hit[1] > now:
            return True, hit[0], ""

    try:
        import yt_dlp  # type: ignore
        _ensure_ytdlp_thread_safe()

        opts = {
            "format": "bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "default_search": "ytsearch1",
            "skip_download": True,
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch1:{clean_q}", download=False)
        entry = (info.get("entries") or [info])[0] if isinstance(info, dict) else None
        stream_url = str((entry or {}).get("url") or "").strip()
        if stream_url.startswith("http"):
            with _STREAM_CACHE_LOCK:
                _STREAM_CACHE[cache_key] = (stream_url, now + _STREAM_TTL_SEC)
            return True, stream_url, ""
        return False, "", f"Не найден аудиопоток для «{clean_q}»."
    except Exception as exc:
        return False, "", f"Ошибка поиска потока для «{clean_q}»: {exc}"


def _sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return (cleaned[:96] or "track")


def download_track_to_mp3(
    title: str,
    query: str,
    dest_dir: Path,
    cancel_event: Optional[threading.Event] = None,
) -> Tuple[bool, str, str]:
    """Скачивает потоковый трек Яндекс.Музыки в оффлайн MP3 (192 kbps) через yt-dlp + FFmpeg."""
    if cancel_event is not None and cancel_event.is_set():
        return False, "", "Скачивание отменено."

    dest_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = _sanitize_filename(title)
    expected_mp3 = dest_dir / f"{safe_stem}.mp3"
    if expected_mp3.exists() and expected_mp3.stat().st_size > 1024:
        return True, str(expected_mp3.resolve()), ""

    try:
        from youtube_downloader import _resolve_ffmpeg_location
        ff_dir = _resolve_ffmpeg_location()
    except Exception:
        ff_dir = ""

    try:
        import yt_dlp  # type: ignore

        opts: Dict[str, Any] = {
            "format": "bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "default_search": "ytsearch1",
            "outtmpl": str(dest_dir / f"{safe_stem}.%(ext)s"),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
        }
        if ff_dir:
            opts["ffmpeg_location"] = ff_dir

        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.extract_info(f"ytsearch1:{query or title}", download=True)

        if expected_mp3.exists() and expected_mp3.stat().st_size > 1024:
            return True, str(expected_mp3.resolve()), ""
        # Резерв: вдруг расширение осталось m4a/opus без ffmpeg
        for cand in dest_dir.glob(f"{safe_stem}.*"):
            if cand.suffix.lower() in {".mp3", ".m4a", ".ogg", ".opus", ".wav"} and cand.stat().st_size > 1024:
                return True, str(cand.resolve()), ""
        return False, "", f"Файл не сохранён для «{title}»."
    except Exception as exc:
        return False, "", f"Ошибка скачивания «{title}»: {exc}"
