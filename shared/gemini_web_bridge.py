"""
gemini_web_bridge.py - Мост NoiraLimai v4.1 к веб-интерфейсу Gemini (подписка Google AI Pro).

Работает через чистый системный Google Chrome (с fallback на Microsoft Edge) по CDP:
- Окно входа запускается как обычный системный Chrome БЕЗ флагов автоматизации
  (без --enable-automation), поэтому Google-авторизация загружается штатно;
- Для фоновых запросов используется постоянный keep-alive headless-Chrome процесс
  (--headless=new) с переиспользованием тёплой вкладки Gemini (пока открыта Ноира);
- Список аккаунтов подтягивается из профилей Google Chrome (Local State) + ручной вход;
- Сгенерированные изображения (Nano Banana / Imagen) сохраняются в <Root>/generated_images/.
"""

import atexit
import base64
import json
import logging.handlers
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("GeminiWebBridge")

GEMINI_APP_URL = "https://gemini.google.com/app"

_PROMPT_SELECTORS = (
    'div[role="textbox"][contenteditable="true"]',
    'rich-textarea div[contenteditable="true"]',
    'div.ql-editor[contenteditable="true"]',
    'textarea[aria-label]',
)

_SEND_BTN_SELECTORS = (
    'button[aria-label*="Send message" i]',
    'button[aria-label*="Send" i]',
    'button[aria-label*="Отправить" i]',
    'button.send-button',
)

_STOP_BTN_SELECTORS = (
    'button[aria-label*="Stop" i]',
    'button[aria-label*="Останов" i]',
    'button[aria-label*="Прекрат" i]',
    'button[mattooltip*="Stop" i]',
    '[aria-busy="true"]',
    'mat-spinner',
    'mat-progress-spinner',
)

_UI_CHROME_NOISE_LINES = {
    "ответ gemini",
    "gemini said",
    "изменить",
    "edit",
    "демонстрация готового результата",
    "showing the finished result",
    "создание изображения",
    "generating image",
}

_RESPONSE_BLOCK_SELECTORS = (
    "model-response message-content",
    "message-content .markdown",
    "message-content",
    ".model-response-text",
)


def _default_root_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def _sanitize_profile_key(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", (raw or "").strip().lower()).strip("._-")
    return cleaned[:64] or "custom"


def discover_chrome_profiles(local_state_path: Optional[Path] = None) -> List[Dict[str, str]]:
    """Читает список профилей и привязанных email из Google Chrome Local State (без секретов)."""
    if local_state_path is None:
        local_app = os.environ.get("LOCALAPPDATA", "")
        if not local_app:
            return []
        local_state_path = Path(local_app) / "Google" / "Chrome" / "User Data" / "Local State"

    if not local_state_path.exists():
        return []

    profiles: List[Dict[str, str]] = []
    try:
        data = json.loads(local_state_path.read_text(encoding="utf-8", errors="ignore"))
        info_cache = data.get("profile", {}).get("info_cache", {})
        if not isinstance(info_cache, dict):
            return []
        for prof_dir, meta in info_cache.items():
            if not isinstance(meta, dict):
                continue
            name = str(meta.get("name") or meta.get("shortcut_name") or prof_dir).strip()
            email = str(meta.get("user_name") or "").strip()
            if not email and not name:
                continue
            key_src = email or f"chrome_{prof_dir}"
            label = f"{name} ({email})" if email and email.lower() != name.lower() else (email or f"{name} [{prof_dir}]")
            profiles.append({
                "profile_dir": str(prof_dir),
                "name": name,
                "email": email,
                "label": label,
                "account_key": _sanitize_profile_key(key_src),
            })
    except Exception as exc:
        logger.debug(f"Не удалось прочитать Chrome Local State: {exc}")
    return profiles


def _find_browser_executables() -> List[Tuple[str, Path]]:
    """Возвращает установленные исполняемые файлы Chrome и Edge в порядке приоритета."""
    found: List[Tuple[str, Path]] = []
    seen = set()
    chrome_candidates = (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    )
    for p in chrome_candidates:
        if p.exists() and str(p).lower() not in seen:
            seen.add(str(p).lower())
            found.append(("chrome", p))
            break

    edge_candidates = (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    )
    for p in edge_candidates:
        if p.exists() and str(p).lower() not in seen:
            seen.add(str(p).lower())
            found.append(("msedge", p))
            break
    return found


def _detect_browser_channel() -> Optional[str]:
    """Выбирает установленный Chrome или Edge (совместимость и fallback)."""
    found = _find_browser_executables()
    return found[0][0] if found else None


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _is_cdp_endpoint_alive(port: int, timeout: float = 0.6) -> bool:
    if not port:
        return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as resp:
            return getattr(resp, "status", 200) == 200
    except Exception:
        return False


def _get_cdp_pages_count(port: int, timeout: float = 0.6) -> Optional[int]:
    if not port:
        return None
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
            if isinstance(payload, list):
                return sum(1 for item in payload if isinstance(item, dict) and item.get("type") == "page")
    except Exception:
        return None
    return 0


def _find_profile_browser_pids(profile_dir: Path) -> List[int]:
    """Находит PID процессов Chrome/Edge, запущенных с конкретной папкой --user-data-dir."""
    try:
        import psutil
    except Exception:
        return []

    target = os.path.normcase(os.path.abspath(str(profile_dir))).rstrip("\\/")
    if not target:
        return []

    main_pids: List[int] = []
    sub_pids: List[int] = []
    try:
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name not in ("chrome.exe", "msedge.exe", "chrome", "msedge"):
                    continue
                cmd = proc.info.get("cmdline") or []
                cmd_str = " ".join(str(x) for x in cmd)
                matched = False
                for arg in cmd:
                    s_arg = str(arg)
                    if s_arg.lower().startswith("--user-data-dir="):
                        val = s_arg.split("=", 1)[1].strip('"\' ')
                        if os.path.normcase(os.path.abspath(val)).rstrip("\\/") == target:
                            matched = True
                            break
                if not matched:
                    continue
                if "--type=" in cmd_str:
                    sub_pids.append(int(proc.info["pid"]))
                else:
                    main_pids.append(int(proc.info["pid"]))
            except Exception:
                continue
    except Exception:
        return []
    return main_pids + sub_pids


def _terminate_profile_browsers(profile_dir: Optional[Path]) -> None:
    """Корректно завершает все процессы Chrome/Edge (включая de-elevated), держащие указанный профиль."""
    if profile_dir is None:
        return
    try:
        import psutil
    except Exception:
        return

    pids = _find_profile_browser_pids(profile_dir)
    if not pids:
        return

    procs = []
    for pid in pids:
        try:
            p = psutil.Process(pid)
            p.terminate()
            procs.append(p)
        except Exception:
            continue
    if procs:
        try:
            _, alive = psutil.wait_procs(procs, timeout=2.5)
            for p in alive:
                try:
                    p.kill()
                except Exception:
                    pass
        except Exception:
            pass


def _wait_cdp_ready(
    port: int,
    timeout_sec: float = 12.0,
    proc: Optional[subprocess.Popen] = None,
    user_data_dir: Optional[Path] = None,
) -> bool:
    """Ждёт готовности CDP-порта, учитывая Windows de-elevation (когда исходный proc передаёт запуск child-процессу)."""
    started = time.monotonic()
    deadline = started + max(1.0, float(timeout_sec))
    while time.monotonic() < deadline:
        if _is_cdp_endpoint_alive(port, timeout=0.5):
            return True
        if proc is not None and proc.poll() is not None:
            # На Windows от имени Администратора Chrome/Edge перезапускает дочерний de-elevated процесс и выходит с кодом 0.
            if time.monotonic() - started >= 2.5:
                if user_data_dir is None or not _find_profile_browser_pids(user_data_dir):
                    return False
        time.sleep(0.2)
    return _is_cdp_endpoint_alive(port, timeout=0.5)


def _terminate_process(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
                try:
                    proc.wait(timeout=1.5)
                except Exception:
                    pass
    except Exception:
        pass


def is_playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except Exception:
        return False


class GeminiWebBridge:
    """Управляет изолированными профилями Google AI Pro (gemini.google.com) через Playwright."""

    def __init__(self, root_dir: Optional[Path] = None):
        self.root_dir = Path(root_dir) if root_dir else _default_root_dir()
        self.profiles_base_dir = self.root_dir / "browser_profiles"
        self.images_dir = self.root_dir / "generated_images"
        self.videos_dir = self.root_dir / "generated_videos"
        self.log_file: Path = self.root_dir / "Assistant" / "gemini_pro.log"
        self.account_key: str = "custom"
        self.account_email: str = ""
        self.profile_dir: Path = self.profiles_base_dir / "gemini_pro_custom"
        self._lock = threading.Lock()
        self._pending_new_chat = False
        self._bg_proc: Optional[subprocess.Popen] = None
        self._bg_port: int = 0
        self._bg_profile_dir: Optional[Path] = None
        self._bg_browser_name: str = ""

    def _log_pro(self, level: str, message: str, *, details: str = "", emit_ui: bool = False) -> None:
        """Пишет события Google AI Pro в системный лог, консоль Ноиры и Assistant/gemini_pro.log."""
        lvl = (level or "INFO").upper()
        full_msg = f"{message} | {details}" if details else message
        if lvl in ("ERROR", "CRITICAL"):
            logger.error(f"[GeminiPro] {full_msg}")
        elif lvl == "WARNING":
            logger.warning(f"[GeminiPro] {full_msg}")
        else:
            logger.info(f"[GeminiPro] {full_msg}")

        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            if self.log_file.exists() and self.log_file.stat().st_size > 2 * 1024 * 1024:
                bak = self.log_file.with_suffix(".log.1")
                if bak.exists():
                    bak.unlink()
                self.log_file.replace(bak)
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with open(self.log_file, "a", encoding="utf-8") as fp:
                fp.write(f"{ts} [{lvl}] {full_msg}\n")
        except Exception:
            pass

        if emit_ui:
            try:
                from shared.system_event_hub import emit_probe
                probe_status = "error" if lvl in ("ERROR", "CRITICAL") else ("warning" if lvl == "WARNING" else "info")
                emit_probe("Google AI Pro (Web)", probe_status, full_msg[:220], component="GeminiPro")
            except Exception:
                pass

    def set_account(self, account_key: str = "custom", email: str = "") -> Path:
        """Переключает активный изолированный профиль (без сброса текущего чата, если аккаунт тот же)."""
        safe_key = _sanitize_profile_key(account_key or email or "custom")
        new_dir = self.profiles_base_dir / f"gemini_pro_{safe_key}"
        account_changed = new_dir != self.profile_dir
        if self._bg_profile_dir is not None and new_dir != self._bg_profile_dir:
            with self._lock:
                self._stop_background_browser()
        self.account_key = safe_key
        self.account_email = (email or "").strip()
        self.profile_dir = new_dir
        if account_changed:
            self._pending_new_chat = True
        return self.profile_dir

    def _chat_state_file(self) -> Path:
        return self.profile_dir / "noira_last_chat.json"

    @staticmethod
    def _is_specific_chat_url(url: str) -> bool:
        raw = (url or "").strip()
        return bool(re.match(r"^https?://gemini\.google\.com/app/[A-Za-z0-9_-]{6,}", raw, re.IGNORECASE))

    def _load_saved_chat_url(self) -> str:
        try:
            fp = self._chat_state_file()
            if not fp.exists():
                return ""
            data = json.loads(fp.read_text(encoding="utf-8", errors="ignore"))
            url = str((data or {}).get("chat_url") or "").strip()
            return url if self._is_specific_chat_url(url) else ""
        except Exception:
            return ""

    def _save_chat_url(self, url: str) -> None:
        clean = (url or "").strip().split("?", 1)[0].split("#", 1)[0]
        if not self._is_specific_chat_url(clean):
            return
        try:
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self._chat_state_file().write_text(
                json.dumps({"chat_url": clean, "updated_at": datetime.now().isoformat()}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _clear_saved_chat_url(self) -> None:
        try:
            fp = self._chat_state_file()
            if fp.exists():
                fp.unlink()
        except Exception:
            pass

    def _is_bg_alive(self) -> bool:
        return (
            self._bg_port > 0
            and self._bg_profile_dir == self.profile_dir
            and _is_cdp_endpoint_alive(self._bg_port, timeout=0.6)
        )

    def _stop_background_browser(self) -> None:
        proc = self._bg_proc
        prof_dir = self._bg_profile_dir or self.profile_dir
        self._bg_proc = None
        self._bg_port = 0
        self._bg_profile_dir = None
        self._bg_browser_name = ""
        _terminate_process(proc)
        _terminate_profile_browsers(prof_dir)

    def shutdown(self) -> None:
        """Корректно завершает фоновый headless-браузер (вызывается при закрытии Ноиры)."""
        with self._lock:
            self._stop_background_browser()

    def mark_new_chat(self) -> None:
        self._pending_new_chat = True
        self._clear_saved_chat_url()

    def has_saved_profile(self) -> bool:
        if not self.profile_dir.exists():
            return False
        try:
            return any(self.profile_dir.iterdir())
        except Exception:
            return False

    def clear_session(self) -> Tuple[bool, str]:
        with self._lock:
            self._pending_new_chat = True
            self._stop_background_browser()
            try:
                if self.profile_dir.exists():
                    shutil.rmtree(self.profile_dir, ignore_errors=False)
                return True, f"Локальная сессия ({self.account_email or self.account_key}) очищена."
            except Exception as exc:
                return False, f"Не удалось очистить профиль браузера: {exc}"

    def _spawn_cdp_browser(
        self,
        user_data_dir: Path,
        headless: bool,
        start_url: str = "about:blank",
    ) -> Tuple[subprocess.Popen, int, str]:
        """Запускает чистый системный Chrome (с fallback на Edge) БЕЗ флагов автоматизации."""
        user_data_dir.mkdir(parents=True, exist_ok=True)
        _terminate_profile_browsers(user_data_dir)
        stale_port = user_data_dir / "DevToolsActivePort"
        if stale_port.exists():
            try:
                stale_port.unlink()
            except Exception:
                pass

        executables = _find_browser_executables()
        if not executables:
            raise RuntimeError("На компьютере не найден установленный Google Chrome или Microsoft Edge.")

        last_err = "CDP-порт браузера не отвечает."
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if headless else 0

        for b_name, exe_path in executables:
            port = _find_free_port()
            cmd = [
                str(exe_path),
                f"--user-data-dir={user_data_dir}",
                f"--remote-debugging-port={port}",
                "--no-first-run",
                "--no-default-browser-check",
            ]
            if headless:
                cmd.extend(["--headless=new", "--window-size=1280,860"])
            else:
                cmd.extend(["--new-window", "--window-size=1220,860"])
            cmd.append(start_url)

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
            except Exception as exc:
                last_err = f"{b_name}: {exc}"
                continue

            if _wait_cdp_ready(port, timeout_sec=12.0, proc=proc, user_data_dir=user_data_dir):
                self._log_pro(
                    "INFO",
                    f"Запущен чистый {b_name} CDP",
                    details=f"port={port}, headless={headless}, profile={user_data_dir.name}",
                )
                return proc, port, b_name

            _terminate_process(proc)
            _terminate_profile_browsers(user_data_dir)
            last_err = f"{b_name} не открыл CDP-порт {port} за 12 с."
            self._log_pro("WARNING", f"{b_name} не открыл CDP-порт", details=last_err)

        raise RuntimeError(last_err)

    def _ensure_bg_cdp_endpoint(self) -> Tuple[str, str]:
        if self._is_bg_alive():
            self._log_pro("INFO", f"Повторное использование фонового {self._bg_browser_name}", details=f"port={self._bg_port}")
            return f"http://127.0.0.1:{self._bg_port}", self._bg_browser_name
        self._stop_background_browser()
        proc, port, b_name = self._spawn_cdp_browser(self.profile_dir, headless=True, start_url="about:blank")
        self._bg_proc = proc
        self._bg_port = port
        self._bg_profile_dir = self.profile_dir
        self._bg_browser_name = b_name
        return f"http://127.0.0.1:{port}", b_name

    def _launch_context(self, pw: Any, headless: bool) -> Any:
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        channel = _detect_browser_channel()
        kwargs: Dict[str, Any] = {
            "user_data_dir": str(self.profile_dir),
            "headless": bool(headless),
            "viewport": {"width": 1280, "height": 860},
            "ignore_default_args": ["--enable-automation"],
        }
        if channel:
            kwargs["channel"] = channel
        try:
            return pw.chromium.launch_persistent_context(**kwargs)
        except Exception:
            if "channel" in kwargs:
                kwargs.pop("channel", None)
                return pw.chromium.launch_persistent_context(**kwargs)
            raise

    @staticmethod
    def _is_login_or_challenge_page(page: Any) -> bool:
        try:
            url = (page.url or "").lower()
            if any(tok in url for tok in ("accounts.google.com", "signin", "challenge", "servicelogin")):
                return True
            content = (page.content() or "")[:8000].lower()
            if "captcha" in content or "verify it's you" in content or "sign in to continue" in content:
                return True
        except Exception:
            pass
        return False

    @staticmethod
    def _inspect_signed_in_account(page: Any) -> Dict[str, Any]:
        """Определяет по DOM gemini.google.com, выполнен ли вход в аккаунт Google и есть ли Pro-бейдж."""
        info: Dict[str, Any] = {"signed_in": False, "email": "", "is_pro": False}
        try:
            res = page.evaluate(
                """() => {
                    const labels = [];
                    const els = document.querySelectorAll('a[aria-label], button[aria-label], img[aria-label]');
                    for (const el of els) {
                        const al = (el.getAttribute('aria-label') || '').trim();
                        if (al) labels.push(al);
                    }
                    const signInBtn = document.querySelector('a[href*="accounts.google.com/ServiceLogin"], a[aria-label*="Sign in" i], a[aria-label*="Войти" i]');
                    const avatars = Array.from(document.querySelectorAll('img[src*="googleusercontent.com/a/"], img[src*="lh3.googleusercontent.com/a"]'));
                    const hasRealAvatar = avatars.some(img => {
                        const s = (img.getAttribute('src') || '').toLowerCase();
                        return s && !s.includes('default-user');
                    });
                    const bodyText = (document.body ? document.body.innerText : '').slice(0, 4000);
                    return {
                        labels: labels,
                        hasSignInBtn: Boolean(signInBtn && (signInBtn.getClientRects().length > 0 || signInBtn.offsetParent !== null)),
                        hasAvatar: hasRealAvatar,
                        bodyHead: bodyText,
                    };
                }"""
            )
            if not isinstance(res, dict):
                return info

            labels = res.get("labels") or []
            detected_email = ""
            has_google_acct_btn = False
            for lbl in labels:
                low_lbl = lbl.lower()
                if "google" in low_lbl or "аккаунт" in low_lbl or "@" in lbl:
                    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", lbl)
                    if m:
                        detected_email = m.group(0)
                    if "аккаунт" in low_lbl or "google account" in low_lbl or m:
                        has_google_acct_btn = True

            has_signin = bool(res.get("hasSignInBtn", False))
            has_avatar = bool(res.get("hasAvatar", False))
            signed_in = (has_google_acct_btn or has_avatar or bool(detected_email)) and not has_signin

            head_low = str(res.get("bodyHead") or "").lower()
            is_pro = any(tok in head_low for tok in ("gemini advanced", "google ai pro", "\npro\n", " pro "))

            info["signed_in"] = signed_in
            info["email"] = detected_email
            info["is_pro"] = is_pro
        except Exception:
            pass
        return info

    @staticmethod
    def _find_prompt_box(page: Any) -> Any:
        for sel in _PROMPT_SELECTORS:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    return loc
            except Exception:
                continue
        return None

    @staticmethod
    def _clean_response_text(raw: str) -> str:
        """Убирает служебные кнопки и таймкоды плеера Gemini (например, 'Ответ Gemini', 'Изменить', '0:00 / 0:10')."""
        if not raw:
            return ""
        kept: List[str] = []
        for line in raw.splitlines():
            s = line.strip()
            if s.lower() in _UI_CHROME_NOISE_LINES:
                continue
            if re.match(r"^\d+:\d{2}\s*/\s*\d+:\d{2}$", s):
                continue
            kept.append(line)
        return "\n".join(kept).strip()

    @classmethod
    def _extract_response_blocks(cls, page: Any) -> List[str]:
        for sel in _RESPONSE_BLOCK_SELECTORS:
            try:
                locs = page.locator(sel)
                cnt = locs.count()
                if cnt > 0:
                    texts = []
                    for i in range(cnt):
                        raw_txt = (locs.nth(i).inner_text() or "").strip()
                        cleaned = cls._clean_response_text(raw_txt)
                        if cleaned:
                            texts.append(cleaned)
                    if texts:
                        return texts
            except Exception:
                continue
        return []

    @staticmethod
    def _is_generating(page: Any) -> bool:
        for sel in _STOP_BTN_SELECTORS:
            try:
                loc = page.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    return True
            except Exception:
                continue
        return False

    def _collect_large_images_meta(self, page: Any) -> List[Dict[str, Any]]:
        try:
            data = page.evaluate(
                """() => {
                    const imgs = Array.from(document.querySelectorAll('model-response img, response-container img, main img'));
                    return imgs.map((el, idx) => {
                        const rect = el.getBoundingClientRect();
                        const cls = (el.className || '').toLowerCase();
                        return {
                            idx: idx,
                            src: el.currentSrc || el.src || '',
                            w: el.naturalWidth || 0,
                            h: el.naturalHeight || 0,
                            complete: Boolean(el.complete),
                            alt: el.alt || '',
                            cls: cls
                        };
                    }).filter(it => {
                        if (!it.src || !it.complete || it.w < 160 || it.h < 160) return false;
                        const s = it.src.toLowerCase();
                        if (s.includes('gemini_sparkle') || s.includes('googleusercontent.com/a/') || s.includes('ssl.gstatic.com/')) return false;
                        if (it.cls.includes('sparkle-image') || it.cls.includes('mavatar-image') || it.cls.includes('user-icon')) return false;
                        return true;
                    });
                }"""
            )
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_generated_image(self, page: Any, meta: Dict[str, Any]) -> Optional[str]:
        self.images_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        out_path = self.images_dir / f"gemini_{ts}.png"
        src = str(meta.get("src") or "")
        idx = int(meta.get("idx", 0))

        if src.startswith("data:image/"):
            try:
                _, b64_part = src.split(",", 1)
                raw = base64.b64decode(b64_part)
                out_path.write_bytes(raw)
                self._log_pro("INFO", "Картинка сохранена (data URI)", details=f"{out_path.name} ({len(raw)} байт)")
                return str(out_path)
            except Exception as exc:
                self._log_pro("WARNING", "Ошибка декодирования data:image", details=str(exc))

        # 1. Надёжный экспорт прямо из декодированного DOM <img> через offscreen <canvas> (работает даже для blob: URL!)
        try:
            canvas_b64 = page.evaluate(
                """({idx, expectedSrc}) => {
                    try {
                        const imgs = Array.from(document.querySelectorAll('model-response img, response-container img, main img'));
                        let el = imgs[idx] || null;
                        if ((!el || (expectedSrc && (el.currentSrc || el.src) !== expectedSrc)) && expectedSrc) {
                            el = imgs.find(it => (it.currentSrc || it.src) === expectedSrc) || el;
                        }
                        if (!el || !el.complete || !el.naturalWidth || !el.naturalHeight) return null;
                        const canvas = document.createElement('canvas');
                        canvas.width = el.naturalWidth;
                        canvas.height = el.naturalHeight;
                        const ctx = canvas.getContext('2d');
                        if (!ctx) return null;
                        ctx.drawImage(el, 0, 0);
                        return canvas.toDataURL('image/png');
                    } catch (e) {
                        return null;
                    }
                }""",
                {"idx": idx, "expectedSrc": src},
            )
            if isinstance(canvas_b64, str) and "," in canvas_b64:
                _, b64_part = canvas_b64.split(",", 1)
                raw = base64.b64decode(b64_part)
                if len(raw) > 512:
                    out_path.write_bytes(raw)
                    self._log_pro(
                        "INFO",
                        "Картинка сохранена через canvas",
                        details=f"{out_path.name} ({meta.get('w')}x{meta.get('h')}, {len(raw)} байт)",
                    )
                    return str(out_path)
        except Exception as exc:
            self._log_pro("WARNING", "Canvas-экспорт картинки не удался", details=str(exc))

        # 2. Резерв через fetch(src) внутри страницы
        if src:
            try:
                b64_str = page.evaluate(
                    """async (url) => {
                        try {
                            const r = await fetch(url);
                            if (!r.ok) return null;
                            const blob = await r.blob();
                            return await new Promise((resolve) => {
                                const reader = new FileReader();
                                reader.onloadend = () => resolve(reader.result);
                                reader.onerror = () => resolve(null);
                                reader.readAsDataURL(blob);
                            });
                        } catch (e) {
                            return null;
                        }
                    }""",
                    src,
                )
                if isinstance(b64_str, str) and "," in b64_str:
                    _, b64_part = b64_str.split(",", 1)
                    raw = base64.b64decode(b64_part)
                    if len(raw) > 512:
                        out_path.write_bytes(raw)
                        self._log_pro("INFO", "Картинка сохранена через fetch", details=f"{out_path.name} ({len(raw)} байт)")
                        return str(out_path)
            except Exception as exc:
                self._log_pro("WARNING", "Fetch-экспорт картинки не удался", details=str(exc))

        # 3. Финальный резерв: скриншот элемента без ожидания анимаций
        try:
            loc = page.locator("model-response img, response-container img, main img").nth(idx)
            if loc.count() > 0:
                loc.screenshot(path=str(out_path), animations="disabled", timeout=10000)
                if out_path.exists() and out_path.stat().st_size > 512:
                    sz = out_path.stat().st_size
                    self._log_pro("INFO", "Картинка сохранена через screenshot элемента", details=f"{out_path.name} ({sz} байт)")
                    return str(out_path)
        except Exception as exc:
            self._log_pro("WARNING", "Screenshot элемента не удался", details=str(exc))
        return None

    def _collect_videos_meta(self, page: Any) -> List[Dict[str, Any]]:
        try:
            data = page.evaluate(
                """() => {
                    const vids = Array.from(document.querySelectorAll('model-response video, response-container video, video-player video, main video'));
                    return vids.map((el, idx) => {
                        let src = el.currentSrc || el.src || '';
                        if (!src) {
                            const s = el.querySelector('source[src]');
                            if (s) src = s.src || '';
                        }
                        return {
                            idx: idx,
                            src: src,
                            w: Number(el.videoWidth || 0) || 0,
                            h: Number(el.videoHeight || 0) || 0,
                            duration: Number(el.duration || 0) || 0,
                            readyState: Number(el.readyState || 0) || 0
                        };
                    }).filter(it => Boolean(it.src) && (it.src.startsWith('http') || it.src.startsWith('blob:') || it.src.startsWith('data:')));
                }"""
            )
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _extract_video_poster(self, page: Any, idx: int, out_video_path: Path) -> None:
        """Сохраняет первый кадр видео как *_poster.png для мгновенного превью в карточке чата."""
        try:
            b64_uri = page.evaluate(
                """(idx) => {
                    try {
                        const vids = Array.from(document.querySelectorAll('model-response video, response-container video, video-player video, main video'));
                        const v = vids[idx];
                        if (!v || !v.videoWidth || !v.videoHeight) return null;
                        const c = document.createElement('canvas');
                        c.width = v.videoWidth;
                        c.height = v.videoHeight;
                        const ctx = c.getContext('2d');
                        if (!ctx) return null;
                        ctx.drawImage(v, 0, 0);
                        return c.toDataURL('image/png');
                    } catch (e) {
                        return null;
                    }
                }""",
                idx,
            )
            if isinstance(b64_uri, str) and "," in b64_uri:
                _, b64_part = b64_uri.split(",", 1)
                raw = base64.b64decode(b64_part)
                if len(raw) > 512:
                    poster_path = out_video_path.with_name(f"{out_video_path.stem}_poster.png")
                    poster_path.write_bytes(raw)
        except Exception:
            pass

    def _save_generated_video(self, page: Any, ctx: Any, meta: Dict[str, Any]) -> Optional[str]:
        self.videos_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        out_path = self.videos_dir / f"gemini_{ts}.mp4"
        src = str(meta.get("src") or "")
        idx = int(meta.get("idx", 0))

        # 1. Прямая загрузка MP4 через авторизованный BrowserContext request (с cookies Google)
        if src.startswith("http") and ctx is not None and hasattr(ctx, "request"):
            try:
                resp = ctx.request.get(src, timeout=60000)
                if resp.ok:
                    raw = resp.body()
                    if len(raw) > 4096:
                        out_path.write_bytes(raw)
                        self._extract_video_poster(page, idx, out_path)
                        self._log_pro(
                            "INFO",
                            "Видео сохранено (ctx.request)",
                            details=f"{out_path.name} ({meta.get('w')}x{meta.get('h')}, {len(raw)} байт)",
                        )
                        return str(out_path)
            except Exception as exc:
                self._log_pro("WARNING", "Скачивание видео через ctx.request не удалось", details=str(exc))

        # 2. Резерв через fetch(src, {credentials: 'include'}) из DOM страницы (для blob: или CORS)
        if src:
            try:
                b64_str = page.evaluate(
                    """async (url) => {
                        try {
                            const r = await fetch(url, { credentials: 'include' });
                            if (!r.ok) return null;
                            const blob = await r.blob();
                            return await new Promise((resolve) => {
                                const reader = new FileReader();
                                reader.onloadend = () => resolve(reader.result);
                                reader.onerror = () => resolve(null);
                                reader.readAsDataURL(blob);
                            });
                        } catch (e) {
                            return null;
                        }
                    }""",
                    src,
                )
                if isinstance(b64_str, str) and "," in b64_str:
                    _, b64_part = b64_str.split(",", 1)
                    raw = base64.b64decode(b64_part)
                    if len(raw) > 4096:
                        out_path.write_bytes(raw)
                        self._extract_video_poster(page, idx, out_path)
                        self._log_pro("INFO", "Видео сохранено через fetch", details=f"{out_path.name} ({len(raw)} байт)")
                        return str(out_path)
            except Exception as exc:
                self._log_pro("WARNING", "Fetch-загрузка видео не удалась", details=str(exc))

        # 3. Финальный резерв: клик по кнопке «Скачать видео» в UI Gemini
        for sel in (
            'button[aria-label*="Скачать видео" i]',
            'button[aria-label*="Download video" i]',
        ):
            try:
                btn = page.locator(sel).last
                if btn.count() > 0 and btn.is_visible():
                    with page.expect_download(timeout=25000) as dl_info:
                        btn.click(timeout=5000)
                    dl = dl_info.value
                    dl.save_as(str(out_path))
                    if out_path.exists() and out_path.stat().st_size > 4096:
                        self._extract_video_poster(page, idx, out_path)
                        self._log_pro(
                            "INFO",
                            "Видео сохранено через кнопку скачивания",
                            details=f"{out_path.name} ({out_path.stat().st_size} байт)",
                        )
                        return str(out_path)
            except Exception as exc:
                self._log_pro("WARNING", "Скачивание по кнопке UI видео не удалось", details=str(exc))
        return None

    @staticmethod
    def _pick_page(ctx: Any) -> Any:
        pages = [p for p in (getattr(ctx, "pages", None) or []) if not p.is_closed()]
        for p in pages:
            try:
                if "gemini.google.com" in (p.url or "").lower():
                    return p
            except Exception:
                continue
        if pages:
            return pages[0]
        return ctx.new_page()

    @staticmethod
    def _dismiss_transient_overlays(page: Any) -> None:
        """Закрывает только безопасные всплывающие баннеры Gemini (не трогает логин/челлендж)."""
        dismiss_selectors = (
            'button:has-text("Got it")',
            'button:has-text("Понятно")',
            'button:has-text("No thanks")',
            'button:has-text("Нет, спасибо")',
            'button:has-text("Skip")',
            'button:has-text("Пропустить")',
            'button[aria-label="Close"]',
            'button[aria-label="Закрыть"]',
        )
        for sel in dismiss_selectors:
            try:
                btn = page.locator(sel).first
                if btn.count() > 0 and btn.is_visible():
                    btn.click(timeout=1500)
                    time.sleep(0.25)
                    return
            except Exception:
                continue

    def _fill_and_submit_prompt(self, page: Any, prompt_text: str) -> bool:
        box = self._find_prompt_box(page)
        if box is None:
            return False

        try:
            box.click(timeout=6000)
        except Exception:
            self._dismiss_transient_overlays(page)
            box = self._find_prompt_box(page)
            if box is None:
                return False
            try:
                box.click(timeout=4000, force=True)
            except Exception:
                try:
                    box.evaluate("el => el.focus()")
                except Exception:
                    return False

        filled = False
        if "\n" not in prompt_text:
            try:
                box.fill(prompt_text, timeout=6000)
                filled = bool((box.inner_text() or "").strip())
            except Exception:
                filled = False

        if not filled:
            try:
                box.press("Control+A", timeout=2000)
                box.press("Backspace", timeout=2000)
            except Exception:
                pass
            try:
                page.keyboard.insert_text(prompt_text)
                filled = bool((box.inner_text() or "").strip())
            except Exception:
                return False

        time.sleep(0.45)
        submit_deadline = time.monotonic() + 3.0
        while time.monotonic() < submit_deadline:
            for sel in _SEND_BTN_SELECTORS:
                try:
                    send_btn = page.locator(sel).first
                    if send_btn.count() > 0 and send_btn.is_visible() and send_btn.is_enabled():
                        send_btn.click(timeout=3000)
                        time.sleep(0.6)
                        try:
                            if not (box.inner_text() or "").strip():
                                return True
                        except Exception:
                            return True
                except Exception:
                    continue
            time.sleep(0.25)

        try:
            box.press("Enter", timeout=3000)
            time.sleep(0.5)
            try:
                if (box.inner_text() or "").strip():
                    box.press("Control+Enter", timeout=2000)
                    time.sleep(0.5)
            except Exception:
                pass
            return True
        except Exception:
            page.keyboard.press("Enter")
            return True

    def open_login_window(
        self,
        email: str = "",
        confirm_event: Optional[threading.Event] = None,
        timeout_sec: int = 300,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Открывает чистое окно системного Chrome/Edge БЕЗ флагов автоматизации для входа в Google-аккаунт
        и НЕ закрывает его само, пока пользователь не нажмёт «Подтвердить вход» или не закроет браузер.
        """
        if not is_playwright_available():
            return False, "Не установлен пакет playwright (выполните: pip install playwright).", {}

        target_email = (email or self.account_email or "").strip()
        cont = urllib.parse.quote(GEMINI_APP_URL, safe="")
        if target_email:
            login_url = f"https://accounts.google.com/ServiceLogin?continue={cont}&Email={urllib.parse.quote(target_email, safe='')}"
        else:
            login_url = f"https://accounts.google.com/AccountChooser?continue={cont}"

        with self._lock:
            from playwright.sync_api import sync_playwright

            self._stop_background_browser()
            use_cdp = bool(_find_browser_executables())
            live_info: Dict[str, Any] = {"signed_in": False, "email": target_email, "is_pro": False}
            user_closed = False

            if use_cdp:
                proc: Optional[subprocess.Popen] = None
                port = 0
                try:
                    proc, port, _ = self._spawn_cdp_browser(self.profile_dir, headless=False, start_url=login_url)
                    empty_pages_ticks = 0
                    dead_cdp_ticks = 0
                    deadline = time.monotonic() + max(45, int(timeout_sec))
                    while time.monotonic() < deadline:
                        pages_cnt = _get_cdp_pages_count(port)
                        if pages_cnt is None:
                            dead_cdp_ticks += 1
                            if dead_cdp_ticks >= 3:
                                user_closed = True
                                break
                        elif pages_cnt == 0:
                            dead_cdp_ticks = 0
                            empty_pages_ticks += 1
                            if empty_pages_ticks >= 2:
                                user_closed = True
                                break
                        else:
                            dead_cdp_ticks = 0
                            empty_pages_ticks = 0
                        if confirm_event is not None and confirm_event.is_set():
                            break
                        time.sleep(0.35)

                    if not user_closed and _is_cdp_endpoint_alive(port, timeout=1.0):
                        with sync_playwright() as pw:
                            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                            try:
                                ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                                page = self._pick_page(ctx)
                                if "gemini.google.com" not in (page.url or "").lower():
                                    try:
                                        page.goto(GEMINI_APP_URL, wait_until="domcontentloaded", timeout=25000)
                                    except Exception:
                                        pass
                                for _ in range(10):
                                    if self._is_login_or_challenge_page(page):
                                        break
                                    live_info = self._inspect_signed_in_account(page)
                                    if live_info.get("signed_in"):
                                        break
                                    time.sleep(0.45)
                            finally:
                                try:
                                    browser.close()
                                except Exception:
                                    pass
                except Exception as exc:
                    return False, f"Ошибка запуска браузера для входа: {exc}", {}
                finally:
                    _terminate_process(proc)
                    _terminate_profile_browsers(self.profile_dir)

                if user_closed:
                    st, msg, chk_info = self._check_session_status_locked()
                    return st == "ready", msg, chk_info

                if live_info.get("signed_in"):
                    try:
                        self._ensure_bg_cdp_endpoint()
                    except Exception:
                        pass
                    acc_lbl = live_info.get("email") or target_email or "аккаунт Google"
                    pro_note = " (обнаружен Pro/Advanced)" if live_info.get("is_pro") else ""
                    return True, f"Аккаунт {acc_lbl} успешно привязан{pro_note}!", live_info

                return False, "Вход в Google-аккаунт не подтверждён (гостевая страница или незавершённая авторизация). Попробуйте ещё раз.", live_info

            # Fallback только если в системе нет ни Chrome, ни Edge
            try:
                with sync_playwright() as pw:
                    ctx = self._launch_context(pw, headless=False)
                    try:
                        page = self._pick_page(ctx)
                        page.goto(login_url, wait_until="domcontentloaded", timeout=30000)
                        deadline = time.monotonic() + max(45, int(timeout_sec))
                        while time.monotonic() < deadline:
                            if len(ctx.pages) == 0 or page.is_closed():
                                user_closed = True
                                break
                            if confirm_event is not None and confirm_event.is_set():
                                break
                            time.sleep(0.35)
                        if not user_closed and not page.is_closed():
                            if "gemini.google.com" not in (page.url or "").lower():
                                page.goto(GEMINI_APP_URL, wait_until="domcontentloaded", timeout=20000)
                                page.wait_for_timeout(1500)
                            if not self._is_login_or_challenge_page(page):
                                live_info = self._inspect_signed_in_account(page)
                    finally:
                        try:
                            ctx.close()
                        except Exception:
                            pass
                    if user_closed:
                        st, msg, chk_info = self._check_session_status_locked()
                        return st == "ready", msg, chk_info
                    if live_info.get("signed_in"):
                        acc_lbl = live_info.get("email") or target_email or "аккаунт Google"
                        pro_note = " (обнаружен Pro/Advanced)" if live_info.get("is_pro") else ""
                        return True, f"Аккаунт {acc_lbl} успешно привязан{pro_note}!", live_info
                    return False, "Вход в Google-аккаунт не подтверждён (гостевая страница или незавершённая авторизация). Попробуйте ещё раз.", live_info
            except Exception as exc:
                return False, f"Ошибка запуска браузера для входа: {exc}", {}

    def _check_session_status_locked(self) -> Tuple[str, str, Dict[str, Any]]:
        from playwright.sync_api import sync_playwright

        use_cdp = bool(_find_browser_executables())
        try:
            with sync_playwright() as pw:
                browser = None
                ctx = None
                try:
                    if use_cdp:
                        endpoint, _ = self._ensure_bg_cdp_endpoint()
                        browser = pw.chromium.connect_over_cdp(endpoint)
                        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                    else:
                        ctx = self._launch_context(pw, headless=True)

                    page = self._pick_page(ctx)
                    cur_url = (page.url or "").lower()
                    if "gemini.google.com" not in cur_url:
                        target_url = self._load_saved_chat_url() or GEMINI_APP_URL
                        page.goto(target_url, wait_until="domcontentloaded", timeout=25000)
                    info: Dict[str, Any] = {"signed_in": False, "email": "", "is_pro": False}
                    for _ in range(12):
                        if self._is_login_or_challenge_page(page):
                            return "login_required", "Требуется вход или подтверждение в браузере (Интеграции → Google AI Pro).", {}
                        info = self._inspect_signed_in_account(page)
                        if info.get("signed_in"):
                            break
                        time.sleep(0.45)

                    if info.get("signed_in"):
                        acc = info.get("email") or self.account_email or "Google"
                        pro_txt = " • Pro" if info.get("is_pro") else ""
                        return "ready", f"Сессия активна ({acc}{pro_txt}).", info
                    return "login_required", "Браузер открыт без авторизованного Google-аккаунта (гость). Привяжите нужный аккаунт.", info
                finally:
                    if browser is not None:
                        try:
                            browser.close()
                        except Exception:
                            pass
                    elif ctx is not None:
                        try:
                            ctx.close()
                        except Exception:
                            pass
        except Exception as exc:
            self._stop_background_browser()
            return "error", f"Ошибка проверки сессии Gemini Web: {exc}", {}

    def check_session_status_detailed(self) -> Tuple[str, str, Dict[str, Any]]:
        """Проверяет сохранённую веб-сессию Gemini Pro и определяет email / статус входа."""
        if not is_playwright_available():
            return "missing_playwright", "Пакет playwright не установлен.", {}
        if not self.has_saved_profile():
            return "not_linked", "Выбранный профиль Google ещё не привязан во вкладке «Интеграции».", {}

        with self._lock:
            return self._check_session_status_locked()

    def check_session_status(self) -> Tuple[str, str]:
        st, msg, _ = self.check_session_status_detailed()
        return st, msg

    def _send_prompt_once_locked(
        self,
        clean_prompt: str,
        *,
        use_new_chat: bool,
        headless: bool,
        timeout_sec: int,
    ) -> Dict[str, Any]:
        from playwright.sync_api import sync_playwright

        use_cdp = bool(_find_browser_executables())
        temp_proc: Optional[subprocess.Popen] = None
        browser = None
        ctx = None

        try:
            with sync_playwright() as pw:
                try:
                    if use_cdp:
                        if headless:
                            endpoint, _ = self._ensure_bg_cdp_endpoint()
                        else:
                            self._stop_background_browser()
                            temp_proc, port, _ = self._spawn_cdp_browser(self.profile_dir, headless=False, start_url="about:blank")
                            endpoint = f"http://127.0.0.1:{port}"
                        browser = pw.chromium.connect_over_cdp(endpoint)
                        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                    else:
                        ctx = self._launch_context(pw, headless=headless)

                    page = self._pick_page(ctx)
                    cur_url = (page.url or "").strip()
                    saved_chat_url = self._load_saved_chat_url()
                    if use_new_chat:
                        self._clear_saved_chat_url()
                        self._log_pro("INFO", "Открытие нового чата Gemini Web", details=f"prev_url={cur_url or 'about:blank'}")
                        page.goto(GEMINI_APP_URL, wait_until="domcontentloaded", timeout=30000)
                        self._pending_new_chat = False
                    elif saved_chat_url and (not self._is_specific_chat_url(cur_url) or saved_chat_url.lower() not in cur_url.lower()):
                        self._log_pro("INFO", "Восстановление сохранённого чата Gemini Web", details=f"chat_url={saved_chat_url}")
                        page.goto(saved_chat_url, wait_until="domcontentloaded", timeout=30000)
                    elif "gemini.google.com" not in cur_url.lower():
                        self._log_pro("INFO", "Открытие стартового чата Gemini Web", details=f"prev_url={cur_url or 'about:blank'}")
                        page.goto(GEMINI_APP_URL, wait_until="domcontentloaded", timeout=30000)
                    else:
                        self._log_pro("INFO", "Продолжение текущего чата Gemini Web", details=f"url={cur_url}")

                    box = None
                    for tick in range(24):
                        if self._is_login_or_challenge_page(page):
                            self._log_pro("WARNING", "Требуется авторизация Google при отправке запроса", details=f"url={page.url}", emit_ui=True)
                            return {
                                "ok": False,
                                "status": "login_required",
                                "error": "Требуется вход или подтверждение Google. Откройте «Интеграции» → «Привязать Google-аккаунт».",
                                "text": "",
                                "media_path": None,
                            }
                        box = self._find_prompt_box(page)
                        if box is not None:
                            break
                        if tick in (4, 10):
                            self._dismiss_transient_overlays(page)
                        time.sleep(0.5)

                    if box is None and saved_chat_url and not use_new_chat:
                        self._log_pro("WARNING", "Сохранённый чат недоступен, открываю новый чат", details=f"url={page.url}")
                        self._clear_saved_chat_url()
                        page.goto(GEMINI_APP_URL, wait_until="domcontentloaded", timeout=25000)
                        for _ in range(16):
                            if self._is_login_or_challenge_page(page):
                                break
                            box = self._find_prompt_box(page)
                            if box is not None:
                                break
                            time.sleep(0.5)

                    if box is None:
                        self._log_pro("WARNING", "Поле ввода Gemini не найдено", details=f"url={page.url}", emit_ui=True)
                        return {
                            "ok": False,
                            "status": "login_required",
                            "error": "Поле ввода Gemini не найдено. Проверьте привязку аккаунта в разделе «Интеграции».",
                            "text": "",
                            "media_path": None,
                        }

                    prev_blocks = self._extract_response_blocks(page)
                    prev_count = len(prev_blocks)
                    prev_last = prev_blocks[-1] if prev_blocks else ""
                    prev_imgs = {m["src"] for m in self._collect_large_images_meta(page) if m.get("src")}
                    prev_vids = {m["src"] for m in self._collect_videos_meta(page) if m.get("src")}

                    if not self._fill_and_submit_prompt(page, clean_prompt):
                        self._log_pro("ERROR", "Не удалось ввести или отправить промпт в Gemini Web", details=f"url={page.url}", emit_ui=True)
                        return {
                            "ok": False,
                            "status": "error",
                            "error": "Не удалось активировать поле ввода Gemini. Попробуйте перепривязать аккаунт или начать новый чат.",
                            "text": "",
                            "media_path": None,
                        }

                    self._log_pro(
                        "INFO",
                        "Промпт отправлен в Gemini Web",
                        details=f"chars={len(clean_prompt)}, prev_blocks={prev_count}, prev_imgs={len(prev_imgs)}, prev_vids={len(prev_vids)}",
                    )

                    deadline = time.monotonic() + max(20, int(timeout_sec))
                    latest_text = ""
                    saved_media: Optional[str] = None
                    media_kind: Optional[str] = None
                    stable_ticks = 0
                    text_unchanged_ticks = 0
                    last_seen_snapshot = ""
                    video_grace_ticks = 0
                    low_prompt = clean_prompt.lower()
                    expects_media = any(
                        tok in low_prompt
                        for tok in (
                            "картинк", "изображен", "нарисуй", "сгенерируй фото", "арт",
                            "видео", "ролик", "клип", "video", "veo", "image", "draw",
                        )
                    )

                    time.sleep(1.2)
                    while time.monotonic() < deadline:
                        blocks = self._extract_response_blocks(page)
                        has_new_block = len(blocks) > prev_count or (bool(blocks) and blocks[-1] != prev_last)
                        if has_new_block and blocks:
                            latest_text = blocks[-1]

                        cur_imgs = self._collect_large_images_meta(page)
                        new_imgs = [m for m in cur_imgs if m.get("src") and m["src"] not in prev_imgs]

                        cur_vids = self._collect_videos_meta(page)
                        new_vids = [m for m in cur_vids if m.get("src") and m["src"] not in prev_vids]

                        # Если текст уже сообщил о готовности видео, даём DOM несколько секунд смонтировать <video>
                        low_txt = latest_text.lower()
                        awaiting_video_mount = (
                            ("видео готово" in low_txt or "video is ready" in low_txt)
                            and not new_vids
                            and video_grace_ticks < 14
                        )
                        if awaiting_video_mount:
                            video_grace_ticks += 1

                        generating = self._is_generating(page)
                        has_payload = bool(latest_text) or bool(new_imgs) or bool(new_vids)
                        cur_snap = f"{latest_text}||{len(new_imgs)}||{len(new_vids)}"
                        if has_payload and cur_snap == last_seen_snapshot:
                            text_unchanged_ticks += 1
                        else:
                            text_unchanged_ticks = 0

                        if has_payload and not generating and not awaiting_video_mount:
                            if cur_snap == last_seen_snapshot:
                                stable_ticks += 1
                            else:
                                stable_ticks = 0
                                last_seen_snapshot = cur_snap

                            if stable_ticks >= 3:
                                if new_vids:
                                    saved_media = self._save_generated_video(page, ctx, new_vids[-1])
                                    if saved_media:
                                        media_kind = "video"
                                elif new_imgs:
                                    saved_media = self._save_generated_image(page, new_imgs[-1])
                                    if saved_media:
                                        media_kind = "image"
                                break
                        elif (
                            latest_text
                            and not expects_media
                            and not new_imgs
                            and not new_vids
                            and not awaiting_video_mount
                            and text_unchanged_ticks >= 7
                        ):
                            # Защита от вечно видимых mat-spinner / aria-busy в Angular UI Gemini Web
                            break
                        else:
                            stable_ticks = 0
                            last_seen_snapshot = cur_snap

                        time.sleep(0.6)

                    if not saved_media:
                        cur_vids = self._collect_videos_meta(page)
                        new_vids = [m for m in cur_vids if m.get("src") and m["src"] not in prev_vids]
                        if new_vids:
                            saved_media = self._save_generated_video(page, ctx, new_vids[-1])
                            if saved_media:
                                media_kind = "video"
                        else:
                            cur_imgs = self._collect_large_images_meta(page)
                            new_imgs = [m for m in cur_imgs if m.get("src") and m["src"] not in prev_imgs]
                            if new_imgs:
                                saved_media = self._save_generated_image(page, new_imgs[-1])
                                if saved_media:
                                    media_kind = "image"

                    if not latest_text and not saved_media:
                        self._log_pro("WARNING", "Таймаут ожидания ответа Gemini Web", details=f"url={page.url}, timeout={timeout_sec}s", emit_ui=True)
                        return {
                            "ok": False,
                            "status": "timeout",
                            "error": "Gemini Web не успел сформировать ответ. Попробуйте повторить запрос.",
                            "text": "",
                            "media_path": None,
                        }

                    final_text = self._clean_response_text(latest_text)
                    if saved_media and not final_text:
                        if media_kind == "video":
                            final_text = "🎬 Видео сгенерировано через Google AI Pro (Veo)."
                        else:
                            final_text = "🖼️ Изображение сгенерировано через Google AI Pro (Nano Banana)."

                    self._save_chat_url(page.url or "")
                    self._log_pro(
                        "INFO",
                        "Ответ Google AI Pro получен",
                        details=f"text_chars={len(final_text)}, media_type={media_kind or '-'}, media={saved_media or '-'}, chat_url={page.url or '-'}",
                        emit_ui=True,
                    )
                    return {
                        "ok": True,
                        "status": "ready",
                        "text": final_text,
                        "media_path": saved_media,
                        "media_type": media_kind,
                        "error": "",
                    }
                finally:
                    if browser is not None:
                        try:
                            browser.close()
                        except Exception:
                            pass
                    elif ctx is not None:
                        try:
                            ctx.close()
                        except Exception:
                            pass
        finally:
            if temp_proc is not None:
                _terminate_process(temp_proc)
                _terminate_profile_browsers(self.profile_dir)

    def send_prompt(
        self,
        prompt: str,
        *,
        new_chat: bool = False,
        headless: bool = True,
        timeout_sec: int = 120,
    ) -> Dict[str, Any]:
        """Отправляет запрос в веб-чат Gemini (выбранный аккаунт) и забирает текст + картинку."""
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            return {"ok": False, "status": "error", "error": "Пустой запрос.", "text": "", "media_path": None}
        if not is_playwright_available():
            self._log_pro("ERROR", "Запрос отклонён: не установлен playwright", emit_ui=True)
            return {
                "ok": False,
                "status": "missing_playwright",
                "error": "Пакет playwright не установлен в окружении.",
                "text": "",
                "media_path": None,
            }
        if not self.has_saved_profile():
            self._log_pro("WARNING", "Запрос отклонён: профиль Google Pro не привязан", details=f"account={self.account_key}", emit_ui=True)
            return {
                "ok": False,
                "status": "not_linked",
                "error": "Google-аккаунт не привязан. Выберите аккаунт и нажмите «Привязать Google-аккаунт» во вкладке «Интеграции».",
                "text": "",
                "media_path": None,
            }

        effective_timeout = max(20, int(timeout_sec))
        if any(tok in clean_prompt.lower() for tok in ("видео", "ролик", "клип", "video", "veo", "анимац")):
            effective_timeout = max(effective_timeout, 180)

        use_new_chat = bool(new_chat or self._pending_new_chat)
        preview = clean_prompt.replace("\n", " ")[:90]
        t_started = time.monotonic()
        self._log_pro(
            "INFO",
            f"Запуск запроса Google AI Pro ({self.account_email or self.account_key})",
            details=f"headless={headless}, new_chat={use_new_chat}, timeout={effective_timeout}s, prompt={preview!r}",
            emit_ui=True,
        )

        with self._lock:
            for attempt in range(2):
                try:
                    res = self._send_prompt_once_locked(
                        clean_prompt,
                        use_new_chat=use_new_chat,
                        headless=headless,
                        timeout_sec=effective_timeout,
                    )
                    self._log_pro(
                        "INFO" if res.get("ok") else "WARNING",
                        f"Запрос Google AI Pro завершён ({res.get('status')})",
                        details=f"elapsed={time.monotonic() - t_started:.1f}s, ok={res.get('ok')}",
                    )
                    return res
                except Exception as exc:
                    self._stop_background_browser()
                    self._log_pro("WARNING", f"Сбой CDP при запросе (попытка {attempt + 1})", details=str(exc))
                    if attempt == 0 and headless and any(tok in str(exc).lower() for tok in ("closed", "disconnected", "cdp", "target")):
                        use_new_chat = True
                        continue
                    self._log_pro("ERROR", "Ошибка GeminiWebBridge.send_prompt", details=str(exc), emit_ui=True)
                    return {
                        "ok": False,
                        "status": "error",
                        "error": f"Ошибка обращения к Gemini Web: {exc}",
                        "text": "",
                        "media_path": None,
                    }
        return {
            "ok": False,
            "status": "error",
            "error": "Не удалось выполнить запрос к Gemini Web.",
            "text": "",
            "media_path": None,
        }


global_gemini_web_bridge = GeminiWebBridge()
atexit.register(global_gemini_web_bridge.shutdown)
