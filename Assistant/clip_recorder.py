"""
clip_recorder.py - Кольцевой буфер и сохранение видеоклипов экрана со звуком системы (WASAPI Loopback + FFmpeg).
Позволяет по голосовой команде («сохрани клип») сохранить последние 20–60 секунд экрана вместе со звуком ПК.
Все процессы FFmpeg запускаются строго через списочные аргументы (shell=False).
"""

from __future__ import annotations

import ctypes
import logging
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("ClipRecorder")

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent

AUDIO_SAMPLE_RATE = 48000
AUDIO_CHANNELS = 2
AUDIO_BYTES_PER_FRAME = AUDIO_CHANNELS * 2  # s16le = 4 байта на фрейм
DEFAULT_CAPTURE_FPS = 20

_BELOW_NORMAL_PRIORITY_CLASS = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FFMPEG_LOW_OVERHEAD_FLAGS = (_CREATE_NO_WINDOW | _BELOW_NORMAL_PRIORITY_CLASS) if os.name == "nt" else 0

_AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
_AUDCLNT_BUFFERFLAGS_SILENT = 0x00000002

_ENCODER_CANDIDATES: List[Tuple[str, List[str]]] = [
    (
        "h264_nvenc",
        [
            "-c:v", "h264_nvenc",
            "-preset", "p1",
            "-tune", "ll",
            "-rc", "vbr",
            "-cq", "26",
            "-pix_fmt", "yuv420p",
            "-g", str(DEFAULT_CAPTURE_FPS * 2),
        ],
    ),
    (
        "h264_qsv",
        [
            "-c:v", "h264_qsv",
            "-preset", "veryfast",
            "-global_quality", "25",
            "-pix_fmt", "nv12",
            "-g", str(DEFAULT_CAPTURE_FPS * 2),
        ],
    ),
    (
        "h264_amf",
        [
            "-c:v", "h264_amf",
            "-usage", "lowlatency",
            "-quality", "speed",
            "-pix_fmt", "yuv420p",
            "-g", str(DEFAULT_CAPTURE_FPS * 2),
        ],
    ),
    (
        "h264_mf",
        [
            "-sws_flags", "neighbor",
            "-filter_threads", "1",
            "-c:v", "h264_mf",
            "-hw_encoding", "true",
            "-rate_control", "u_vbr",
            "-quality", "70",
            "-pix_fmt", "nv12",
            "-g", str(DEFAULT_CAPTURE_FPS * 2),
        ],
    ),
]

_CPU_FALLBACK_ENCODER: Tuple[str, List[str]] = (
    "libx264",
    [
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-crf", "26",
        "-threads", "2",
        "-pix_fmt", "yuv420p",
        "-g", str(DEFAULT_CAPTURE_FPS * 2),
    ],
)

_VIDEO_PROFILE_CACHE: Dict[Tuple[str, bool], Dict[str, Any]] = {}


def _subprocess_kwargs(low_priority: bool = True) -> Dict[str, Any]:
    if os.name != "nt":
        return {}
    flags = _FFMPEG_LOW_OVERHEAD_FLAGS if low_priority else _CREATE_NO_WINDOW
    return {"creationflags": flags}


def _detect_video_pipeline(ffmpeg_exe: str, allow_ddagrab: bool = True) -> Dict[str, Any]:
    """
    Подбирает наиболее лёгкий аппаратный видеокодек (NVENC / QSV / AMF / MediaFoundation)
    и способ захвата (DXGI ddagrab либо low-queue gdigrab) с безопасным fallback на CPU.
    """
    cache_key = (str(ffmpeg_exe or ""), bool(allow_ddagrab))
    cached = _VIDEO_PROFILE_CACHE.get(cache_key)
    if cached is not None:
        return {
            "encoder_name": cached["encoder_name"],
            "encoder_args": list(cached["encoder_args"]),
            "capture_mode": cached["capture_mode"],
            "fps": int(cached["fps"]),
        }

    enc_name, enc_args = _CPU_FALLBACK_ENCODER
    capture_mode = "gdigrab"
    can_probe_binary = bool(ffmpeg_exe) and Path(ffmpeg_exe).is_file()

    if can_probe_binary:
        kw = _subprocess_kwargs(low_priority=True)
        for cand_name, cand_args in _ENCODER_CANDIDATES:
            probe_cmd = [
                ffmpeg_exe,
                "-y",
                "-hide_banner",
                "-loglevel", "error",
                "-f", "lavfi",
                "-i", f"color=c=black:s=640x360:r={DEFAULT_CAPTURE_FPS}",
                "-frames:v", "2",
                *cand_args,
                "-f", "null",
                "-",
            ]
            try:
                res = subprocess.run(
                    probe_cmd,
                    capture_output=True,
                    text=True,
                    timeout=4.0,
                    shell=False,
                    **kw,
                )
                if res.returncode == 0:
                    enc_name = cand_name
                    enc_args = list(cand_args)
                    break
            except Exception:
                continue

        if allow_ddagrab:
            dda_probe = [
                ffmpeg_exe,
                "-y",
                "-hide_banner",
                "-loglevel", "error",
                "-f", "lavfi",
                "-i", f"ddagrab=framerate={DEFAULT_CAPTURE_FPS}:draw_mouse=1,hwdownload,format=bgra",
                "-frames:v", "2",
                *enc_args,
                "-f", "null",
                "-",
            ]
            try:
                res_dda = subprocess.run(
                    dda_probe,
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    shell=False,
                    **kw,
                )
                if res_dda.returncode == 0:
                    capture_mode = "ddagrab"
            except Exception:
                capture_mode = "gdigrab"

    profile = {
        "encoder_name": enc_name,
        "encoder_args": list(enc_args),
        "capture_mode": capture_mode,
        "fps": DEFAULT_CAPTURE_FPS,
    }
    _VIDEO_PROFILE_CACHE[cache_key] = profile
    logger.info(
        f"Выбран профиль записи клипов: capture={capture_mode}, encoder={enc_name}, fps={DEFAULT_CAPTURE_FPS}"
    )
    return {
        "encoder_name": enc_name,
        "encoder_args": list(enc_args),
        "capture_mode": capture_mode,
        "fps": DEFAULT_CAPTURE_FPS,
    }


def _build_capture_input_args(capture_mode: str, fps: int = DEFAULT_CAPTURE_FPS) -> List[str]:
    if capture_mode == "ddagrab":
        return [
            "-thread_queue_size", "64",
            "-f", "lavfi",
            "-i", f"ddagrab=framerate={int(fps)}:draw_mouse=1,hwdownload,format=bgra",
        ]
    return [
        "-thread_queue_size", "64",
        "-f", "gdigrab",
        "-framerate", str(int(fps)),
        "-draw_mouse", "1",
        "-i", "desktop",
    ]


def find_ffmpeg_executable() -> Optional[str]:
    """Ищет ffmpeg.exe во встроенной папке tools/ffmpeg, payload или в системном PATH."""
    for cand in (
        PROJECT_ROOT / "tools" / "ffmpeg" / "ffmpeg.exe",
        BASE_DIR / "tools" / "ffmpeg" / "ffmpeg.exe",
        PROJECT_ROOT / "installer" / "payload" / "ffmpeg" / "ffmpeg.exe",
    ):
        if cand.exists():
            return str(cand)
    found = shutil.which("ffmpeg")
    return found


def default_clips_output_dir() -> Path:
    return PROJECT_ROOT / "Clips"


def _open_wasapi_loopback_client(role: int = 0):
    """
    Инициализирует WASAPI Loopback для системного устройства вывода звука по указанной роли
    (0 = eConsole / игра и система, 2 = eCommunications / голосовой чат) в его нативном формате
    (без AUTOCONVERTPCM, чтобы 7.1/96kHz виртуальные устройства вроде SteelSeries Sonar не теряли звук).
    """
    import comtypes
    from comtypes import CLSCTX_ALL, COMMETHOD, CoCreateInstance, GUID, IUnknown
    from ctypes import POINTER, c_ubyte, c_uint32
    from pycaw.constants import CLSID_MMDeviceEnumerator
    from pycaw.pycaw import AudioUtilities, IAudioClient, IMMDeviceEnumerator

    class IAudioCaptureClient(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
        _methods_ = [
            COMMETHOD(
                [],
                ctypes.HRESULT,
                "GetBuffer",
                (["out"], POINTER(POINTER(c_ubyte)), "ppData"),
                (["out"], POINTER(c_uint32), "pNumFramesToRead"),
                (["out"], POINTER(ctypes.c_uint32), "pdwFlags"),
                (["out"], POINTER(ctypes.c_uint64), "pu64DevicePosition"),
                (["out"], POINTER(ctypes.c_uint64), "pu64QPCPosition"),
            ),
            COMMETHOD([], ctypes.HRESULT, "ReleaseBuffer", (["in"], c_uint32, "NumFramesRead")),
            COMMETHOD([], ctypes.HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "pNumFramesInNextPacket")),
        ]

    enm = CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, CLSCTX_ALL)
    dev = enm.GetDefaultAudioEndpoint(0, int(role))
    if dev is None:
        raise RuntimeError(f"Не найдено системное устройство вывода звука (role={role}).")
    wdev = AudioUtilities.CreateDevice(dev)
    dev_id = str(getattr(wdev, "id", "") or "")

    audio_client = dev.Activate(IAudioClient._iid_, CLSCTX_ALL, None).QueryInterface(IAudioClient)
    mix_ptr = audio_client.GetMixFormat()
    c = mix_ptr.contents
    rate = int(c.nSamplesPerSec)
    channels = int(c.nChannels)
    bits = int(c.wBitsPerSample)
    block_align = int(c.nBlockAlign) or (channels * max(1, bits // 8))

    is_float = c.wFormatTag == 3
    if c.wFormatTag == 65534 and int(c.cbSize) >= 22:
        raw_hdr = ctypes.string_at(ctypes.addressof(c), 18 + int(c.cbSize))
        if raw_hdr[24:28] == b"\x03\x00\x00\x00":
            is_float = True

    if is_float and bits == 32:
        sample_fmt = "f32le"
    elif bits == 32:
        sample_fmt = "s32le"
    elif bits == 24:
        sample_fmt = "s24le"
    else:
        sample_fmt = "s16le"

    audio_client.Initialize(0, _AUDCLNT_STREAMFLAGS_LOOPBACK, 2_000_000, 0, mix_ptr, None)
    cap_client = audio_client.GetService(IAudioCaptureClient._iid_).QueryInterface(IAudioCaptureClient)
    return comtypes, audio_client, cap_client, dev_id, sample_fmt, rate, channels, block_align


class WasapiLoopbackAudioPipe:
    """
    Захватывает системный звук Windows (WASAPI Loopback в нативном формате устройства)
    и передаёт непрерывный поток с заполнителем тишины в именованный канал FFmpeg.
    """

    def __init__(self, role: int = 0) -> None:
        self.role: int = int(role)
        self.pipe_name: str = f"\\\\.\\pipe\\noira_clip_aud_{uuid.uuid4().hex[:10]}"
        self.sample_fmt: str = "s16le"
        self.sample_rate: int = AUDIO_SAMPLE_RATE
        self.channels: int = AUDIO_CHANNELS
        self.block_align: int = AUDIO_BYTES_PER_FRAME
        self.device_id: str = ""
        self._stop_evt = threading.Event()
        self._ready_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._available = False
        self._error = ""
        self._pipe_handle: Any = None

    @property
    def is_available(self) -> bool:
        return self._available

    def start(self, init_timeout: float = 2.0) -> bool:
        if os.name != "nt":
            return False
        self._stop_evt.clear()
        self._ready_evt.clear()
        self._available = False
        self._error = ""
        self._thread = threading.Thread(target=self._run_loop, name="ClipWasapiAudio", daemon=True)
        self._thread.start()
        self._ready_evt.wait(timeout=max(0.5, float(init_timeout)))
        if not self._available:
            self.stop()
            return False
        return True

    def stop(self) -> None:
        self._stop_evt.set()
        if os.name == "nt":
            # Если ConnectNamedPipe ждёт клиента (например, FFmpeg завершился до подключения или в тестах),
            # быстрое открытие канала мгновенно разблокирует серверный конец без ожидания.
            try:
                k32 = ctypes.windll.kernel32
                GENERIC_READ = 0x80000000
                OPEN_EXISTING = 3
                INVALID_HANDLE = ctypes.c_void_p(-1).value
                h_wake = k32.CreateFileW(self.pipe_name, GENERIC_READ, 0, None, OPEN_EXISTING, 0, None)
                if h_wake and h_wake != INVALID_HANDLE:
                    k32.CloseHandle(h_wake)
            except Exception:
                pass
        th = self._thread
        self._thread = None
        if th is not None and th.is_alive():
            th.join(timeout=2.0)

    def _run_loop(self) -> None:
        import ctypes.wintypes as wt

        k32 = ctypes.windll.kernel32
        PIPE_ACCESS_OUTBOUND = 0x00000002
        PIPE_TYPE_BYTE = 0x00000000
        PIPE_WAIT = 0x00000000
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
        ERROR_PIPE_CONNECTED = 535

        k32.CreateNamedPipeW.restype = wt.HANDLE
        k32.WriteFile.argtypes = [
            wt.HANDLE,
            ctypes.c_void_p,
            wt.DWORD,
            ctypes.POINTER(wt.DWORD),
            ctypes.c_void_p,
        ]
        k32.WriteFile.restype = wt.BOOL

        h_pipe = k32.CreateNamedPipeW(
            self.pipe_name,
            PIPE_ACCESS_OUTBOUND,
            PIPE_TYPE_BYTE | PIPE_WAIT,
            1,
            65536,
            65536,
            0,
            None,
        )
        if not h_pipe or h_pipe == INVALID_HANDLE_VALUE:
            self._error = f"CreateNamedPipeW error={ctypes.GetLastError()}"
            self._ready_evt.set()
            return

        self._pipe_handle = h_pipe
        comtypes_mod = None
        co_inited = False
        audio_client = None
        cap_client = None

        try:
            import comtypes

            comtypes_mod = comtypes
            comtypes.CoInitialize()
            co_inited = True
            _, audio_client, cap_client, dev_id, sfmt, srate, sch, sbalign = _open_wasapi_loopback_client(self.role)
            self.device_id = dev_id
            self.sample_fmt = sfmt
            self.sample_rate = srate
            self.channels = sch
            self.block_align = sbalign
            self._available = True
        except Exception as exc:
            self._error = str(exc)
            logger.debug(f"WASAPI loopback unavailable, recording video without audio: {exc}")
            self._available = False
            self._ready_evt.set()
            try:
                k32.CloseHandle(h_pipe)
            except Exception:
                pass
            self._pipe_handle = None
            if co_inited and comtypes_mod is not None:
                try:
                    comtypes_mod.CoUninitialize()
                except Exception:
                    pass
            return

        self._ready_evt.set()

        try:
            if not k32.ConnectNamedPipe(h_pipe, None):
                err = ctypes.GetLastError()
                if err != ERROR_PIPE_CONNECTED:
                    return

            if self._stop_evt.is_set():
                return

            audio_client.Start()
            t0 = time.monotonic()
            frames_written = 0
            written_dword = wt.DWORD(0)

            while not self._stop_evt.is_set():
                chunks: List[bytes] = []
                try:
                    while True:
                        pkt_frames = cap_client.GetNextPacketSize()
                        if not pkt_frames:
                            break
                        data_ptr, num_frames, buf_flags, _, _ = cap_client.GetBuffer()
                        try:
                            n = int(num_frames)
                            if n > 0:
                                nbytes = n * self.block_align
                                if (int(buf_flags) & _AUDCLNT_BUFFERFLAGS_SILENT) or not data_ptr:
                                    chunks.append(b"\x00" * nbytes)
                                else:
                                    chunks.append(ctypes.string_at(data_ptr, nbytes))
                                frames_written += n
                        finally:
                            cap_client.ReleaseBuffer(num_frames)
                except Exception:
                    # При смене аудиовыхода (AUDCLNT_E_DEVICE_INVALIDATED) пробуем переподключиться без разрыва пайпа
                    try:
                        if audio_client is not None:
                            audio_client.Stop()
                    except Exception:
                        pass
                    try:
                        _, audio_client, cap_client, dev_id, sfmt, srate, sch, sbalign = _open_wasapi_loopback_client(self.role)
                        self.device_id = dev_id
                        self.sample_fmt = sfmt
                        self.sample_rate = srate
                        self.channels = sch
                        self.block_align = sbalign
                        audio_client.Start()
                    except Exception:
                        audio_client = None
                        cap_client = None

                # WASAPI Loopback не выдаёт пакеты при полной тишине — дополняем по часам,
                # чтобы звук не отставал от видео и не блокировал FFmpeg.
                target_frames = int((time.monotonic() - t0) * self.sample_rate)
                if target_frames > frames_written:
                    deficit = min(target_frames - frames_written, self.sample_rate // 4)
                    chunks.append(b"\x00" * (deficit * self.block_align))
                    frames_written += deficit

                if chunks:
                    payload = b"".join(chunks)
                    buf = (ctypes.c_ubyte * len(payload)).from_buffer_copy(payload)
                    ok = k32.WriteFile(h_pipe, ctypes.byref(buf), len(payload), ctypes.byref(written_dword), None)
                    if not ok:
                        break

                time.sleep(0.02)
        except Exception as exc:
            logger.debug(f"WASAPI loopback stream ended: {exc}")
        finally:
            if audio_client is not None:
                try:
                    audio_client.Stop()
                except Exception:
                    pass
            try:
                k32.DisconnectNamedPipe(h_pipe)
            except Exception:
                pass
            try:
                k32.CloseHandle(h_pipe)
            except Exception:
                pass
            self._pipe_handle = None
            if co_inited and comtypes_mod is not None:
                try:
                    comtypes_mod.CoUninitialize()
                except Exception:
                    pass


def _create_audio_pipe(role: int = 0) -> Optional[WasapiLoopbackAudioPipe]:
    """Создаёт и инициализирует WASAPI Loopback аудио-пайп (или None, если недоступен)."""
    pipe = WasapiLoopbackAudioPipe(role=role)
    if pipe.start():
        return pipe
    return None


def _create_secondary_audio_pipe(primary_pipe: Optional[Any]) -> Optional[WasapiLoopbackAudioPipe]:
    """
    Если устройство связи (eCommunications, например SteelSeries Sonar - Chat)
    отличается от основного (eConsole / игра), открывает второй loopback-канал.
    """
    primary_dev_id = str(getattr(primary_pipe, "device_id", "") or "").strip()
    if not primary_dev_id:
        return None
    sec = WasapiLoopbackAudioPipe(role=2)
    if not sec.start():
        return None
    if not sec.device_id or sec.device_id == primary_dev_id:
        sec.stop()
        return None
    return sec


def _append_audio_args(cmd: List[str], audio_pipe: Optional[Any], audio_pipe2: Optional[Any]) -> None:
    if audio_pipe is None:
        return
    pipes = [audio_pipe] + ([audio_pipe2] if audio_pipe2 is not None else [])
    for p in pipes:
        cmd.extend([
            "-thread_queue_size", "256",
            "-f", str(getattr(p, "sample_fmt", "s16le")),
            "-ar", str(int(getattr(p, "sample_rate", AUDIO_SAMPLE_RATE))),
            "-ac", str(int(getattr(p, "channels", AUDIO_CHANNELS))),
            "-i", p.pipe_name,
        ])
    if len(pipes) == 1:
        cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])
    else:
        cmd.extend([
            "-filter_complex", "[1:a][2:a]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[aout]",
            "-map", "0:v:0",
            "-map", "[aout]",
        ])


class ReplayClipRecorder:
    """Управляет кольцевым буфером сегментов FFmpeg и экспортом клипов в MP4 со звуком."""

    def __init__(self, ring_dir: Optional[Path] = None, output_dir: Optional[Path] = None) -> None:
        self.ring_dir = Path(ring_dir) if ring_dir else (Path(tempfile.gettempdir()) / "noiralimai_clips_ring")
        self.output_dir = Path(output_dir) if output_dir else default_clips_output_dir()
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen] = None
        self._audio_pipe: Optional[WasapiLoopbackAudioPipe] = None
        self._audio_pipe2: Optional[WasapiLoopbackAudioPipe] = None
        self._buffer_segment_sec: int = 20
        self._buffer_has_audio: bool = False
        self._capture_mode: str = "gdigrab"
        self._encoder_name: str = "libx264"
        self._ddagrab_disabled: bool = False
        self._stopped_by_user: bool = False

    def is_running(self) -> bool:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            if not running and self._proc is not None and self._capture_mode == "ddagrab":
                self._ddagrab_disabled = True
            return running

    def start_buffer(self, segment_sec: int = 20, wrap_count: int = 4) -> Tuple[bool, str]:
        ffmpeg_exe = find_ffmpeg_executable()
        if not ffmpeg_exe:
            return False, "FFmpeg не найден (установите через NoiraLimai_Setup.exe или добавьте в PATH)."

        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return True, "Кольцевой буфер клипов уже запущен."

            self._stopped_by_user = False
            self.ring_dir.mkdir(parents=True, exist_ok=True)
            for old_f in (*self.ring_dir.glob("seg_*.mp4"), *self.ring_dir.glob("seg_*.ts")):
                try:
                    old_f.unlink()
                except Exception:
                    pass

            seg_sec = max(10, int(segment_sec))
            self._buffer_segment_sec = seg_sec
            audio_pipe = _create_audio_pipe()
            audio_pipe2 = _create_secondary_audio_pipe(audio_pipe)
            has_audio = audio_pipe is not None
            self._buffer_has_audio = has_audio

            profile = _detect_video_pipeline(ffmpeg_exe, allow_ddagrab=not self._ddagrab_disabled)
            self._capture_mode = profile["capture_mode"]
            self._encoder_name = profile["encoder_name"]
            fps = int(profile["fps"])

            pattern = str(self.ring_dir / "seg_%03d.ts")
            cmd = [
                ffmpeg_exe,
                "-y",
                *_build_capture_input_args(self._capture_mode, fps=fps),
            ]
            _append_audio_args(cmd, audio_pipe, audio_pipe2)
            cmd.extend(profile["encoder_args"])
            if audio_pipe is not None:
                cmd.extend([
                    "-c:a", "aac",
                    "-b:a", "160k",
                    "-ac", str(AUDIO_CHANNELS),
                    "-ar", str(AUDIO_SAMPLE_RATE),
                ])
            cmd.extend([
                "-f", "segment",
                "-segment_format", "mpegts",
                "-segment_time", str(seg_sec),
                "-segment_wrap", str(max(2, int(wrap_count))),
                "-reset_timestamps", "1",
                pattern,
            ])

            kw = _subprocess_kwargs(low_priority=True)
            try:
                self._proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    **kw,
                )
                self._audio_pipe = audio_pipe
                self._audio_pipe2 = audio_pipe2
                audio_note = " со звуком системы" if has_audio else " (без аудиопотока)"
                return (
                    True,
                    f"Буфер клипов запущен ({self._capture_mode}/{self._encoder_name}, {fps} FPS){audio_note} (~{seg_sec * wrap_count} сек).",
                )
            except Exception as exc:
                self._proc = None
                self._buffer_has_audio = False
                if audio_pipe is not None:
                    audio_pipe.stop()
                if audio_pipe2 is not None:
                    audio_pipe2.stop()
                return False, f"Не удалось запустить буфер клипов: {exc}"

    def stop_buffer(self) -> Tuple[bool, str]:
        with self._lock:
            self._stopped_by_user = True
            proc = self._proc
            audio_pipe = self._audio_pipe
            audio_pipe2 = self._audio_pipe2
            self._proc = None
            self._audio_pipe = None
            self._audio_pipe2 = None
        if proc is None:
            if audio_pipe is not None:
                audio_pipe.stop()
            if audio_pipe2 is not None:
                audio_pipe2.stop()
            return True, "Буфер клипов уже остановлен."
        try:
            if audio_pipe is not None:
                audio_pipe.stop()
            if audio_pipe2 is not None:
                audio_pipe2.stop()
            if proc.poll() is None:
                try:
                    if proc.stdin:
                        proc.stdin.write(b"q\n")
                        proc.stdin.flush()
                except Exception:
                    pass
            if proc.poll() is None:
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            return True, "Буфер клипов остановлен."
        except Exception as exc:
            return False, f"Ошибка остановки буфера клипов: {exc}"

    def _recent_segments(self) -> List[Path]:
        if not self.ring_dir.exists():
            return []
        segs = [
            p for p in (*self.ring_dir.glob("seg_*.ts"), *self.ring_dir.glob("seg_*.mp4"))
            if p.is_file() and p.stat().st_size > 1024
        ]
        segs.sort(key=lambda p: p.stat().st_mtime)
        return segs

    def save_clip(self, duration_sec: int = 30) -> Tuple[bool, Optional[Path], str]:
        """
        Сохраняет клип со звуком в output_dir:
        - Если кольцевой буфер активен и в нём есть сегменты — склеивает последние сегменты без перекодирования.
        - Иначе записывает короткий прямой клип (fallback) длиной min(duration_sec, 15) сек.
        """
        ffmpeg_exe = find_ffmpeg_executable()
        if not ffmpeg_exe:
            return False, None, "FFmpeg не найден (необходимо для сохранения клипа)."

        self.output_dir.mkdir(parents=True, exist_ok=True)
        out_path = self.output_dir / f"noira_clip_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
        segs = self._recent_segments()

        kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        if segs:
            seg_sec = max(10, int(self._buffer_segment_sec or 20))
            need_segs = max(2, min(len(segs), math.ceil(max(10, int(duration_sec or 30)) / seg_sec) + 1))
            chosen = segs[-need_segs:]
            concat_file = self.ring_dir / "concat_list.txt"
            concat_lines = [f"file '{p.as_posix().replace(chr(39), chr(39) * 2)}'" for p in chosen]
            concat_file.write_text("\n".join(concat_lines), encoding="utf-8")

            base_cmd = [
                ffmpeg_exe,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(concat_file),
                "-c", "copy",
            ]
            # Для MPEG-TS с AAC необходим фильтр aac_adtstoasc при копировании в MP4
            has_ts_audio = self._buffer_has_audio and any(p.suffix.lower() == ".ts" for p in chosen)
            cmds_to_try: List[List[str]] = []
            if has_ts_audio:
                cmds_to_try.append(base_cmd + ["-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", str(out_path)])
            cmds_to_try.append(base_cmd + ["-movflags", "+faststart", str(out_path)])

            last_rc = 1
            for cmd in cmds_to_try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, shell=False, **kw)
                last_rc = res.returncode
                if res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 1024:
                    return True, out_path, f"Клип сохранён из буфера: {out_path}"
            return False, None, f"FFmpeg не смог собрать MP4-клип (код {last_rc})."

        # Прямая быстрая запись экрана + звука (когда кольцевой буфер был выключен)
        rec_sec = max(5, min(int(duration_sec or 10), 15))
        audio_pipe = _create_audio_pipe()
        audio_pipe2 = _create_secondary_audio_pipe(audio_pipe)
        profile = _detect_video_pipeline(ffmpeg_exe, allow_ddagrab=not self._ddagrab_disabled)
        fps = int(profile["fps"])
        kw_low = _subprocess_kwargs(low_priority=True)
        cmd_direct = [
            ffmpeg_exe,
            "-y",
            *_build_capture_input_args(profile["capture_mode"], fps=fps),
        ]
        _append_audio_args(cmd_direct, audio_pipe, audio_pipe2)
        cmd_direct.extend([
            "-t", str(rec_sec),
            *profile["encoder_args"],
        ])
        if audio_pipe is not None:
            cmd_direct.extend([
                "-c:a", "aac",
                "-b:a", "160k",
                "-ac", str(AUDIO_CHANNELS),
                "-ar", str(AUDIO_SAMPLE_RATE),
            ])
        cmd_direct.extend([
            "-movflags", "+faststart",
            str(out_path),
        ])
        try:
            res = subprocess.run(cmd_direct, capture_output=True, text=True, timeout=rec_sec + 15, shell=False, **kw_low)
            if res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 1024:
                return True, out_path, f"Записан новый клип ({rec_sec} сек): {out_path}"
            return False, None, f"FFmpeg не смог записать клип (код {res.returncode})."
        except Exception as exc:
            return False, None, f"Ошибка записи клипа: {exc}"
        finally:
            if audio_pipe is not None:
                audio_pipe.stop()
            if audio_pipe2 is not None:
                audio_pipe2.stop()


global_clip_recorder = ReplayClipRecorder()
