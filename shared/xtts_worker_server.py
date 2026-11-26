r"""
xtts_worker_server.py - Локальный HTTP-воркер синтеза речи Coqui XTTS-v2.
Запускается в изолированном CUDA-окружении (например, tts_models_sandbox\.venv)
и обслуживает запросы на 127.0.0.1 без повторной загрузки весов в VRAM.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional


class _XttsEngineHolder:
    def __init__(
        self,
        model_dir: Path,
        device_pref: str = "auto",
        default_speaker: str = "Nova Hogarth",
        default_language: str = "ru",
    ) -> None:
        self.model_dir = model_dir
        self.device_pref = (device_pref or "auto").strip().lower()
        self.default_speaker = default_speaker or "Nova Hogarth"
        self.default_language = default_language or "ru"
        self.lock = threading.Lock()
        self.tts: Any = None
        self.active_device: str = "cpu"
        self.cuda_available: bool = False
        self.load_error: Optional[str] = None

    def load(self) -> None:
        import torch
        from TTS.api import TTS

        self.cuda_available = bool(torch.cuda.is_available())
        if self.device_pref == "cpu":
            target = "cpu"
        elif self.device_pref == "cuda":
            target = "cuda" if self.cuda_available else "cpu"
        else:
            target = "cuda" if self.cuda_available else "cpu"

        cfg_path = self.model_dir / "config.json"
        if not cfg_path.exists():
            raise FileNotFoundError(f"Не найден config.json XTTS-v2: {cfg_path}")

        def _init_on(dev: str):
            return TTS(
                model_path=str(self.model_dir),
                config_path=str(cfg_path),
                progress_bar=False,
            ).to(dev)

        try:
            self.tts = _init_on(target)
            self.active_device = target
        except Exception as exc:
            if target == "cuda":
                print(f"[XTTSWorker] CUDA init failed ({exc}), falling back to CPU", file=sys.stderr, flush=True)
                self.tts = _init_on("cpu")
                self.active_device = "cpu"
            else:
                raise

    def synthesize(
        self,
        *,
        text: str,
        output_path: Path,
        speaker: str = "",
        language: str = "",
        speed: float = 1.0,
        speaker_wav: Optional[str] = None,
    ) -> Dict[str, Any]:
        if self.tts is None:
            raise RuntimeError(self.load_error or "XTTS модель не загружена")

        spk = (speaker or self.default_speaker).strip()
        lang = (language or self.default_language).strip()
        spd = max(0.5, min(2.0, float(speed or 1.0)))

        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = output_path.with_name(f".{output_path.stem}.{int(time.time() * 1000)}.part.wav")

        t0 = time.perf_counter()
        with self.lock:
            kwargs: Dict[str, Any] = {
                "text": text,
                "language": lang,
                "speed": spd,
                "file_path": str(tmp_path),
            }
            if speaker_wav and Path(speaker_wav).exists():
                kwargs["speaker_wav"] = speaker_wav
            else:
                kwargs["speaker"] = spk

            try:
                self.tts.tts_to_file(**kwargs)
            except Exception as exc:
                if self.active_device == "cuda":
                    print(f"[XTTSWorker] CUDA synthesis failed ({exc}), switching to CPU", file=sys.stderr, flush=True)
                    self.tts = self.tts.to("cpu")
                    self.active_device = "cpu"
                    self.tts.tts_to_file(**kwargs)
                else:
                    raise

            if not tmp_path.exists() or tmp_path.stat().st_size < 128:
                raise RuntimeError("XTTS-v2 не сформировал корректный WAV-файл")
            os.replace(tmp_path, output_path)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {
            "ok": True,
            "output_path": str(output_path),
            "device": self.active_device,
            "speaker": spk,
            "language": lang,
            "speed": spd,
            "elapsed_ms": elapsed_ms,
        }


def _make_handler(holder: _XttsEngineHolder, server_ref: Dict[str, ThreadingHTTPServer]):
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path.rstrip("/") == "/health":
                self._send_json(
                    200,
                    {
                        "ok": holder.tts is not None,
                        "loaded": holder.tts is not None,
                        "device": holder.active_device,
                        "cuda_available": holder.cuda_available,
                        "model_dir": str(holder.model_dir),
                        "default_speaker": holder.default_speaker,
                        "default_language": holder.default_language,
                        "error": holder.load_error,
                    },
                )
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            route = self.path.rstrip("/")
            if route == "/shutdown":
                self._send_json(200, {"ok": True})
                srv = server_ref.get("server")
                if srv is not None:
                    threading.Thread(target=srv.shutdown, daemon=True).start()
                return

            if route != "/synthesize":
                self._send_json(404, {"ok": False, "error": "Not found"})
                return

            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = self.rfile.read(max(0, length)).decode("utf-8")
                data = json.loads(body or "{}")
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"Invalid JSON: {exc}"})
                return

            text = str(data.get("text", "") or "").strip()
            out_raw = str(data.get("output_path", "") or "").strip()
            if not text or not out_raw:
                self._send_json(400, {"ok": False, "error": "Missing required 'text' or 'output_path'"})
                return

            try:
                res = holder.synthesize(
                    text=text,
                    output_path=Path(out_raw),
                    speaker=str(data.get("speaker", "") or ""),
                    language=str(data.get("language", "") or ""),
                    speed=float(data.get("speed", 1.0) or 1.0),
                    speaker_wav=data.get("speaker_wav"),
                )
                self._send_json(200, res)
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": str(exc)})

    return _Handler


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Coqui XTTS-v2 Local HTTP Worker")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5055)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    parser.add_argument("--default-speaker", default="Nova Hogarth")
    parser.add_argument("--default-language", default="ru")
    args = parser.parse_args(argv)

    holder = _XttsEngineHolder(
        model_dir=Path(args.model_dir),
        device_pref=args.device,
        default_speaker=args.default_speaker,
        default_language=args.default_language,
    )
    try:
        holder.load()
    except Exception as exc:
        holder.load_error = str(exc)
        print(f"[XTTSWorker] Model load failed: {exc}", file=sys.stderr, flush=True)
        return 2

    server_ref: Dict[str, ThreadingHTTPServer] = {}
    server = ThreadingHTTPServer((args.host, args.port), _make_handler(holder, server_ref))
    server_ref["server"] = server
    print(
        f"[XTTSWorker] Ready on http://{args.host}:{args.port} (device={holder.active_device}, speaker={holder.default_speaker})",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
