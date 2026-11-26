"""Утилиты распознавания обращения «Ноира» (Wake Phrase) для голосового и текстового ввода."""

from __future__ import annotations

import difflib
import re
from typing import Optional, Sequence, Tuple

NOIRA_MODEL_ID = "noira_ru"

# Приветствия / слова-связки, которые допустимы строго перед обращением «Ноира»
_LEADING_FILLERS = {
    "эй",
    "слушай",
    "послушай",
    "привет",
    "здравствуй",
    "здравствуйте",
    "окей",
    "ок",
    "okay",
    "ok",
    "hey",
    "hi",
    "hello",
    "пожалуйста",
    "плиз",
    "ну",
    "ало",
    "алло",
}

# Устойчивые фонетические/транскрипционные варианты имени «Ноира» в STT (Google/Whisper/Vosk)
_EXACT_WAKE_TOKENS = {
    "ноира",
    "нойра",
    "наира",
    "найра",
    "нуира",
    "нуйра",
    "неира",
    "ноера",
    "ноеира",
    "ноиро",
    "нойро",
    "ноиру",
    "ноире",
    "ноирой",
    "ноир",
    "нойр",
    "нейра",
    "ноиралимай",
    "noira",
    "noyra",
    "nayra",
    "naira",
    "nuira",
    "noera",
    "nouira",
    "noiro",
    "noiralimai",
    "noyralimai",
}

# Частые двухсловные/искажённые склейки STT («но ира», «нора» только в позиции обращения)
_EDGE_WAKE_TOKENS = {
    "нора",
    "nora",
    "ноира",
    "нойра",
}

_TWO_WORD_WAKE_PAIRS = {
    ("но", "ира"),
    ("ну", "ира"),
    ("на", "ира"),
    ("но", "йра"),
    ("но", "ера"),
    ("но", "эйра"),
    ("ной", "ира"),
    ("най", "ра"),
    ("noe", "ира"),
    ("noi", "ира"),
    ("no", "ira"),
    ("ной", "рад"),
    ("noi", "рад"),
    ("neu", "рад"),
    ("ноира", "лимай"),
    ("нойра", "лимай"),
    ("noira", "limai"),
}

_NOISY_TWO_WORD_PAIRS = {
    ("ной", "рад"),
    ("noi", "рад"),
    ("neu", "рад"),
}


def is_noira_wake_model(model_name: Optional[str] = "") -> bool:
    norm = (model_name or "").strip().lower()
    return norm in {"", NOIRA_MODEL_ID, "noira", "ноира", "нойра", "ноиралимай", "noiralimai"}


def _norm_token(raw: str) -> str:
    return re.sub(r"^[^\wа-яё]+|[^\wа-яё]+$", "", (raw or "").lower().replace("ё", "е"))


def _is_wake_token(tok: str) -> bool:
    if not tok:
        return False
    if tok in _EXACT_WAKE_TOKENS or tok in _EDGE_WAKE_TOKENS:
        return True
    if len(tok) >= 4:
        for ref in ("ноира", "нойра", "noira"):
            if difflib.SequenceMatcher(None, tok, ref).ratio() >= 0.80:
                return True
    return False


def parse_wake_command(text: str) -> Tuple[bool, str]:
    """
    Проверяет, обращён ли запрос к «Ноира» (в начале фразы).
    Возвращает `(matched, remaining_command)`.

    Примеры:
    - "Ноира, запусти Spotify" -> (True, "запусти Spotify")
    - "Привет, Ноира закрой все окна" -> (True, "закрой все окна")
    - "Ноира" -> (True, "")
    - "Сегодня хорошая погода" -> (False, "Сегодня хорошая погода")
    """
    raw = (text or "").strip()
    if not raw:
        return False, ""

    # Выделяем слова с их позициями в исходной строке, чтобы сохранить оригинальный регистр команды
    matches = list(re.finditer(r"[0-9A-Za-zА-Яа-яЁё_-]+", raw))
    if not matches:
        return False, raw

    idx = 0
    while idx < len(matches) and _norm_token(matches[idx].group(0)) in _LEADING_FILLERS:
        idx += 1

    if idx >= len(matches):
        return False, raw

    first_tok = _norm_token(matches[idx].group(0))
    matched_end_char = -1

    # Проверяем двухсловное распознавание вроде «но ира» или «ноира лимай»
    if idx + 1 < len(matches):
        second_tok = _norm_token(matches[idx + 1].group(0))
        if (first_tok, second_tok) in _TWO_WORD_WAKE_PAIRS:
            matched_end_char = matches[idx + 1].end()

    if matched_end_char < 0 and _is_wake_token(first_tok):
        matched_end_char = matches[idx].end()

    if matched_end_char < 0:
        return False, raw

    rest = raw[matched_end_char:].lstrip(" ,;:.!?-—–\t\r\n")
    return True, rest


def _is_noisy_pair_match(text: str) -> bool:
    matches = list(re.finditer(r"[0-9A-Za-zА-Яа-яЁё_-]+", (text or "").strip()))
    idx = 0
    while idx < len(matches) and _norm_token(matches[idx].group(0)) in _LEADING_FILLERS:
        idx += 1
    if idx + 1 < len(matches):
        pair = (_norm_token(matches[idx].group(0)), _norm_token(matches[idx + 1].group(0)))
        return pair in _NOISY_TWO_WORD_PAIRS
    return False


def parse_wake_command_from_alternatives(candidates: Sequence[str]) -> Tuple[bool, str, str]:
    """
    Проверяет N-best альтернативы STT (например, Google Speech `show_all=True`).
    Возвращает `(matched, selected_transcript, remaining_command)`.
    Приоритет: чистый wake-токен с командой -> любой wake с командой -> чистый wake без команды -> любой wake.
    """
    clean = [str(c).strip() for c in (candidates or ()) if str(c or "").strip()]
    if not clean:
        return False, "", ""

    clean_with_cmd = None
    noisy_with_cmd = None
    clean_only = None
    noisy_only = None

    for cand in clean:
        matched, cmd = parse_wake_command(cand)
        if not matched:
            continue
        noisy = _is_noisy_pair_match(cand)
        if cmd:
            if not noisy and clean_with_cmd is None:
                clean_with_cmd = (cand, cmd)
            elif noisy and noisy_with_cmd is None:
                noisy_with_cmd = (cand, cmd)
        else:
            if not noisy and clean_only is None:
                clean_only = (cand, "")
            elif noisy and noisy_only is None:
                noisy_only = (cand, "")

    chosen = clean_with_cmd or noisy_with_cmd or clean_only or noisy_only
    if chosen is not None:
        return True, chosen[0], chosen[1]
    return False, clean[0], clean[0]


def strip_wake_prefix_for_ai(text: str) -> str:
    """
    Удаляет обращение «Ноира, ...» перед маршрутизацией команды в AssistantAICore.
    Если пользователь написал/сказал только «Ноира» без команды, возвращает исходный текст,
    чтобы ассистент ответил приветствием.
    """
    raw = (text or "").strip()
    matched, cmd = parse_wake_command(raw)
    if matched and cmd:
        return cmd
    return raw
