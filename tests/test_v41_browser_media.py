"""Unit- и интеграционные тесты NoiraLimai v4.1: команда «включи в браузере <домен/категория> <запрос>»."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = ROOT_DIR / "Assistant"
SHARED_DIR = ROOT_DIR / "shared"
for p in (str(ROOT_DIR), str(ASSISTANT_DIR), str(SHARED_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


def test_parse_youtube_and_pornhub_browser_commands():
    from shared.browser_media_launcher import BrowserMediaLauncher

    launcher = BrowserMediaLauncher()

    yt = launcher.parse("включи в браузере ютуб видео катархонт")
    assert yt is not None
    assert yt["site_key"] == "youtube"
    assert yt["domain"] == "youtube.com"
    assert yt["search_query"] == "катархонт"

    ph = launcher.parse("включи в браузере порно свити фокс")
    assert ph is not None
    assert ph["site_key"] == "pornhub"
    assert ph["domain"] == "pornhub.com"
    assert ph["search_query"] == "свити фокс"

    tw = launcher.parse("открой в браузере twitch.tv симпл кс")
    assert tw is not None
    assert tw["site_key"] == "twitch"
    assert tw["domain"] == "twitch.tv"
    assert tw["search_query"] == "симпл кс"


def test_resolve_first_youtube_video_and_fallback_to_search():
    import shared.browser_media_launcher as bml_mod

    launcher = bml_mod.BrowserMediaLauncher()
    parsed = launcher.parse("включи в браузере ютуб видео катархонт")
    assert parsed is not None

    # 1. Прямая ссылка на 1-е найденное видео
    with patch.object(
        bml_mod,
        "_fetch_text",
        return_value='... "videoId":"dQw4w9WgXcQ" ...',
    ), patch.object(bml_mod.webbrowser, "open", return_value=True) as mock_open:
        res = launcher.execute("включи в браузере ютуб видео катархонт")
    assert res is not None
    assert res["is_direct"] is True
    assert res["url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    mock_open.assert_called_once_with("https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    # 2. Мгновенный откат на страницу поиска площадки при недоступности HTTP
    with patch.object(
        bml_mod,
        "_fetch_text",
        side_effect=RuntimeError("timeout"),
    ), patch.object(bml_mod.webbrowser, "open", return_value=True) as mock_open2:
        res2 = launcher.execute("включи в браузере ютуб видео катархонт")
    assert res2 is not None
    assert res2["is_direct"] is False
    assert res2["url"].startswith("https://www.youtube.com/results?search_query=")
    mock_open2.assert_called_once()


def test_ai_fallback_domain_resolution():
    import shared.browser_media_launcher as bml_mod

    launcher = bml_mod.BrowserMediaLauncher()

    with patch.object(
        bml_mod,
        "_resolve_duckduckgo_site_first",
        return_value="https://shikimori.one/animes/16498-shingeki-no-kyojin",
    ), patch.object(bml_mod.webbrowser, "open", return_value=True):
        res = launcher.execute(
            "включи в браузере на энциклопедии шикимори атака титанов",
            ai_fallback_fn=lambda rem: {"domain": "shikimori.one", "search_query": "атака титанов"},
        )

    assert res is not None
    assert res["used_ai"] is True
    assert res["domain"] == "shikimori.one"
    assert res["url"] == "https://shikimori.one/animes/16498-shingeki-no-kyojin"
    assert res["is_direct"] is True


def test_backend_pipeline_routes_browser_media_before_discord_and_url(tmp_path):
    import backend_engine as be_mod
    import custom_commands as cc_mod
    import shared.browser_media_launcher as bml_mod

    fake_settings = MagicMock()
    fake_settings.get_ai_settings.return_value = {"ai_engine": "gemini"}
    core = be_mod.AssistantAICore(fake_settings, MagicMock(), MagicMock())
    core.todo_service.parse_and_create_from_query = MagicMock(return_value=None)
    core.scenario_manager.find_scenario = MagicMock(return_value=None)

    fake_cc = MagicMock()
    fake_cc.match_query.return_value = None

    with patch.object(cc_mod, "global_custom_commands", fake_cc), patch.object(
        bml_mod, "_fetch_text", return_value='"videoId":"abcDEF12345"'
    ), patch.object(bml_mod.webbrowser, "open", return_value=True) as mock_open, patch.object(
        core, "_process_discord_intent", side_effect=AssertionError("Discord must not intercept!")
    ):
        res = core._execute_query_pipeline("включи в браузере ютуб видео катархонт", gemini_api_key=None)

    assert res["intent"] == "BROWSER_MEDIA_PLAY"
    assert res["action_result"]["url"] == "https://www.youtube.com/watch?v=abcDEF12345"
    assert "YouTube" in res["text"]
    mock_open.assert_called_once_with("https://www.youtube.com/watch?v=abcDEF12345")
