"""Natural-language NoiraMusic dialog/voice controller running safely on Qt main thread.

Smart priority rules:
- Explicit Discord references ("в дискорд", "discord", "дс") pass through untouched (returns None).
- Explicit Windows/PC system commands ("громкость системы", "выключи пк", "открой youtube") pass through.
- Short generic controls ("пауза", "дальше", "назад", "тише", "громче", "плей") target
  NoiraMusic when playback_status in ("playing", "paused", "loading") OR an explicit music keyword
  is present.
- Async searches/playlist fetches execute on daemon threads and deliver results back via
  queue.SimpleQueue + main-thread QTimer (safe for Python 3.14 + PySide6 6.12).
"""

from __future__ import annotations

import queue
import re
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QCoreApplication, QObject, QTimer

try:
    from yandex_music_service import TrackMeta
except Exception:  # pragma: no cover
    TrackMeta = Any  # type: ignore

_DISCORD_RE = re.compile(r"\b(дискорд\w*|discord|дс)\b", re.IGNORECASE)
_SYSTEM_EXCLUSIONS_RE = re.compile(
    r"(громкость\s+(систем|windows|виндовс|пк|комп)|выключи\s+(пк|комп|компьютер)|"
    r"перезагрузи|открой\s+(браузер|youtube|ютуб|стим|steam|телеграм|дискорд|блокнот|проводник|настройки|хром|chrome))",
    re.IGNORECASE,
)

_PLAY_QUERY_RE = re.compile(
    r"^(?:пожалуйста\s+)?(?:найди\s+и\s+)?(?:включи|поставь|сыграй|вруби|запусти|play)\s+(.+)$",
    re.IGNORECASE,
)
_STYLE_MIX_RE = re.compile(
    r"^(?:включи|поставь|запусти|сыграй)?\s*(?:что-нибудь\s+|что\s+то\s+)?(?:в\s+стиле|похожее\s+на|волна\s+по)\s+(.+)$",
    re.IGNORECASE,
)
_SEEK_ABS_RE = re.compile(
    r"(?:перемотай|перемести|мотай|seek)\s+(?:на\s+)?(?:(\d{1,2}):(\d{2})|(\d{1,4})\s*(?:сек|секунд\w*|s)?)",
    re.IGNORECASE,
)
_SEEK_REL_RE = re.compile(
    r"(?:(?:перемотай|мотай)\s+)?(вперед|вперёд|назад|\+|-)\s*(?:на\s+)?(\d{1,3})\s*(?:сек|секунд\w*|s)?",
    re.IGNORECASE,
)
_VOL_ABS_RE = re.compile(
    r"(?:громкость\s+(?:музыки|плеера|песни|трека|noiramusic|noira\s+music|mp3)\s+(?:на\s+)?|"
    r"(?:музык\w*|плеер\w*)\s+на\s+|(?:поставь|сделай)\s+(?:громкость\s+)?(?:музыки\s+|плеера\s+)?на\s+)(\d{1,3})\s*%?",
    re.IGNORECASE,
)

_NON_MUSIC_LAUNCH_RE = re.compile(
    r"^(?:игр[уы]|cs\s*2|cs2|dota\s*2|dota|valorant|minecraft|майнкрафт|браузер|хром|chrome|"
    r"телеграм|telegram|дискорд|discord|steam|стим|spotify|спотифай|obs|обс|калькулятор|"
    r"блокнот|проводник|папку|файл|сценарий|режим|ночной|игровой|рабочий|будильник|таймер|"
    r"свет|микрофон|озвучку|камеру|впн|vpn)\b",
    re.IGNORECASE,
)


def _fmt_mmss(ms: int) -> str:
    sec = max(0, int(ms) // 1000)
    return f"{sec // 60}:{sec % 60:02d}"


def _is_player_engaged(ctrl: Any) -> bool:
    if ctrl is None:
        return False
    return str(getattr(ctrl, "playback_status", "idle") or "idle").lower() in (
        "playing", "paused", "loading"
    )


def parse_noiramusic_intent(raw_text: str, *, player_active: bool = False) -> Optional[Tuple[str, Any]]:
    """Parse natural Russian/English query into (intent, payload) for NoiraMusic.

    Returns None when the query is NOT a NoiraMusic command (or targets Discord/system).
    """
    text = (raw_text or "").strip()
    if not text:
        return None
    low = text.lower().strip(" .,!?;:")
    if not low:
        return None

    # Never steal explicit Discord or OS/system commands
    if _DISCORD_RE.search(low) or _SYSTEM_EXCLUSIONS_RE.search(low):
        return None

    # Strip leading "ноира," address if passed straight through
    low_clean = re.sub(r"^(?:ноира|noira)[,:\s]+", "", low).strip()
    text_clean = re.sub(r"^(?:ноира|noira)[,:\s]+", "", text, flags=re.IGNORECASE).strip()
    if not low_clean:
        return None

    # 1. Now playing info
    if any(k in low_clean for k in (
        "что сейчас играет", "что играет", "какой трек", "какая песня",
        "кто поёт", "кто поет", "что за песня", "что за трек", "название трека",
        "now playing", "current track",
    )):
        return ("now_playing", None)

    # 2. Like / Dislike
    if any(k in low_clean for k in ("убери лайк", "сними лайк", "разлайк")):
        return ("unlike", None)
    if low_clean in ("лайк", "лайкни", "нравится") or any(k in low_clean for k in (
        "поставь лайк", "лайк треку", "мне нравится этот трек", "добавь в любимое",
        "добавь в мне нравится", "лайкни трек", "лайкни песню",
    )):
        return ("like", None)
    if low_clean in ("дизлайк", "не нравится") or any(k in low_clean for k in (
        "дизлайк треку", "не нравится трек", "не нравится эта песня", "убери это",
    )):
        return ("dislike", None)

    # 3. Modes: shuffle & repeat
    if any(k in low_clean for k in ("выключи перемешивание", "отключи перемешивание", "без перемешивания", "выключи шафл", "shuffle off")):
        return ("shuffle", False)
    if any(k in low_clean for k in ("перемешай", "включи перемешивание", "шафл", "shuffle")):
        return ("shuffle", True)

    if any(k in low_clean for k in ("без повтора", "выключи повтор", "отключи повтор", "repeat off")):
        return ("repeat", "off")
    if any(k in low_clean for k in ("повтор трека", "повторяй трек", "на репит", "на репите", "повтор песни", "repeat one")):
        return ("repeat", "one")
    if any(k in low_clean for k in ("повтор очереди", "повтор плейлиста", "включи повтор", "repeat all")):
        return ("repeat", "all")

    # 4. Seek (relative before absolute to catch "+30 сек" / "назад на 15 сек")
    m_rel = _SEEK_REL_RE.search(low_clean)
    if m_rel and (player_active or "перемотай" in low_clean or "мотай" in low_clean or low_clean.startswith(("+", "-"))):
        direction = m_rel.group(1)
        sec = int(m_rel.group(2))
        delta_ms = -sec * 1000 if direction in ("назад", "-") else sec * 1000
        return ("seek_rel", delta_ms)
    m_abs = _SEEK_ABS_RE.search(low_clean)
    if m_abs:
        if m_abs.group(1) is not None and m_abs.group(2) is not None:
            ms = (int(m_abs.group(1)) * 60 + int(m_abs.group(2))) * 1000
            return ("seek_abs", ms)
        if m_abs.group(3) is not None:
            return ("seek_abs", int(m_abs.group(3)) * 1000)

    # 5. Volume & Mute
    m_vol = _VOL_ABS_RE.search(low_clean)
    if m_vol:
        return ("volume", max(0, min(100, int(m_vol.group(1)))))

    if any(k in low_clean for k in ("включи звук музыки", "верни звук музыки", "размуть музыку", "unmute music")):
        return ("mute", False)
    if any(k in low_clean for k in ("выключи звук музыки", "замуть музыку", "музыку без звука", "mute music")):
        return ("mute", True)
    if any(k in low_clean for k in ("громче музыку", "музыку громче", "прибавь музыку", "сделай музыку громче")):
        return ("volume_rel", 15)
    if any(k in low_clean for k in ("тише музыку", "музыку тише", "убавь музыку", "сделай музыку тише")):
        return ("volume_rel", -15)
    if player_active:
        if low_clean in ("громче", "погромче", "прибавь звук", "сделай громче"):
            return ("volume_rel", 15)
        if low_clean in ("тише", "потише", "убавь звук", "сделай тише"):
            return ("volume_rel", -15)
        if low_clean in ("без звука", "замуть", "mute"):
            return ("mute", None)

    # 6. Wave & Artist mix
    if low_clean in ("моя волна", "мою волну", "волна") or any(k in low_clean for k in (
        "включи мою волну", "запусти мою волну", "поставь мою волну",
        "включи волну", "запусти волну", "включи noira music", "включи noiramusic",
        "запусти noira music", "запусти noiramusic", "включи ноира мьюзик", "запусти ноира мьюзик",
    )):
        return ("wave", None)

    m_style = _STYLE_MIX_RE.match(text_clean)
    if m_style:
        artist = m_style.group(1).strip(" .,!?;:")
        if artist:
            return ("artist_mix", artist)

    # 7. Built-in playlists
    if any(k in low_clean for k in ("включи любимое", "поставь любимое", "запусти любимое", "включи мне нравится", "лайкнутые треки")):
        return ("playlist_liked", None)
    if any(k in low_clean for k in ("плейлист дня", "сегодняшние треки", "что я слушал сегодня")):
        return ("playlist_daily", None)

    # 8. Transport controls (explicit music keywords always; short forms when player_active)
    if any(k in low_clean for k in ("пауза музыки", "пауза плеера", "останови музыку", "выключи музыку", "поставь музыку на паузу", "хватит играть", "стоп музыка", "останови плеер", "выключи плеер")):
        return ("pause", None)
    if any(k in low_clean for k in ("продолжи музыку", "включи обратно музыку", "возобнови музыку", "продолжи плеер", "включи плеер", "включи мой плеер", "запусти плеер")):
        return ("resume", None)
    if any(k in low_clean for k in ("следующий трек", "следующая песня", "след трек", "переключи трек", "переключи песню", "пропусти трек")):
        return ("next", None)
    if any(k in low_clean for k in ("предыдущий трек", "прошлый трек", "предыдущая песня", "трек назад", "включи сначала", "с начала трек")):
        return ("prev", None) if "с начала" not in low_clean else ("seek_abs", 0)

    if player_active:
        if low_clean in ("пауза", "стоп", "останови", "pause", "stop"):
            return ("pause", None)
        if low_clean in ("продолжи", "возобнови", "плей", "играй", "play", "resume"):
            return ("resume", None)
        if low_clean in ("дальше", "скип", "пропусти", "следующий", "next", "skip"):
            return ("next", None)
        if low_clean in ("назад", "предыдущий", "прошлый", "prev", "previous"):
            return ("prev", None)
        if low_clean in ("с начала", "заново"):
            return ("seek_abs", 0)

    # 9. Natural search & play: "включи <track / artist>"
    m_play = _PLAY_QUERY_RE.match(text_clean)
    if m_play:
        q = m_play.group(1).strip(" .,!?;:")
        q_low = q.lower()
        # Strip optional leading "песню / трек / музыку"
        q_clean = re.sub(r"^(?:песню|трек|музыку|композицию|артиста)\s+", "", q, flags=re.IGNORECASE).strip()
        if q_clean and not _NON_MUSIC_LAUNCH_RE.match(q_low):
            if q_low in ("музыку", "трек", "песню", "плей"):
                return ("resume", None) if player_active else ("wave", None)
            return ("search_play", q_clean)

    return None


class NoiraMusicDialogController(QObject):
    """Executes parsed NoiraMusic intents safely on the Qt main thread."""

    def __init__(
        self,
        ctrl_getter: Callable[[], Any],
        on_async_reply: Optional[Callable[[str, str], None]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._ctrl_getter = ctrl_getter
        self._on_async_reply = on_async_reply
        self._res_q: "queue.SimpleQueue[tuple[str, Any]]" = queue.SimpleQueue()
        self._timer: Optional[QTimer] = None
        if QCoreApplication.instance() is not None:
            self._timer = QTimer(self)
            self._timer.setInterval(30)
            self._timer.timeout.connect(self._drain_async)
            self._timer.start()

    def try_handle(self, raw_text: str) -> Optional[Tuple[bool, str]]:
        """Try to handle a dialog/voice query.

        Returns (True/False, reply_text) if handled, or None if not a NoiraMusic command.
        """
        ctrl = self._ctrl_getter()
        if ctrl is None:
            return None
        parsed = parse_noiramusic_intent(raw_text, player_active=_is_player_engaged(ctrl))
        if parsed is None:
            return None
        intent, payload = parsed

        if intent == "now_playing":
            meta = ctrl.current_track_meta() if hasattr(ctrl, "current_track_meta") else None
            st = str(getattr(ctrl, "playback_status", "idle") or "idle").lower()
            if meta is None or st == "idle":
                return True, "Сейчас в **NoiraMusic** ничего не играет."
            title = getattr(meta, "title", "Неизвестный трек")
            artist = getattr(meta, "artist_str", "") or ", ".join(getattr(meta, "artists", None) or [])
            pos = _fmt_mmss(getattr(ctrl, "_last_position_ms", 0) or 0)
            dur = _fmt_mmss(getattr(meta, "duration_ms", 0) or 0)
            st_lbl = "Играет" if st == "playing" else ("На паузе" if st == "paused" else st)
            line = f"🎵 **{title}**" + (f" — {artist}" if artist else "")
            return True, f"{line}\nСтатус: {st_lbl} · {pos} / {dur}"

        if intent == "pause":
            ok, msg = ctrl.pause()
            return ok, f"⏸ {msg}"

        if intent == "resume":
            if ctrl.current_track_meta() is None and not getattr(ctrl, "queue_tracks", None):
                ok, msg = ctrl.start_wave()
                return ok, f"✦ {msg}"
            ok, msg = ctrl.resume()
            return ok, f"▶ {msg}"

        if intent == "next":
            ok, msg = ctrl.next_track(auto_advance=False)
            return ok, f"⏭ {msg}"

        if intent == "prev":
            ok, msg = ctrl.prev_track()
            return ok, f"⏮ {msg}"

        if intent == "wave":
            ok, msg = ctrl.start_wave()
            return ok, f"✦ {msg}"

        if intent == "artist_mix":
            ok, msg = ctrl.start_artist_mix(str(payload))
            return ok, f"✦ {msg}"

        if intent == "like":
            ok, msg = ctrl.like_current_track()
            return ok, f"♥ {msg}"

        if intent == "unlike":
            meta = ctrl.current_track_meta()
            if meta is not None and bool(getattr(meta, "liked", False)):
                ok, msg = ctrl.toggle_like_current_track()
                return ok, f"♡ {msg}"
            return True, "У текущего трека и так нет лайка."

        if intent == "dislike":
            ok, msg = ctrl.dislike_and_skip_current_track()
            return ok, f"👎 {msg}"

        if intent == "shuffle":
            enabled = bool(payload)
            if hasattr(ctrl, "store") and hasattr(ctrl.store, "set_shuffle"):
                ctrl.store.set_shuffle(enabled)
            return True, ("Перемешивание очереди включено." if enabled else "Перемешивание очереди выключено.")

        if intent == "repeat":
            mode = str(payload)
            if hasattr(ctrl, "store") and hasattr(ctrl.store, "set_repeat_mode"):
                ctrl.store.set_repeat_mode(mode)
            labels = {"off": "выключен", "one": "текущего трека", "all": "всей очереди"}
            return True, f"Повтор {labels.get(mode, mode)}."

        if intent == "seek_abs":
            target_ms = max(0, int(payload))
            ctrl.seek_ms(target_ms)
            return True, f"Перемотала на {_fmt_mmss(target_ms)}."

        if intent == "seek_rel":
            cur_ms = int(getattr(ctrl, "_last_position_ms", 0) or 0)
            meta = ctrl.current_track_meta()
            dur_ms = int(getattr(meta, "duration_ms", 0) or 0) if meta is not None else 0
            target_ms = max(0, cur_ms + int(payload))
            if dur_ms > 0:
                target_ms = min(dur_ms, target_ms)
            ctrl.seek_ms(target_ms)
            return True, f"Перемотала на {_fmt_mmss(target_ms)}."

        if intent == "volume":
            val = ctrl.set_volume(int(payload))
            return True, f"Громкость NoiraMusic: **{val}%**."

        if intent == "volume_rel":
            cur = int(ctrl.store.get_volume()) if hasattr(ctrl, "store") and hasattr(ctrl.store, "get_volume") else 70
            val = ctrl.set_volume(max(0, min(100, cur + int(payload))))
            return True, f"Громкость NoiraMusic: **{val}%**."

        if intent == "mute":
            muted = ctrl.toggle_mute() if payload is None else ctrl.set_muted(bool(payload))
            return True, ("Звук NoiraMusic выключен." if muted else "Звук NoiraMusic включён.")

        if intent == "playlist_daily":
            return self._play_daily_playlist(ctrl)

        if intent == "playlist_liked":
            self._start_liked_fetch(ctrl)
            return True, "Загружаю плейлист «Мне нравится»..."

        if intent == "search_play":
            query = str(payload)
            self._start_search_play(ctrl, query)
            return True, f"Ищу «{query}» в NoiraMusic..."

        return None

    def _play_daily_playlist(self, ctrl: Any) -> Tuple[bool, str]:
        taste = getattr(ctrl, "taste_engine", None)
        raw_tracks = taste.get_daily_tracks() if taste is not None and hasattr(taste, "get_daily_tracks") else []
        if not raw_tracks:
            return False, "Плейлист дня пока пуст — сегодня ещё не было прослушанных треков."
        tracks = []
        for item in raw_tracks:
            if hasattr(item, "title"):
                tracks.append(item)
            elif isinstance(item, dict):
                try:
                    tracks.append(TrackMeta.from_dict(item) if hasattr(TrackMeta, "from_dict") else TrackMeta(**item))
                except Exception:
                    continue
        if not tracks:
            return False, "Не удалось загрузить треки из плейлиста дня."
        ok, _msg = ctrl.play_yandex_queue(tracks, start_index=0)
        return ok, f"Включаю «Плейлист дня» ({len(tracks)} треков): **{tracks[0].title}**."

    def _start_liked_fetch(self, ctrl: Any) -> None:
        ym = getattr(ctrl, "ym_service", None)
        if ym is None or not ym.has_token():
            self._emit_reply("Подключите аккаунт Яндекс.Музыки, чтобы включить «Мне нравится».", "NOIRA_MUSIC")
            return

        def _worker() -> None:
            try:
                ok, liked_tracks, _playlists, err = ym.fetch_collection()
                self._res_q.put(("liked", (ok, liked_tracks, err)))
            except Exception as exc:
                self._res_q.put(("liked", (False, [], str(exc))))

        threading.Thread(target=_worker, name="NoiraDialogLiked", daemon=True).start()

    def _start_search_play(self, ctrl: Any, query: str) -> None:
        ym = getattr(ctrl, "ym_service", None)
        store = getattr(ctrl, "store", None)

        def _worker() -> None:
            try:
                from music_search_service import _search_local_sync, _search_yandex_sync, _search_ytdlp_sync
                tracks, _artists = _search_yandex_sync(ym, query)
                if not tracks and store is not None:
                    tracks = _search_local_sync(store, query)
                if not tracks:
                    tracks = _search_ytdlp_sync(f"ytsearch5:{query}", "youtube", limit=5)
                self._res_q.put(("search", (query, tracks)))
            except Exception as exc:
                self._res_q.put(("search_err", (query, str(exc))))

        threading.Thread(target=_worker, name="NoiraDialogSearch", daemon=True).start()

    def _drain_async(self) -> None:
        ctrl = self._ctrl_getter()
        for _ in range(8):
            try:
                kind, data = self._res_q.get_nowait()
            except queue.Empty:
                break
            if ctrl is None:
                continue
            try:
                if kind == "liked":
                    ok, tracks, err = data
                    if ok and tracks:
                        ctrl.play_yandex_queue(tracks, start_index=0)
                        first = tracks[0]
                        self._emit_reply(f"♥ Включаю «Мне нравится» ({len(tracks)} треков): **{first.title}**.", "NOIRA_MUSIC")
                    else:
                        self._emit_reply(err or "В «Мне нравится» пока нет треков.", "NOIRA_MUSIC")
                elif kind == "search":
                    query, tracks = data
                    if tracks:
                        ctrl.play_yandex_queue(tracks, start_index=0)
                        first = tracks[0]
                        artist = getattr(first, "artist_str", "") or ", ".join(getattr(first, "artists", None) or [])
                        lbl = f"**{first.title}**" + (f" — {artist}" if artist else "")
                        self._emit_reply(f"🎵 Включаю: {lbl}", "NOIRA_MUSIC")
                    else:
                        self._emit_reply(f"Ничего не нашла по запросу «{query}».", "NOIRA_MUSIC")
                elif kind == "search_err":
                    query, err = data
                    self._emit_reply(f"Не удалось найти «{query}»: {err}", "NOIRA_MUSIC")
            except Exception:
                pass

    def _emit_reply(self, text: str, intent: str = "NOIRA_MUSIC") -> None:
        if callable(self._on_async_reply):
            self._on_async_reply(text, intent)

    def shutdown(self) -> None:
        if self._timer is not None:
            try:
                self._timer.stop()
            except Exception:
                pass
