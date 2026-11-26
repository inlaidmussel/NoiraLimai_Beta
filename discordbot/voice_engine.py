"""
voice_engine.py - Движок синтеза и клонирования голоса NoiraLimai для Discord-бота.
Обеспечивает:
1. Базовый синтез русской речи (Edge-TTS / SAPI) в качественный WAV.
2. Подмену тембра голоса через RVC v2 в Google Colab (Applio Gradio API) или локально.
3. Передачу обработанного аудио в голосовой канал Discord.
"""

import os
import sys
import json
import time
import socket
import asyncio
import concurrent.futures as _cf
from concurrent.futures.thread import ThreadPoolExecutor as _RealThreadPoolExecutor
import logging

if not callable(getattr(_cf, "ThreadPoolExecutor", None)):
    _cf.ThreadPoolExecutor = _RealThreadPoolExecutor
import tempfile
import subprocess
from pathlib import Path
from typing import Optional, Tuple, Dict, Any

logger = logging.getLogger("DiscordVoiceEngine")

BOT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BOT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from shared.local_xtts import global_xtts_client, resolve_xtts_config  # noqa: E402

VOICE_MODELS_DIR = BOT_DIR / "voice_models"
VOICE_CONFIG_FILE = BOT_DIR / "voice_config.json"

DEFAULT_VOICE_CONFIG: Dict[str, Any] = {
    "active_voice": "xtts_v2",
    "tts_engine": "xtts_v2",
    "tts_speaker": "Nova Hogarth",
    "tts_language": "ru",
    "tts_speed": 1.0,
    "tts_device": "auto",
    "model_name": "friend_voice",
    "model_file": "friend_voice.pth",
    "index_file": "friend_voice.index",
    "pitch_shift": 0,
    "edge_tts_voice": "ru-RU-SvetlanaNeural",
    "rvc_url": "",
    "local_engine_path": ""
}


def resolve_local_rvc_path(configured_path: str = "") -> str:
    """
    Определяет путь к локальному движку Applio RVC из .env/окружения, конфига
    или переносимых стандартных каталогов без захардкоженных путей диска D:.
    """
    for env_key in ("NOIRA_LOCAL_RVC_PATH", "APPLIO_PATH"):
        env_val = os.environ.get(env_key, "").strip().strip('"').strip("'")
        if env_val:
            return os.path.expandvars(env_val)

    cfg_val = (configured_path or "").strip()
    if cfg_val:
        return os.path.expandvars(cfg_val)

    for cand in (BOT_DIR / "Applio", BOT_DIR.parent / "Applio", Path.home() / "Applio"):
        if cand.exists() and (cand / "env" / "python.exe").exists():
            return str(cand)

    return ""


def load_voice_config() -> Dict[str, Any]:
    if not VOICE_CONFIG_FILE.exists():
        cfg = DEFAULT_VOICE_CONFIG.copy()
        save_voice_config(cfg)
    else:
        try:
            data = json.loads(VOICE_CONFIG_FILE.read_text(encoding="utf-8"))
            cfg = DEFAULT_VOICE_CONFIG.copy()
            cfg.update(data)
        except Exception:
            cfg = DEFAULT_VOICE_CONFIG.copy()

    env_rvc_url = os.environ.get("NOIRA_RVC_URL", "").strip()
    if env_rvc_url:
        cfg["rvc_url"] = env_rvc_url

    env_local_path = resolve_local_rvc_path(str(cfg.get("local_engine_path", "")))
    if env_local_path:
        cfg["local_engine_path"] = env_local_path

    return cfg


def save_voice_config(cfg: Dict[str, Any]) -> bool:
    try:
        VOICE_CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        return True
    except Exception as e:
        logger.error(f"Ошибка сохранения voice_config: {e}")
        return False


def _is_port_open(host: str, port: int) -> bool:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.4)
        res = s.connect_ex((host, port))
        s.close()
        return res == 0
    except Exception:
        return False


def _is_proxy_alive(host: str = "127.0.0.1", port: int = 10809) -> bool:
    return _is_port_open(host, port)


class VoiceEngine:
    """Управление генерацией и клонированием голоса NoiraLimai."""

    def __init__(self):
        self.config = load_voice_config()

    def refresh_config(self):
        self.config = load_voice_config()

    def get_status_summary(self) -> Dict[str, Any]:
        self.refresh_config()
        model_path = VOICE_MODELS_DIR / self.config.get("model_file", "friend_voice.pth")
        index_path = VOICE_MODELS_DIR / self.config.get("index_file", "friend_voice.index")

        has_model = model_path.exists()
        has_index = index_path.exists()
        rvc_url = self.config.get("rvc_url", "").strip()
        local_str = resolve_local_rvc_path(str(self.config.get("local_engine_path", "")))
        local_path = Path(local_str) if local_str else None
        has_local = bool(local_path and local_path.exists() and (local_path / "env" / "python.exe").exists())

        engine_mode = "none"
        if rvc_url:
            engine_mode = "colab_api"
        elif has_local:
            engine_mode = "local"

        xtts_cfg = self._resolve_xtts_settings()
        xtts_ok, _ = global_xtts_client.is_configured(xtts_cfg)

        return {
            "active_voice": self.config.get("active_voice", "xtts_v2"),
            "has_model": has_model,
            "has_index": has_index,
            "model_size_mb": round(model_path.stat().st_size / (1024 * 1024), 2) if has_model else 0,
            "index_size_mb": round(index_path.stat().st_size / (1024 * 1024), 2) if has_index else 0,
            "engine_mode": engine_mode,
            "rvc_url": rvc_url,
            "local_path": str(local_path) if has_local else None,
            "base_tts": xtts_cfg["speaker"] if xtts_ok else self.config.get("edge_tts_voice", "ru-RU-SvetlanaNeural"),
            "xtts_ready": xtts_ok,
            "xtts_speaker": xtts_cfg["speaker"],
            "xtts_speed": xtts_cfg["speed"],
        }

    def _resolve_xtts_settings(self) -> Dict[str, Any]:
        override: Dict[str, Any] = {}
        settings_json = PROJECT_ROOT / "Assistant" / "assistant_settings.json"
        if settings_json.exists():
            try:
                raw_as = json.loads(settings_json.read_text(encoding="utf-8"))
                for key in (
                    "tts_engine",
                    "tts_speaker",
                    "tts_language",
                    "tts_speed",
                    "tts_device",
                    "tts_xtts_model_dir",
                    "tts_xtts_python",
                ):
                    if key in raw_as and raw_as[key] not in (None, ""):
                        override[key] = raw_as[key]
            except Exception:
                pass
        for key in ("tts_engine", "tts_speaker", "tts_language", "tts_speed", "tts_device"):
            if key in self.config and self.config[key] not in (None, "") and key not in override:
                override[key] = self.config[key]
        return resolve_xtts_config(override)

    async def generate_speech(self, text: str, pitch_shift: Optional[int] = None) -> Tuple[Optional[str], str]:
        """
        Генерирует аудио речи:
        1. Пробует локальный Coqui XTTS-v2 (Nova Hogarth, CUDA/CPU, WAV-кэш).
        2. При недоступности XTTS-v2 — создаёт основу через Edge-TTS (или SAPI).
        3. При active_voice == "friend_voice" и доступном RVC — применяет смену тембра.
        Возвращает: (путь_к_аудио, описание_метода_озвучки).
        """
        self.refresh_config()
        text = text.strip()
        if not text:
            return None, "Пустой текст."

        temp_dir = tempfile.gettempdir()
        base_wav = os.path.join(temp_dir, f"noira_base_{int(time.time()*1000)}.wav")
        base_mp3 = os.path.join(temp_dir, f"noira_base_{int(time.time()*1000)}.mp3")
        base_desc = "Стандартная NoiraLimai"

        # 1. Приоритет: локальный Coqui XTTS-v2 (с кэшем коротких фраз)
        tts_success = False
        xtts_cfg = self._resolve_xtts_settings()
        if xtts_cfg.get("enabled") and global_xtts_client.is_configured(xtts_cfg)[0]:
            xtts_wav, xtts_desc = await asyncio.to_thread(
                global_xtts_client.synthesize_to_wav,
                text,
                out_path=Path(base_wav),
                settings_override=xtts_cfg,
            )
            if xtts_wav is not None and os.path.exists(base_wav) and os.path.getsize(base_wav) > 512:
                tts_success = True
                base_desc = xtts_desc

        # 2. Резерв: облачный Edge-TTS -> локальный Windows SAPI
        if not tts_success:
            edge_success = False
            try:
                import edge_tts

                base_voice = self.config.get("edge_tts_voice", "ru-RU-SvetlanaNeural")

                proxy_candidates = []
                if _is_proxy_alive("127.0.0.1", 10809):
                    proxy_candidates.append("http://127.0.0.1:10809")
                proxy_candidates.append(None)

                for p in proxy_candidates:
                    try:
                        communicate = edge_tts.Communicate(text, base_voice, proxy=p)
                        await asyncio.wait_for(communicate.save(base_mp3), timeout=6.0)
                        if os.path.exists(base_mp3) and os.path.getsize(base_mp3) > 1000:
                            run_kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
                            subprocess.run(
                                ["ffmpeg", "-y", "-i", base_mp3, "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "1", base_wav],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                check=True,
                                **run_kw,
                            )
                            edge_success = True
                            base_desc = "Edge-TTS"
                            break
                    except Exception as e:
                        logger.debug(f"Edge-TTS попытка с proxy={p} не удалась: {e}")
                        continue
            except ImportError:
                pass

            if not edge_success or not os.path.exists(base_wav) or os.path.getsize(base_wav) < 1000:
                def generate_sapi_wav(filepath, tts_text):
                    import win32com.client
                    import pythoncom
                    pythoncom.CoInitialize()
                    try:
                        voice = win32com.client.Dispatch("SAPI.SpVoice")
                        stream = win32com.client.Dispatch("SAPI.SpFileStream")
                        stream.Open(filepath, 3, False)
                        voice.AudioOutputStream = stream
                        voice.Speak(tts_text)
                        stream.Close()
                        voice.AudioOutputStream = None
                    finally:
                        pythoncom.CoUninitialize()

                try:
                    await asyncio.to_thread(generate_sapi_wav, base_wav, text)
                    base_desc = "Windows SAPI"
                except Exception as e_sapi:
                    logger.error(f"SAPI ошибка: {e_sapi}")
                    return None, f"Ошибка синтеза: {e_sapi}"

        # 3. Если RVC-конверсия не выбрана — возвращаем XTTS/базовый WAV
        active_voice = self.config.get("active_voice", "xtts_v2")
        if active_voice != "friend_voice":
            return base_wav, base_desc

        # 3. Клонирование голоса через RVC
        output_wav = os.path.join(temp_dir, f"noira_friend_{int(time.time()*1000)}.wav")
        shift = pitch_shift if pitch_shift is not None else self.config.get("pitch_shift", 0)

        # Проверяем URL Google Colab Gradio
        rvc_url = self.config.get("rvc_url", "").strip()
        candidates = []
        if rvc_url:
            candidates.append(rvc_url)
        if _is_port_open("127.0.0.1", 6969):
            candidates.append("http://127.0.0.1:6969")
        if _is_port_open("127.0.0.1", 7865):
            candidates.append("http://127.0.0.1:7865")

        for cand_url in candidates:
            logger.info(f"Проба подключения к RVC Gradio серверу: {cand_url}")
            try:
                converted, note = await self._infer_via_gradio(base_wav, output_wav, cand_url, shift)
                if converted and os.path.exists(output_wav) and os.path.getsize(output_wav) > 1000:
                    logger.info(f"RVC синтез выполнен через {cand_url}")
                    return output_wav, ""
            except Exception as e:
                logger.warning(f"Ошибка RVC конвертации на {cand_url}: {e}")

        # Локальный Applio CLI на видеокарте
        local_str = resolve_local_rvc_path(str(self.config.get("local_engine_path", "")))
        model_path = VOICE_MODELS_DIR / self.config.get("model_file", "friend_voice.pth")
        index_path = VOICE_MODELS_DIR / self.config.get("index_file", "friend_voice.index")
        if local_str:
            local_applio = Path(local_str)
            if local_applio.exists() and (local_applio / "env" / "python.exe").exists() and model_path.exists():
                converted, note = await self._infer_via_local_applio(base_wav, output_wav, local_applio, model_path, index_path, shift)
                if converted and os.path.exists(output_wav) and os.path.getsize(output_wav) > 1000:
                    return output_wav, ""

        return base_wav, f"{base_desc} (ожидается RVC-движок)"

    async def _infer_via_gradio(self, input_wav: str, output_wav: str, gradio_url: str, pitch_shift: int) -> Tuple[bool, str]:
        """Точный вызов Applio Gradio API (проверено на Google Colab)."""
        try:
            from gradio_client import Client, handle_file

            def _call():
                client = Client(gradio_url, verbose=False)
                # 1. Загружаем WAV на сервер
                up_res = client.predict(handle_file(input_wav), api_name='/save_to_wav2')
                if not up_res or not isinstance(up_res, (list, tuple)):
                    return None
                server_audio_path = up_res[0]

                # 2. Получаем список моделей на сервере (выбираем генератор, отсеивая D_ и G_ чекпоинты)
                target_model = 'logs/my-project/my-project_200e_1400s.pth'
                target_index = 'logs/my-project/my-project.index'
                try:
                    models_info = client.predict(api_name='/refresh_pth_and_index_list')
                    if isinstance(models_info, (tuple, list)) and len(models_info) > 0:
                        choices = models_info[0].get('choices', [])
                        valid_models = [
                            c[1] for c in choices
                            if isinstance(c, (list, tuple)) and len(c) > 1
                            and not (os.path.basename(c[1]).startswith('D_') or os.path.basename(c[1]).startswith('G_'))
                        ]
                        for vm in valid_models:
                            if '200e' in vm:
                                target_model = vm
                                break
                        else:
                            if valid_models:
                                target_model = valid_models[-1]

                    if isinstance(models_info, (tuple, list)) and len(models_info) > 1 and isinstance(models_info[1], dict):
                        idx_choices = models_info[1].get('choices', [])
                        for ic in idx_choices:
                            if isinstance(ic, (list, tuple)) and len(ic) > 1 and 'my-project' in ic[1]:
                                target_index = ic[1]
                                break
                except Exception as e_mod:
                    logger.debug(f"Ошибка получения списка моделей Gradio: {e_mod}")

                # 3. Запускаем инференс на GPU
                conv_res = client.predict(
                    True,                                       # terms_accepted
                    pitch_shift,                                # param_1 (pitch)
                    0.75,                                       # param_2 (index_rate)
                    1,                                          # param_3 (rms_mix_rate)
                    0.5,                                        # param_4 (protect)
                    'rmvpe',                                    # param_5 (f0 method)
                    server_audio_path,                          # param_6 (audio input)
                    'assets/audios/noira_discord_output.wav',   # param_7 (output path)
                    target_model,                               # param_8 (model)
                    target_index,                               # param_9 (index)
                    False,                                      # param_10
                    1,                                          # param_11
                    False,                                      # param_12
                    155.0,                                      # param_13
                    'WAV',                                      # param_14
                    'contentvec',                               # param_15
                    target_model,                               # param_16
                    False,                                      # param_17
                    1.0,                                        # param_18
                    1.0,                                        # param_19
                    0,                                          # param_20
                    'off',                                      # param_21
                    12,                                         # param_22
                    api_name='/enforce_terms'
                )
                if conv_res and isinstance(conv_res, (list, tuple)) and len(conv_res) > 1:
                    return conv_res[1]
                return None

            downloaded_path = await asyncio.to_thread(_call)
            if downloaded_path and os.path.exists(downloaded_path) and os.path.getsize(downloaded_path) > 1000:
                import shutil
                shutil.copy2(downloaded_path, output_wav)
                return True, "Google Colab GPU"
        except Exception as e:
            logger.error(f"Gradio inference exception: {e}")
        return False, "Ошибка вызова Gradio API"

    async def _infer_via_local_applio(self, input_wav: str, output_wav: str, applio_dir: Path, model_path: Path, index_path: Path, pitch: int) -> Tuple[bool, str]:
        python_exe = str(applio_dir / "env" / "python.exe")
        core_py = str(applio_dir / "core.py")
        cmd = [
            python_exe, core_py, "infer",
            "--model", str(model_path),
            "--input", input_wav,
            "--output", output_wav,
            "--pitch", str(pitch)
        ]
        if index_path.exists():
            cmd.extend(["--index", str(index_path)])

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode == 0 and os.path.exists(output_wav):
                return True, "Applio CLI"
        except Exception as e:
            logger.error(f"Ошибка локального RVC вызова: {e}")
        return False, "Ошибка локального RVC"


global_voice_engine = VoiceEngine()
