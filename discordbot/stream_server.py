"""
stream_server.py - Легковесный локальный сервер прямой трансляции экрана (MJPEG / Web Stream).
Позволяет транслировать рабочий стол компьютера в реальном времени (до 30 кадров/сек)
через обычный веб-браузер или Discord-ссылку по локальной сети или Radmin VPN.
Работает полностью автономно в фоновом режиме, без отображения окон на экране хоста.
"""

import sys
import os
import io
import time
import hmac
import secrets
import socket
import threading
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Optional, List, Tuple
from PIL import Image

try:
    import mss
except ImportError:
    mss = None

# Добавляем путь к supervisor_tools для безопасного переключения на интерактивный рабочий стол
from pathlib import Path
SUP_PATH = str(Path(__file__).resolve().parent.parent / "Supervisor")
if os.path.exists(SUP_PATH) and SUP_PATH not in sys.path:
    sys.path.insert(0, SUP_PATH)

try:
    import supervisor_tools
    _has_supervisor = True
except Exception:
    _has_supervisor = False


def ensure_desktop():
    if _has_supervisor:
        try:
            supervisor_tools.switch_to_interactive_desktop()
        except Exception:
            pass


HTML_PLAYER_TEMPLATE = """<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>NoiraLimai Screen Stream — Прямой эфир</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            background-color: #0b0b12;
            color: #f1f5f9;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            min-height: 100vh;
            overflow: hidden;
        }
        .header {
            width: 100%;
            padding: 12px 24px;
            background: #11111b;
            border-bottom: 1px solid #232338;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .title {
            font-size: 16px;
            font-weight: 700;
            color: #38bdf8;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .badge {
            background: #ef4444;
            color: white;
            padding: 3px 8px;
            border-radius: 6px;
            font-size: 11px;
            font-weight: bold;
            animation: pulse 1.5s infinite;
        }
        @keyframes pulse {
            0% { opacity: 1; }
            50% { opacity: 0.5; }
            100% { opacity: 1; }
        }
        .stream-container {
            flex: 1;
            display: flex;
            align-items: center;
            justify-content: center;
            width: 100%;
            height: calc(100vh - 60px);
            background: #000;
            padding: 10px;
        }
        .stream-img {
            max-width: 100%;
            max-height: 100%;
            object-fit: contain;
            border-radius: 8px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.8);
        }
    </style>
</head>
<body>
    <div class="header">
        <div class="title">
            <span>🖥️ NoiraLimai PC Stream</span>
            <span class="badge">LIVE</span>
        </div>
        <div style="font-size: 13px; color: #94a3b8;">
            Трансляция экрана в реальном времени
        </div>
    </div>
    <div class="stream-container">
        <img class="stream-img" src="/stream.mjpg?token=__STREAM_TOKEN__" alt="Screen Stream">
    </div>
</body>
</html>
"""


class ScreenStreamHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Подавляем вывод логов в консоль
        pass

    def _is_authorized(self, parsed) -> bool:
        expected = getattr(self.server, "auth_token", "") or ""
        if not expected:
            return True
        qs = urllib.parse.parse_qs(parsed.query)
        provided = (qs.get("token") or [""])[0]
        return bool(provided) and hmac.compare_digest(provided, expected)

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        if not self._is_authorized(parsed):
            self.send_response(403)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("403 Forbidden: invalid or missing stream token".encode("utf-8"))
            return

        route = parsed.path
        if route in ("/", "/index.html"):
            tok = urllib.parse.quote(getattr(self.server, "auth_token", "") or "")
            html_body = HTML_PLAYER_TEMPLATE.replace("__STREAM_TOKEN__", tok)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html_body.encode("utf-8"))

        elif route in ("/stream.mjpg", "/stream"):
            self.send_response(200)
            self.send_header("Age", "0")
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Pragma", "no-cache")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()

            ensure_desktop()
            if mss is None:
                return

            try:
                with mss.mss() as sct:
                    mon = sct.monitors[1]
                    while getattr(self.server, "running", True):
                        ensure_desktop()
                        raw_shot = sct.grab(mon)
                        img = Image.frombytes("RGB", raw_shot.size, raw_shot.bgra, "raw", "BGRX")

                        # Масштабируем для стабильного 25-30 FPS без задержек по сети
                        img.thumbnail((1280, 720), Image.Resampling.LANCZOS)

                        buf = io.BytesIO()
                        img.save(buf, format="JPEG", quality=75, optimize=False)
                        frame_bytes = buf.getvalue()

                        self.wfile.write(b"--FRAME\r\n")
                        self.send_header("Content-Type", "image/jpeg")
                        self.send_header("Content-Length", str(len(frame_bytes)))
                        self.end_headers()
                        self.wfile.write(frame_bytes)
                        self.wfile.write(b"\r\n")

                        time.sleep(0.04)  # ~25 FPS
            except (ConnectionResetError, BrokenPipeError):
                pass
            except Exception:
                pass
        else:
            self.send_response(404)
            self.end_headers()


class ScreenStreamServer:
    """Управляет жизненным циклом сервера видеотрансляции экрана."""
    def __init__(self, port: int = 8095):
        self.port = port
        self.httpd: Optional[HTTPServer] = None
        self.thread: Optional[threading.Thread] = None
        self.is_running = False
        self.auth_token: str = ""

    def get_stream_urls(self) -> List[str]:
        """Возвращает список доступных URL для просмотра трансляции (LAN, VPN, Local)."""
        suffix = f"?token={urllib.parse.quote(self.auth_token)}" if self.auth_token else ""
        urls = []
        try:
            import psutil
            for iface, addrs in psutil.net_if_addrs().items():
                for addr in addrs:
                    if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                        urls.append(f"http://{addr.address}:{self.port}/{suffix}")
        except Exception:
            pass

        if not urls:
            urls.append(f"http://localhost:{self.port}/{suffix}")
        return urls

    def start(self, require_token: bool = True) -> Tuple[bool, str]:
        if self.is_running:
            return True, f"Сервер уже запущен на порту {self.port}"

        try:
            self.auth_token = secrets.token_urlsafe(16) if require_token else ""
            self.httpd = HTTPServer(("0.0.0.0", self.port), ScreenStreamHandler)
            self.httpd.running = True
            self.httpd.auth_token = self.auth_token
            self.is_running = True

            self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
            self.thread.start()

            urls = self.get_stream_urls()
            main_url = urls[0] if urls else f"http://localhost:{self.port}/"
            return True, f"Трансляция экрана запущена: {main_url}"
        except Exception as e:
            self.is_running = False
            return False, f"Ошибка запуска сервера трансляции: {e}"

    def stop(self):
        if not self.is_running or not self.httpd:
            return
        self.httpd.running = False
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass
        self.is_running = False


# Глобальный инстанс сервера трансляции
global_stream_server = ScreenStreamServer()
