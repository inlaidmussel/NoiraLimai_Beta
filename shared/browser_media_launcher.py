"""
browser_media_launcher.py - Интеллектуальный разбор команды «включи в браузере ...» (v4.1).

Анализирует целевой домен/площадку или категорию контента из голосовой/текстовой фразы,
очищает поисковый запрос, быстро находит первую релевантную ссылку (YouTube, RuTube,
Pornhub, DuckDuckGo site:) с мгновенным откатом на страницу поиска сайта и открывает
вкладку в основном браузере пользователя.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("BrowserMediaLauncher")

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class SiteSpec:
    key: str
    domain: str
    display_name: str
    aliases: Tuple[str, ...]
    search_url_template: str
    category: str = "general"


_SITE_SPECS: Tuple[SiteSpec, ...] = (
    SiteSpec(
        key="youtube",
        domain="youtube.com",
        display_name="YouTube",
        aliases=("ютуб", "ютубе", "ютуба", "ютюб", "ютюбе", "youtube", "yt"),
        search_url_template="https://www.youtube.com/results?search_query={q}",
        category="video",
    ),
    SiteSpec(
        key="youtube_music",
        domain="music.youtube.com",
        display_name="YouTube Music",
        aliases=("ютуб мьюзик", "youtube music", "ютюб мьюзик"),
        search_url_template="https://music.youtube.com/search?q={q}",
        category="music",
    ),
    SiteSpec(
        key="vkvideo",
        domain="vkvideo.ru",
        display_name="VK Видео",
        aliases=("вк видео", "вквидео", "vk video", "vkvideo", "вконтакте видео", "вк", "vk"),
        search_url_template="https://vkvideo.ru/?q={q}",
        category="video",
    ),
    SiteSpec(
        key="rutube",
        domain="rutube.ru",
        display_name="RuTube",
        aliases=("рутуб", "рутубе", "рутюб", "rutube"),
        search_url_template="https://rutube.ru/search/?query={q}",
        category="video",
    ),
    SiteSpec(
        key="twitch",
        domain="twitch.tv",
        display_name="Twitch",
        aliases=("твич", "твиче", "твича", "twitch", "стрим", "стримы"),
        search_url_template="https://www.twitch.tv/search?term={q}",
        category="stream",
    ),
    SiteSpec(
        key="pornhub",
        domain="pornhub.com",
        display_name="Pornhub",
        aliases=(
            "порно", "порнуха", "порнуху", "порнушку", "порнхаб", "порнхабе",
            "pornhub", "xxx", "18+", "ххх", "клубничка",
        ),
        search_url_template="https://www.pornhub.com/video/search?search={q}",
        category="adult",
    ),
    SiteSpec(
        key="xvideos",
        domain="xvideos.com",
        display_name="XVideos",
        aliases=("xvideos", "иксвидеос"),
        search_url_template="https://www.xvideos.com/?k={q}",
        category="adult",
    ),
    SiteSpec(
        key="kinopoisk",
        domain="kinopoisk.ru",
        display_name="Кинопоиск",
        aliases=("кинопоиск", "кинопоиске", "kinopoisk", "фильм", "фильмы", "кино", "сериал", "сериалы"),
        search_url_template="https://www.kinopoisk.ru/index.php?kp_query={q}",
        category="cinema",
    ),
    SiteSpec(
        key="jutsu",
        domain="jut.su",
        display_name="Jut.su (Аниме)",
        aliases=("джутсу", "jutsu", "jut.su", "аниме"),
        search_url_template="https://www.google.com/search?q=site%3Ajut.su+{q}",
        category="anime",
    ),
    SiteSpec(
        key="tiktok",
        domain="tiktok.com",
        display_name="TikTok",
        aliases=("тикток", "тиктоке", "tiktok"),
        search_url_template="https://www.tiktok.com/search?q={q}",
        category="video",
    ),
    SiteSpec(
        key="yandex_music",
        domain="music.yandex.ru",
        display_name="Яндекс Музыка",
        aliases=("яндекс музыка", "яндекс музыке", "yandex music"),
        search_url_template="https://music.yandex.ru/search?text={q}",
        category="music",
    ),
    SiteSpec(
        key="soundcloud",
        domain="soundcloud.com",
        display_name="SoundCloud",
        aliases=("саундклауд", "саундклауде", "soundcloud"),
        search_url_template="https://soundcloud.com/search?q={q}",
        category="music",
    ),
    SiteSpec(
        key="dzen",
        domain="dzen.ru",
        display_name="Дзен",
        aliases=("дзен", "дзене", "dzen"),
        search_url_template="https://dzen.ru/search?query={q}",
        category="video",
    ),
    SiteSpec(
        key="reddit",
        domain="reddit.com",
        display_name="Reddit",
        aliases=("реддит", "реддите", "reddit"),
        search_url_template="https://www.reddit.com/search/?q={q}",
        category="forum",
    ),
    SiteSpec(
        key="wikipedia",
        domain="ru.wikipedia.org",
        display_name="Википедия",
        aliases=("википедия", "википедии", "википедию", "вики", "wikipedia"),
        search_url_template="https://ru.wikipedia.org/w/index.php?search={q}",
        category="wiki",
    ),
    SiteSpec(
        key="yandex",
        domain="ya.ru",
        display_name="Яндекс",
        aliases=("яндекс", "яндексе", "yandex"),
        search_url_template="https://ya.ru/search/?text={q}",
        category="search",
    ),
    SiteSpec(
        key="google",
        domain="google.com",
        display_name="Google",
        aliases=("гугл", "гугле", "google"),
        search_url_template="https://www.google.com/search?q={q}",
        category="search",
    ),
)

_BROWSER_PREFIX_RE = re.compile(
    r"^(?:(?:включи|вруби|открой|найди|поставь|запусти|покажи)\s+(?:мне\s+|пожалуйста\s+)?в\s+браузере"
    r"|в\s+браузере\s+(?:включи|вруби|открой|найди|поставь|запусти|покажи))"
    r"(?:\s+на\s+|\s+через\s+|\s+сайт\s+|\s+в\s+|\s*[:,-]\s*|\s+)(.+)$",
    re.IGNORECASE,
)

_DOMAIN_RE = re.compile(
    r"\b(?:https?://)?(?:www\.)?([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:com|ru|org|net|io|tv|gg|me|pro|cc|su|to|xxx|adult|live|info|app|ai|dev|рф|one|co|biz|ua|by|kz|club|fun|site|xyz|online|top|zone|stream|watch|fm))(?:/[^\s]*)?\b",
    re.IGNORECASE,
)

_GENERIC_DOMAIN_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{2,15})+$",
    re.IGNORECASE,
)

_FILLER_TOKENS = {
    "видео", "видос", "видосик", "ролик", "ролики", "клип", "клипы",
    "выпуск", "канал", "страницу", "сайт", "контент", "пожалуйста",
    "мне", "на", "в", "через", "сайте", "про", "смотреть", "посмотреть",
}


def extract_browser_media_remainder(text: str) -> Optional[str]:
    """Возвращает остаток фразы после «включи/открой в браузере ...», либо None если это не та команда."""
    clean = " ".join((text or "").strip().split())
    if not clean:
        return None
    m = _BROWSER_PREFIX_RE.match(clean)
    if not m:
        return None
    rem = (m.group(1) or "").strip(" :,-\"'«»")
    return rem or None


def _clean_search_tokens(raw_text: str) -> str:
    tokens = [tok for tok in re.split(r"\s+", (raw_text or "").strip()) if tok]
    filtered = [t for t in tokens if t.lower().strip(".,!?\"'«»") not in _FILLER_TOKENS]
    joined = " ".join(filtered).strip(" .,!?\"'«»")
    if joined:
        return joined
    # Не возвращаем пустоту, если пользователь ввёл только служебное слово
    return " ".join(tokens).strip(" .,!?\"'«»")


def _find_spec_and_clean_query(remainder: str) -> Tuple[Optional[SiteSpec], Optional[str], str]:
    """
    Возвращает (site_spec, explicit_domain, cleaned_query).
    """
    work = " ".join((remainder or "").strip().split())

    # 1. Явный домен в запросе (например twitch.tv, reddit.com)
    m_dom = _DOMAIN_RE.search(work)
    if m_dom:
        dom = m_dom.group(1).lower()
        stripped = (work[:m_dom.start()] + " " + work[m_dom.end():]).strip()
        for spec in _SITE_SPECS:
            if spec.domain == dom or dom.endswith("." + spec.domain):
                return spec, spec.domain, _clean_search_tokens(stripped)
        return None, dom, _clean_search_tokens(stripped)

    # 2. Поиск по таблице известных площадок и категорий (от самых длинных алиасов к коротким)
    alias_pairs: List[Tuple[str, SiteSpec]] = []
    for spec in _SITE_SPECS:
        for al in spec.aliases:
            alias_pairs.append((al, spec))
    alias_pairs.sort(key=lambda it: len(it[0]), reverse=True)

    low_work = work.lower()
    for alias, spec in alias_pairs:
        pat = re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.IGNORECASE)
        m_al = pat.search(low_work)
        if m_al:
            stripped = (work[:m_al.start()] + " " + work[m_al.end():]).strip()
            return spec, spec.domain, _clean_search_tokens(stripped)

    return None, None, _clean_search_tokens(work)


def _fetch_text(url: str, timeout_sec: float = 2.5) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read(1500000)
        return raw.decode("utf-8", errors="ignore")


def _resolve_youtube_first(search_query: str) -> Optional[str]:
    if not search_query:
        return "https://www.youtube.com/"
    s_url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(search_query)}"
    try:
        body = _fetch_text(s_url, timeout_sec=2.6)
        # Ищем первый реальный videoId из ytInitialData
        m = re.search(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', body)
        if m:
            return f"https://www.youtube.com/watch?v={m.group(1)}"
    except Exception as exc:
        logger.debug(f"YouTube direct videoId lookup failed: {exc}")
    return None


def _resolve_rutube_first(search_query: str) -> Optional[str]:
    if not search_query:
        return "https://rutube.ru/"
    api_url = f"https://rutube.ru/api/search/video/?query={urllib.parse.quote_plus(search_query)}&format=json"
    try:
        body = _fetch_text(api_url, timeout_sec=2.5)
        data = json.loads(body)
        results = data.get("results") or []
        if isinstance(results, list) and results:
            v_url = str(results[0].get("video_url") or "").strip()
            if v_url.startswith("http"):
                return v_url
    except Exception as exc:
        logger.debug(f"RuTube API lookup failed: {exc}")
    return None


def _resolve_pornhub_first(search_query: str) -> Optional[str]:
    if not search_query:
        return "https://www.pornhub.com/"
    s_url = f"https://www.pornhub.com/video/search?search={urllib.parse.quote_plus(search_query)}"
    try:
        body = _fetch_text(s_url, timeout_sec=2.5)
        m = re.search(r'href="(/view_video\.php\?viewkey=[a-zA-Z0-9]+)"', body)
        if m:
            return f"https://www.pornhub.com{html.unescape(m.group(1))}"
    except Exception as exc:
        logger.debug(f"Pornhub direct lookup fallback to search page: {exc}")
    return None


def _resolve_duckduckgo_site_first(domain: str, search_query: str) -> Optional[str]:
    if not domain or not search_query:
        return None
    q = f"site:{domain} {search_query}".strip()
    ddg_url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(q)}"
    try:
        body = _fetch_text(ddg_url, timeout_sec=2.6)
        for m in re.finditer(r'class="result__a"[^>]+href="([^"]+)"', body):
            href = html.unescape(m.group(1))
            if "uddg=" in href:
                parsed = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                cand = (parsed.get("uddg") or [""])[0]
            else:
                cand = href
            if cand.startswith("http") and domain.lower() in urllib.parse.urlparse(cand).netloc.lower():
                return cand
    except Exception as exc:
        logger.debug(f"DuckDuckGo site lookup fallback: {exc}")
    return None


def _build_search_url(spec: Optional[SiteSpec], domain: Optional[str], search_query: str) -> str:
    encoded = urllib.parse.quote_plus(search_query) if search_query else ""
    if spec is not None:
        if not encoded:
            return f"https://www.{spec.domain}/" if spec.domain.count(".") == 1 else f"https://{spec.domain}/"
        return spec.search_url_template.format(q=encoded)
    if domain:
        if not encoded:
            return f"https://{domain}/"
        return f"https://www.google.com/search?q={urllib.parse.quote_plus(f'site:{domain} {search_query}')}"
    return f"https://www.google.com/search?q={encoded}" if encoded else "https://www.google.com/"


class BrowserMediaLauncher:
    """Анализирует команду «включи в браузере» и открывает 1-е подходящее видео или страницу."""

    def parse(
        self,
        user_query: str,
        ai_fallback_fn: Optional[Callable[[str], Optional[Dict[str, str]]]] = None,
    ) -> Optional[Dict[str, Any]]:
        remainder = extract_browser_media_remainder(user_query)
        if not remainder:
            return None

        spec, domain, cleaned_query = _find_spec_and_clean_query(remainder)
        used_ai = False

        # Гибрид: если ни домен, ни известная категория не опознаны локально — пробуем активный ИИ
        if spec is None and not domain and ai_fallback_fn is not None and cleaned_query:
            try:
                ai_res = ai_fallback_fn(remainder)
                if isinstance(ai_res, dict):
                    ai_dom = str(ai_res.get("domain") or "").strip().lower()
                    ai_dom = re.sub(r"^https?://(?:www\.)?", "", ai_dom).split("/")[0]
                    ai_q = str(ai_res.get("search_query") or "").strip()
                    if ai_dom and _GENERIC_DOMAIN_RE.fullmatch(ai_dom):
                        used_ai = True
                        for cand_spec in _SITE_SPECS:
                            if cand_spec.domain == ai_dom or ai_dom.endswith("." + cand_spec.domain):
                                spec = cand_spec
                                domain = cand_spec.domain
                                break
                        if not domain:
                            domain = ai_dom
                        if ai_q:
                            cleaned_query = _clean_search_tokens(ai_q) or ai_q
            except Exception as exc:
                logger.debug(f"AI domain fallback skipped: {exc}")

        # Если площадка так и не указана — для «видео/клип» по умолчанию YouTube, иначе Google
        if spec is None and not domain:
            low_rem = remainder.lower()
            if any(k in low_rem for k in ("видео", "ролик", "клип", "трейлер", "обзор", "смотреть")):
                spec = _SITE_SPECS[0]  # YouTube
            else:
                spec = _SITE_SPECS[-1]  # Google
            domain = spec.domain

        site_label = spec.display_name if spec is not None else (domain or "Браузер")
        return {
            "remainder": remainder,
            "site_key": spec.key if spec else "custom_domain",
            "site_label": site_label,
            "domain": domain or "",
            "search_query": cleaned_query,
            "spec": spec,
            "used_ai": used_ai,
        }

    def resolve_target_url(self, parsed: Dict[str, Any]) -> Tuple[str, bool]:
        """Возвращает (target_url, is_direct_item) — 1-ю найденную ссылку или URL поиска на сайте."""
        spec: Optional[SiteSpec] = parsed.get("spec")
        domain: str = str(parsed.get("domain") or "")
        q: str = str(parsed.get("search_query") or "")
        search_url = _build_search_url(spec, domain, q)

        direct_url: Optional[str] = None
        site_key = str(parsed.get("site_key") or "")
        if site_key == "youtube":
            direct_url = _resolve_youtube_first(q)
        elif site_key == "rutube":
            direct_url = _resolve_rutube_first(q)
        elif site_key == "pornhub":
            direct_url = _resolve_pornhub_first(q)
        elif domain and q and site_key not in ("google", "yandex"):
            direct_url = _resolve_duckduckgo_site_first(domain, q)

        if direct_url:
            return direct_url, True
        return search_url, False

    def execute(
        self,
        user_query: str,
        ai_fallback_fn: Optional[Callable[[str], Optional[Dict[str, str]]]] = None,
        open_browser: bool = True,
    ) -> Optional[Dict[str, Any]]:
        parsed = self.parse(user_query, ai_fallback_fn=ai_fallback_fn)
        if not parsed:
            return None

        target_url, is_direct = self.resolve_target_url(parsed)
        opened = False
        if open_browser:
            try:
                opened = bool(webbrowser.open(target_url))
            except Exception:
                opened = False
            if not opened and os.name == "nt":
                try:
                    os.startfile(target_url)  # type: ignore[attr-defined]
                    opened = True
                except Exception:
                    opened = False

        mode_note = "открыто 1-е найденное видео/страница" if is_direct else "открыта страница поиска на площадке"
        return {
            "ok": True,
            "site_key": parsed["site_key"],
            "site_label": parsed["site_label"],
            "domain": parsed["domain"],
            "search_query": parsed["search_query"],
            "url": target_url,
            "is_direct": is_direct,
            "used_ai": parsed["used_ai"],
            "opened": opened,
            "mode_note": mode_note,
        }


global_browser_media_launcher = BrowserMediaLauncher()
