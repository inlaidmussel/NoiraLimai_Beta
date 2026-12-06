# NoiraLimai PC Control (v3.0)

Персональная система автоматизации и управления Windows-ПК с десктопным интерфейсом на PySide6, гибридным ИИ-движком (**Локальная LLM «Limai» 1–3B** + **Google Gemini API** с умной балансировкой CPU/GPU), встроенным YouTube-загрузчиком (`MP4`/`MP3`), MP3-плеером с плейлистами, центром из 37 уникальных утилит + 1-клик пакетом базового софта Windows, голосовым режимом Hands-Free + локальным синтезом речи (`Coqui XTTS-v2` / `Edge-TTS`), автономным Telegram Userbot (`Telethon`) и Discord-ботом (`discord.py` — музыка, импорт Spotify/Яндекс.Музыки, голосовой ассистент, запись клипов и веб-стриминг экрана).

> [!IMPORTANT]
> - **Поддерживаемая ОС:** Приложение тестировалось **только на Windows 10**. Windows 11 и Linux официально не поддерживаются.
> - **Синтез речи (TTS) и локальная LLM (Limai):** Для ускорения на GPU рекомендуется видеокарта NVIDIA (CUDA); при высокой нагрузке на GPU или его отсутствии Limai автоматически переключается на CPU.

---

## Что нового в v3.0 (и v2.2)

- **Локальная LLM «Limai» (Qwen2.5-1.5B / 3B-Instruct GGUF) + переключатель в шапке (`shared/local_llm.py`, `Assistant/app.py`)**:
  - Архитектура «помощника»: быстрые локальные команды и пользовательские макросы выполняются мгновенно (`0 мс`), а к активной LLM (Limai или Gemini) запрос передаётся только при отсутствии прямого совпадения для классификации намерений, работы с файлами ПК (поиск / чтение / создание) или свободного диалога + озвучки через Noira TTS.
  - Интерактивный переключатель **«🧠 Limai / ✨ Gemini»** с живым индикатором готовности прямо в шапке окна и в установщике `NoiraLimai_Setup.exe` (опциональный компонент скачивания модели).
  - Умная балансировка CPU/GPU (`psutil` + `pynvml`/`nvidia-smi`) и отдельная вкладка/фильтр **«🧠 Логи LLM (Limai / Gemini)»** в Настройках.
- **YouTube Загрузчик (`Assistant/youtube_downloader.py`, `Assistant/youtube_downloader_view.py`)**:
  - Скачивание видео/плейлистов в **MP4** или **MP3** (`yt-dlp` + FFmpeg, `shell=False`) в `<Корень Ноиры>/downloaded_youtube/`.
- **Встроенный MP3-плеер Ноиры (`Assistant/local_music_player.py`, `Assistant/music_player_view.py`)**:
  - Собственные локальные плейлисты (`local_playlists.json`), импорт из `downloaded_youtube/`, независимый ползунок громкости, перемотка, Shuffle/Repeat и управление голосом (*«включи мой плеер»*, *«следующий трек»*, *«громкость плеера 30»*).
- **37 уникальных утилит + 1-клик пакет для чистой Windows (`Assistant/utilities_manager.py`, `Assistant/utilities_view.py`)**:
  - Расширенный каталог без дубликатов по 9 категориям и мастер 1-клик установки 13 базовых программ (Chrome, AyuGram, Steam, Epic Games, Spotify, Яндекс Музыка, Discord, Happ, Logitech G HUB, ASUS GlideX, Ubisoft Connect, NVIDIA App, GitHub Desktop).
- **Обновлённая База знаний FAQ (`Assistant/settings_view.py`)** и **улучшения v2.2**:
  - Клипы `Clips/` с нативным многоканальным WASAPI-звуком (включая SteelSeries Sonar + голосовой чат Discord) и сниженной до 20 FPS нагрузкой на CPU; импорт до 150 треков из Spotify / Яндекс.Музыки.

---

## Что нового в v2.1

- **Умный комплексный инсталлятор (`NoiraLimai_Setup.exe`, `installer/NoiraLimai_Setup.cs`)**:
  - Перед установкой **проверяет систему** (Visual C++ 2015–2022 x64, Python 3.11–3.14, виртуальные окружения `.venv` и `.venv_tts`, зависимости из `requirements.txt` и `requirements-tts.txt`, наличие GPU NVIDIA, FFmpeg, голосовых весов `XTTS-v2` / `Silero v4`, патч DAVE и `.env`) и **устанавливает только недостающие компоненты**.
  - Поддерживает **полную оффлайн-установку** из локального каталога `installer/payload/` (`vc_redist.x64.exe`, `python-3.14.0-amd64.exe`, кэш `.whl`-пакетов, `ffmpeg.exe` и голоса Ноиры) и автоматический переход на зеркала PyPI при проблемах с соединением.
  - Поддерживает диагностический CLI-режим: `NoiraLimai_Setup.exe --check --json` и тихую установку `NoiraLimai_Setup.exe --silent`.
  - В комплекте скрипт сборки переносимого дистрибутива: `installer/build_installer.ps1`.
- **Оффлайн распознавание речи (`Faster-Whisper` в `Assistant/voice_io.py`)**:
  - Локальная транскрибация команд в памяти без задержек и внешнего API (`tiny`/`base`/`small`/`medium`) с выбором движка (`auto` / `faster_whisper` / `google` / `vosk`) в «Настройках».
- **Конструктор своих голосовых команд (`Assistant/custom_commands.py`, вкладка «Команды и профили»)**:
  - Создание пользовательских триггеров («Когда я скажу…») с привязкой к сценарию, приложению, URL, горячим клавишам, Discord-плееру, клипу или готовому ответу (`custom_commands.json`).
- **Гибкие авто-режимы ПК (`Assistant/profiles_service.py`, `Assistant/automation_hub_view.py`)**:
  - Создание, переименование и удаление своих профилей, выбор программ-триггеров прямо из списка запущенных процессов, расписание по времени и логика `Процесс ИЛИ время` / `Процесс И время`.
  - Реальные системные действия (с автоматическим откатом при выходе): переключение схемы электропитания Windows (`powercfg`), высокий приоритет CPU (`High`) для игр/программ, фоновая очистка ОЗУ, включение/отключение буфера клипов, закрытие лишнего фона, автозапуск нужных приложений/URL, громкость Windows, приглушение браузеров, сценарии и озвучка Ноиры + голосовые команды (`«включи игровой режим»`, `«отключи профиль»`).
- **Оптимизированная запись клипов-откатов со звуком ПК (`Assistant/clip_recorder.py`)**:
  - Кольцевая буферная запись экрана с системным звуком (WASAPI Loopback, синхронизированный PCM-поток) и аппаратным ускорением (`h264_nvenc` / `h264_qsv` / `h264_amf` / `h264_mf` MediaFoundation) + `ddagrab` / `gdigrab` с пониженным приоритетом `BELOW_NORMAL`, чтобы не просаживать FPS в играх.
  - Мгновенное сохранение MP4 по команде `«сохрани клип»` / `«сохрани момент за 45 секунд»`.
- **Умный клик по экрану / Vision (`Assistant/screen_agent.py`, блок `SMART_CLICK`)**:
  - Одиночный, двойной и правый клик по элементам экрана (`«нажми 2 раза на ...»`, `«нажми правой кнопкой мыши на ...»`) с распознаванием транслитерации/русских названий приложений (`Спотифай` -> `Spotify`, `Стим` -> `Steam`) на базе UIA -> WinOCR -> Gemini Vision.
- **Клонирование голоса по `.wav` и прогрев кэша XTTS-v2 (`shared/local_xtts.py`, `shared/xtts_worker_server.py`)**:
  - Поддержка пользовательского `.wav`-референса из папки `voices/custom` и фоновый прогрев частых коротких ответов.
- **Импорт плейлистов Spotify / Яндекс.Музыки и `!addtrack` (`discordbot/playlist_manager.py`, `discordbot/music_player.py`)**:
  - Загрузка треков по URL плейлистов в Discord и мгновенное сохранение текущего трека (`!addtrack`, «добавь трек в плейлист»).
- **Монитор телеметрии и алертов (`Assistant/telemetry_alerts.py`)**:
  - Неблокирующие уведомления о перегреве CPU/GPU, малом остатке места на диске C: и состоянии подключения к сети с защитой cooldown.
- **Доктор системы и проверка релизов GitHub (`Assistant/system_doctor.py`)**:
  - Комплексная самодиагностика (`«доктор системы»`) всех модулей и проверка обновлений (`«проверь обновления»`).
- **Нативный лаунчер с изолированным окном загрузки (`Assistant/NoiraLimai.exe`, `Assistant/NoiraLimai_Launcher.cs`)**:
  - Запуск под именем и иконкой **NoiraLimai** (вместо `Python`), отдельный лёгкий процесс заставки (`--noira-splash`) до появления главного окна, быстрый отложенный старт фоновых проверок (`voice_listener`, `utilities_view`, `live_console_widget`) и защита PyTorch от повторного сбоя в `voice_listener.py`.

---

## Что нового в v2.0

- **Локальный TTS (`Coqui XTTS-v2`)**: изолированный локальный HTTP-воркер (`shared/xtts_worker_server.py`, `shared/local_xtts.py`) с поддержкой GPU (`cuda` / fallback `cpu`), настраиваемой скоростью речи и SHA-256 WAV-кэшированием частых коротких ответов (`tts_cache/`).
- **Hands-Free голосовой режим (`voice_listener.py`, `voice_io.py`)**: детектор речи Silero VAD + локальный wake-word (`noira_ru` / `openWakeWord`), Barge-in прерывание речи, автоматическое сжатие ответов в голосовом режиме и подробные пошаговые ответы в текстовом режиме.
- **Сценарии и управление окнами (`scenario_manager.py`, `app_manager.py`)**: голосовой запуск сценариев автоматизации, поддержка команд открытия/закрытия игр (Steam/UAC/дочерние процессы) и клиентов мессенджеров (`Telegram`, `AyuGram`, `Discord`).
- **Голосовое управление Discord и Telegram (`discord_service.py`, `telegram_user_service.py`)**: команды входа/выхода в голосовой канал пользователя (`«зайди в войс»`), управления воспроизведением и чтения/проверки непрочитанных сообщений в Telegram.
- **Live-консоль диагностики (`live_console_widget.py`, `shared/system_event_hub.py`)**: единая шина событий модулей в реальном времени.

---

## Архитектура проекта и назначение модулей

| Компонент | Путь | Назначение |
| --- | --- | --- |
| **Assistant** | `Assistant/` | Десктопное приложение **NoiraLimai**: точка входа `app.py`, движок команд и ИИ `backend_engine.py`, менеджер приложений `app_manager.py`, менеджер утилит `utilities_manager.py`, планировщик/дела `todo_service.py`, сценарии `scenario_manager.py`, голосовой пайплайн `voice_listener.py` / `voice_io.py`, конфигурация `config_manager.py`, мониторинг Gmail `gmail_service.py` (IMAP SSL), интеграции Telegram/Discord и интерфейс PySide6. |
| **Telegram Userbot** | `tgbotforpc/` | Автономный Telegram Userbot на `Telethon` (`telegram_userbot.py`) для удалённого управления ПК, приёма/отправки файлов, защиты мастер-паролем, логирования действий и двустороннего файлового моста с приложением. |
| **Discord Bot** | `discordbot/` | Бот на `discord.py` (`discord_bot.py`) с голосовыми каналами (музыка через `yt-dlp` + FFmpeg, синтез речи `voice_engine.py`), трансляцией экрана (`screen_streamer.py`, `stream_server.py`), защитой доступа (`security.py`) и синхронизацией с GUI (`discord_bridge.py`). |
| **Supervisor** | `Supervisor/` | Утилиты системной автоматизации и снятия снимков окон/экрана Windows (`supervisor_tools.py`). |
| **Мост Antigravity** | `antigravity_bridge.py`, `antigravity_telegram_bridge.py` | Программный мост обмена командами, статусом и уведомлениями между AI-агентом, очередями `antigravity_bridge.json` / `control_bridge.json` и модулями `tgbotforpc` / `Assistant`. |
| **Shared** | `shared/` | Переиспользуемые модули: локальный клиент/сервер `Coqui XTTS-v2` (`local_xtts.py`, `xtts_worker_server.py`), распознавание wake-фразы (`wake_phrase.py`), безопасный запуск команд без `shell=True` (`process_utils.py`), ротируемое логирование (`logging_utils.py`), унифицированный `BaseActivityLogger` (`activity_logger.py`), шина событий (`system_event_hub.py`) и обёртка `ai_core.py`. |
| **Tests** | `tests/` | Автономные unit-тесты на `pytest` с моками для сети, ОС и файловой системы. |

---

## Пошаговая установка

### Вариант 1: Автоматический установщик (рекомендуется для v3.0)
Запустите **`NoiraLimai_Setup.exe`** в корне папки проекта:
1. Мастер просканирует компьютер и покажет, что уже установлено, а чего не хватает (**C++ x64**, **Python 3.14**, зависимости `.venv`, движок TTS `.venv_tts`, **голоса Ноиры**, **FFmpeg**, патч DAVE, `.env` и ярлык).
2. Нажмите **«Установить»** — инсталлятор установит только недостающие компоненты (из локального `installer/payload/` или онлайн).
3. Для сборки свежего шаблона приложения и архива установщика разработчиком используйте:
   ```powershell
   powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1 -CreateBundleZip
   ```

### Вариант 2: Ручная установка (для разработчиков)

### Требования
- **ОС:** Windows 10 *(Windows 11 и Linux не поддерживаются)*
- **Python:** 3.11 – 3.14 *(рекомендуется **3.14** для полной поддержки `openWakeWord`, `onnxruntime` и `Coqui XTTS-v2`; базовая часть также работает на 3.15)*
- **Внешние утилиты:** `ffmpeg` в `PATH` или в папке `tools/ffmpeg/` (устанавливается инсталлятором автоматически).

### 1. Создание виртуального окружения (`.venv`)

Откройте PowerShell в корне репозитория и создайте изолированное окружение:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Если PowerShell блокирует активацию скриптов, разрешите локальные скрипты для текущего пользователя:
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

### 2. Установка зависимостей

Для обычного запуска установите основные зависимости:
```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Для разработки, линтинга и прогона тестов установите dev-зависимости (`pytest`, `ruff`):
```powershell
pip install -r requirements-dev.txt
```

### 3. Настройка `.env`

Скопируйте шаблон `.env.example` в `.env` (в корень проекта и при необходимости в `Assistant/.env`) и заполните значения:

```powershell
Copy-Item .env.example .env
```

| Переменная | Назначение |
| --- | --- |
| `GEMINI_API_KEY` | Ключ Google Gemini API (Google AI Studio) для облачных ИИ-ответов. |
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | Параметры Telegram API (опционально; для MTProto-клиента). |
| `TELEGRAM_BOT_TOKEN` | Токен бота Telegram (при использовании bot-режима). |
| `TELEGRAM_OWNER_ID` | Telegram ID владельца для уведомлений и белого списка. |
| `DISCORD_BOT_TOKEN` | Токен Discord-бота (можно также настроить через интерфейс «Интеграции»). |
| `DISCORD_OWNER_ID` | Discord ID владельца для автоматического следования в голосовом канале и управления правами. |
| `DISCORD_DEFAULT_CHANNEL_ID` | ID разрешённого текстового канала Discord. |
| `GMAIL_ADDRESS` / `GMAIL_APP_PASSWORD` | Адрес Gmail и 16-значный пароль приложения для IMAP-мониторинга почты. |
| `NOIRA_XTTS_ENABLED`, `NOIRA_XTTS_MODEL_DIR`, `NOIRA_XTTS_PYTHON` | *(Опционально)* Включение и пути к модели/окружению локального TTS Coqui XTTS-v2. |
| `NOIRA_LOCAL_RVC_PATH` / `NOIRA_RVC_URL` | *(Опционально)* Локальный путь к Applio RVC и URL внешнего Gradio RVC-сервера. |
| `NOIRA_ANTIGRAVITY_PATH`, `NOIRA_DOWNLOADS_DIR`, `NOIRA_TRAFFICMONITOR_PATH`, `NOIRA_VENTOY_PATH` | *(Опционально)* Переопределение путей к локальным программам и каталогу загрузок вместо стандартного автопоиска. |

---

## Зачем нужен `apply_dave_patch.py`

Голосовые каналы Discord используют протокол сквозного шифрования аудио **DAVE (E2EE)** (библиотека `davey`). В версии **`discord.py == 2.7.1`** присутствует рассинхронизация MLS-состояния при входах/выходах участников и смене эпох (`connected_user_ids`, `CLIENTS_CONNECT` / `CLIENT_DISCONNECT`, `prepare_transition` / `execute_transition`), из-за чего голосовой бот может замолкать или сбрасывать аудио-поток.

Скрипт `apply_dave_patch.py` исправляет эти фрагменты в установленном пакете `discord.py`:
- Автоматически находит пакет через `importlib.util.find_spec("discord")` (работает и внутри `.venv`, и в глобальном Python).
- Проверяет версию `discord.py` и наличие уже применённых правок, создавая резервные копии `.bak`.
- Безопасен для повторного запуска (`--check` для проверки без записи, `--restore` для отката из `.bak`).

```powershell
python apply_dave_patch.py --check
python apply_dave_patch.py
```

---

## Порядок запуска компонентов

1. **Основное десктопное приложение (рекомендуемая точка входа):**
   ```powershell
   python Assistant/app.py
   ```
   *(Либо скомпилированный лаунчер `Assistant/NoiraLimai.exe`.)*

   Главное окно поднимает локальные сервисы и при включённых флагах в разделе **«Интеграции»** (`integrations_config.json`) автоматически запускает фоновые процессы Telegram- и Discord-ботов. При фоновом запуске через `pythonw` потоки `stdout`/`stderr` пишутся в ротируемые лог-файлы (`Assistant/assistant_stdio.log`, `discordbot/discord_stdio.log`).

2. **Автономный запуск Telegram Userbot (при необходимости отдельно):**
   ```powershell
   cd tgbotforpc
   python telegram_userbot.py
   ```
   Для скрытого фонового режима передайте флаг `--hidden` или используйте `tgbotforpc/StartBackground.vbs`.

3. **Автономный запуск Discord-бота (при необходимости отдельно):**
   ```powershell
   cd discordbot
   python discord_bot.py
   ```
   Для скрытого фонового режима передайте флаг `--hidden`.

---

## Проверка кода и тесты

```powershell
# Проверка синтаксиса ключевых точек входа
python -m py_compile Assistant/app.py discordbot/discord_bot.py tgbotforpc/telegram_userbot.py

# Запуск unit-тестов
python -m pytest -v

# Проверка стиля и статический анализ
python -m ruff check .
```
