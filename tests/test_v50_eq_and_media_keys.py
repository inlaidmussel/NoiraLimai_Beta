import sys
from pathlib import Path

import numpy as np
from PySide6.QtWidgets import QApplication

ASSISTANT_DIR = Path(__file__).resolve().parent.parent / "Assistant"
if str(ASSISTANT_DIR) not in sys.path:
    sys.path.insert(0, str(ASSISTANT_DIR))

from hud_widget import BeatBarsWidget, _DynamicIslandCapsule, compute_7band_fft
from media_keys_bridge import (
    APPCOMMAND_MEDIA_NEXTTRACK,
    APPCOMMAND_MEDIA_PLAY_PAUSE,
    APPCOMMAND_MEDIA_PREVIOUSTRACK,
    GlobalMediaKeyHook,
    WindowsSMTCBridge,
    parse_wm_appcommand,
)


def _app() -> QApplication:
    app = QApplication.instance()
    return app if app is not None else QApplication([])


def test_compute_7band_fft_perceptual_tilt_and_agc():
    sr = 44100
    t = np.linspace(0.0, 2048 / sr, 2048, endpoint=False, dtype=np.float32)
    # Типичный музыкальный баланс: громкий бас (65 Гц), средний вокал (800 Гц), тихие хай-хэты (8 кГц)
    sig = (
        0.70 * np.sin(2 * np.pi * 65.0 * t)
        + 0.22 * np.sin(2 * np.pi * 800.0 * t)
        + 0.10 * np.sin(2 * np.pi * 8000.0 * t)
    )
    agc = {"peak": 0.25, "ts": 0.0}
    bands = compute_7band_fft(sig, sample_rate=sr, agc_state=agc)
    assert len(bands) == 7
    assert all(0.16 <= v <= 1.0 for v in bands)
    # Бас (полоса 0), вокал (полоса 3) и хай-хэты (полоса 6) должны все заметно подниматься
    assert bands[0] > 0.55
    assert bands[3] > 0.45
    assert bands[6] > 0.35

    # Проверка AGC на тихом сигнале: со временем (или при новом agc) тихий трек тоже даёт живую амплитуду
    quiet_agc = {"peak": 0.06, "ts": 0.0}
    quiet_bands = compute_7band_fft(sig * 0.15, sample_rate=sr, agc_state=quiet_agc)
    assert quiet_bands[0] > 0.45


def test_hud_7_bars_and_media_keys_bridge():
    _app()
    bars = BeatBarsWidget()
    assert bars._num_bars == 7
    assert len(bars._heights) == 7
    bars.step(True, peak=0.7, bands=[0.9, 0.8, 0.7, 0.65, 0.6, 0.55, 0.5])
    assert all(h > 0.20 for h in bars._heights)

    cap = _DynamicIslandCapsule()
    assert len(cap._bars) == 7
    cap.set_music_state(True, True, "Bass Track", "Artist")
    cap.tick_animation(peak=0.8, bands=[0.9, 0.85, 0.75, 0.7, 0.6, 0.55, 0.5])
    assert all(b > 0.20 for b in cap._bars)

    assert parse_wm_appcommand(APPCOMMAND_MEDIA_PREVIOUSTRACK << 16) == "prev"
    assert parse_wm_appcommand(APPCOMMAND_MEDIA_PLAY_PAUSE << 16) == "play_pause"
    assert parse_wm_appcommand(APPCOMMAND_MEDIA_NEXTTRACK << 16) == "next"
    assert parse_wm_appcommand(99 << 16) is None

    hook = GlobalMediaKeyHook(is_active_cb=lambda: False)
    hook.uninstall()
    smtc = WindowsSMTCBridge()
    smtc.update_state("playing", "Track", "Artist")


def test_global_media_key_hook_64bit_install_and_queued_dispatch():
    import os

    app = _app()
    received: list[str] = []
    hook = GlobalMediaKeyHook(is_active_cb=lambda: True)
    hook.prev_pressed.connect(lambda: received.append("prev"))
    hook.play_pause_pressed.connect(lambda: received.append("play_pause"))
    hook.next_pressed.connect(lambda: received.append("next"))

    # Queue must dispatch asynchronously via _drain_queue, never synchronously inside the hook callback
    hook._enqueue_cmd("prev")
    hook._enqueue_cmd("play_pause")
    hook._enqueue_cmd("next")
    assert received == []
    hook._drain_queue()
    assert received == ["prev", "play_pause", "next"]

    if os.name == "nt":
        assert hook.install() is True, f"Hook install failed, last_error={hook.last_error}"
        assert hook.last_error == 0
        assert (hook.hook_active or hook.raw_input_active or hook.hotkey_active) is True
        hook.uninstall()
        assert hook.hook_active is False
        assert hook.raw_input_active is False
        assert hook.hotkey_active is False
    app.processEvents()


def test_hid_consumer_report_parsing_and_multichannel_debounce():
    from media_keys_bridge import (
        HID_USAGE_CONSUMER_NEXT,
        HID_USAGE_CONSUMER_PLAY_PAUSE,
        HID_USAGE_CONSUMER_PREV,
        parse_hid_consumer_report,
        parse_hid_consumer_usage,
    )

    _app()
    assert parse_hid_consumer_usage(HID_USAGE_CONSUMER_PREV) == "prev"
    assert parse_hid_consumer_usage(HID_USAGE_CONSUMER_PLAY_PAUSE) == "play_pause"
    assert parse_hid_consumer_usage(HID_USAGE_CONSUMER_NEXT) == "next"
    assert parse_hid_consumer_usage(0x00E9) is None  # Volume Up must not skip tracks

    # 2-byte and 3-byte HID Consumer reports (with report ID)
    assert parse_hid_consumer_report(bytes([0xCD, 0x00])) == "play_pause"
    assert parse_hid_consumer_report(bytes([0x03, 0xB5, 0x00])) == "next"
    assert parse_hid_consumer_report(bytes([0x01, 0xB6, 0x00, 0x00])) == "prev"
    assert parse_hid_consumer_report(bytes([0x03, 0x00, 0x00])) is None

    # Simultaneous duplicate command from WH_KEYBOARD_LL + RawInput + HotKey must emit ONCE
    received: list[str] = []
    hook = GlobalMediaKeyHook(is_active_cb=lambda: True)
    hook.next_pressed.connect(lambda: received.append("next"))
    hook._enqueue_cmd("next")
    hook._enqueue_cmd("next")
    hook._enqueue_cmd("next")
    hook._drain_queue()
    assert received == ["next"]
