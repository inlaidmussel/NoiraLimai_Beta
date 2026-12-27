# NoiraLimai PC Control — v5.0

> Персональная система автоматизации, мониторинга и управления Windows-ПК с OLED-интерфейсом на **PySide6**, гибридным ИИ-контуром (**Limai Local LLM** / **Google Gemini API** / **Google AI Pro Web**), автономным музыкальным плеером **NoiraMusic**, визуальным конструктором сценариев **Command Canvas**, голосовым режимом Hands-Free (**Wake Word + Silero VAD + Faster-Whisper + Coqui XTTS-v2**), модульной системой плагинов (**Noira SDK**), плавающим **HUD-оверлеем**, а также встроенными **Telegram Userbot** (`Telethon`) и **Discord-ботом** (`discord.py`).

![Platform](https://img.shields.io/badge/OS-Windows%2010-0B0B0E?style=flat-square&logo=windows)
![Python](https://img.shields.io/badge/Python-3.11%E2%80%933.14-0B0B0E?style=flat-square&logo=python)
![GUI](https://img.shields.io/badge/UI-PySide6%20OLED-7C3AED?style=flat-square)
![Version](https://img.shields.io/badge/Version-5.0.0-22C55E?style=flat-square)
![Tests](https://img.shields.io/badge/Tests-258%20passed-22C55E?style=flat-square)

> [!IMPORTANT]
> - **Поддерживаемая ОС:** приложение тестировалось на **Windows 10**. Windows 11 и Linux официально не гарантируются.
> - **Локальная LLM и TTS:** для ускорения **Coqui XTTS-v2** и **Limai** рекомендуется видеокарта **NVIDIA (CUDA)**; при высокой нагрузке на GPU или его отсутствии поддерживается автоматический fallback на CPU / Edge-TTS.
> - **Приватность:** личные ключи (`.env`), сессии (`*.session`), базы (`data/`), модели (`models/`), кэши и пользовательские `.json` полностью исключены через `.gitignore` и никогда не попадают в репозиторий.

---

## Содержание

1. [Ключевые цифры проекта](#ключевые-цифры-проекта)
2. [Что нового в v5.0](#что-нового-в-v50)
3. [История изменений (v2.0 – v4.1)](#история-изменений-v20--v41)
4. [Все функции приложения](#все-функции-приложения)
5. [Плагины Noira SDK](#плагины-noira-sdk)
6. [Архитектура и структура репозитория](#архитектура-и-структура-репозитория)
7. [Установка и запуск](#установка-и-запуск)
8. [Настройка `.env`](#настройка-env)
9. [Зачем нужен `apply_dave_patch.py`](#зачем-нужен-apply_dave_patchpy)
10. [Тестирование и проверки](#тестирование-и-проверки)

---

## Ключевые цифры проекта

| Метрика | Значение |
| --- | ---: |
| Версия | `5.0.0` |
| Исходные файлы (`.py` + `.cs`) | `195` |
| Объём кодовой базы | `~118 368` строк |
| Автотесты (`pytest`) | `51` файл / **`258` passed** |
| Встроенные плагины `Noira SDK` | `6` |
| Палитра интерфейса | Pure OLED (`#000000` / `#050507` / `#0B0B0E` / `#121217`) |

---

## Что нового в v5.0

### 1. Полная переработка `NoiraMusic`
- **3-колоночный OLED-интерфейс:** левый сайдбар (`Поиск`, `Моя волна`, `Для вас и Тренды`, `Коллекция`, «Мне нравится», «Плейлист дня»), центральная дуговая карусель волн и артистов (`WaveArcWheel`), правая сцена «Моей волны» с живым органическим свечением (60 FPS) и компактной капсулой трека.
- **4-ступенчатый гибридный движок рекомендаций (`music_taste_engine.py` + `music_recommender.py`):**
  - Потокобезопасная SQLite-база `data/music_taste.db` (`WAL` + `RLock`): таблицы `tracks`, `artists`, `genres`, `transitions`, `context_weights`, `remix_preferences`, `offline_tracks`, `offline_playlists`.
  - Явная классификация артистов и жанров (`liked` / `neutral` / `disliked`) с учётом Time Decay и защиты от случайных одиночных скипов.
  - Избирательный фильтр ремиксов/эдитов (`speed_up`, `slowed`, `phonk`, `remix`, `nightcore`, `hardtekk`, `bass_boosted`).
  - Контекстный скоринг (утро/день/вечер/ночь/игры), переупорядочивание **MMR**, мгновенная адаптация сессии.
  - Новая постоянная волна **`Английские хиты 80+`** (`english_iconic_80s_plus`) — культовые англоязычные треки с 1980 года по настоящее время.
  - Механика «Проверка вкуса» и ручной запуск волны: переключение станции выбирает категорию, а воспроизведение стартует по нажатию **Play**.
- **Бесшовный оффлайн-режим (`music_download_manager.py`):**
  - Локальные аудиофайлы и обложки хранятся отдельно от временного кэша в `data/music_offline/`.
  - Приоритет **Local-First**: скачанные треки прозрачно играют из диска даже без интернета; поддерживается пакетное скачивание плейлистов и авто-сохранение при лайке.
  - Векторные индикаторы загрузки без эмодзи, защита от повторных запросов и атомарная запись (`.part` → `os.replace`).
- **Аудиодвижок и синхронизация текста (`music_player_controller.py`, `lyrics_engine.py`, `lyrics_aligner.py`):**
  - Двухдечный **Equal-Power кроссфейд** и плавный **Fade-in / Fade-out** при Play/Pause/переключении (защита от гонки состояний и резких щелчков).
  - **Audio Ducking** (`audio_ducking_service.py`): автоматическое приглушение музыки при голосовом запросе или речи в Discord (`pycaw`).
  - **SlidingWindowAudioCache** (`data/tmp_audio_cache/`, окно `[-3 ... +3]`) и защита от нативных крашей Qt6 FFmpeg при быстрых скипах.
  - **2-Stage DP-Sync** выравнивание текста песен (Silero VAD + Mid-Side вокал + Whisper + глобальное динамическое программирование), пер-трековая калибровка сдвига `Left`/`Right` (`±250 мс`) и сохранение offset на трек.
  - Неблокирующий иммерсивный оверлей текста `50/50` с 60 FPS lerp-скроллом; обновление караоке-строки при перемотке работает и на паузе.
  - Глобальная поддержка мультимедийных клавиш (в том числе поверх полноэкранных игр) и управление `NoiraMusic` прямо из диалога и мини-плеера.

### 2. Расширенный `Command Canvas` (визуальный конструктор сценариев)
- Полноценный **Drag-and-Drop** блоков из левой палитры на холст с предпросмотром (ghost preview), поиском по узлам и сворачиваемыми категориями.
- Контекст выполнения **`ExecutionContext`** с подстановкой переменных `{{clipboard}}`, `{{file_path}}`, `{{file_name}}`, `{{process_name}}`, `{{tg_args}}`, `{{last_output}}` и др.
- Ветвление **`Да / Иначе`** (ЛКМ — основная ветка, ПКМ — альтернативная), настройка параметров по шестерёнке в углу блока, циклы с защитным лимитом итераций.
- Выбор целевых `.exe` прямо из списка запущенных задач (`process_picker_dialog.py`) или через проводник.
- Удаление любых сценариев и шаблонов, безопасный запуск команд без `shell=True` (`shared/process_utils.py`).

### 3. Новый OLED Splash Screen и живой виджет «Диалога»
- Безрамочный полупрозрачный **Splash Screen** (`Assistant/splash_screen.py`) без чёрных квадратных углов, с многослойной мягкой тенью и фирменной анимированной чёрной дырой.
- **Ленивая инициализация тяжёлых вкладок** (`LazyTabPlaceholder`) в `Assistant/app.py` и асинхронный старт сервисов — мгновенный запуск без фризов GUI.
- **`NoiraBlackHoleWidget`** (60 FPS, `QPainter`): 3D-отрисовка чёрной дыры с реакцией на курсор, гравитационным импульсом по клику, пульсацией в такт музыке и температурным сдвигом фотонного кольца при CPU/GPU `> 80°C`.

### 4. Модульная декомпозиция UI
Крупные монолиты разделены на строгие ациклические пакеты (`CYCLES=0`) с **100% обратной совместимостью** через тонкие фасады:
- **`Assistant/music_ui/`** (`8` файлов: `common.py`, `wave_hero.py`, `collection.py`, `settings_and_local.py`, `player_bar.py`, `lyrics_overlay.py`, `search_and_artist.py`, `__init__.py`) + фасад [Assistant/noira_music_widgets.py](Assistant/noira_music_widgets.py) (`142` строки, 58/58 символов).
- **`Assistant/integrations_ui/`** (`8` файлов: `common.py`, `dialogs.py`, `telegram_section.py`, `discord_section.py`, `gmail_section.py`, `ai_section.py`, `main_view.py`, `__init__.py`) + фасад [Assistant/integrations_view.py](Assistant/integrations_view.py) (`106` строк, 45/45 символов).

### 5. Новый OLED-установщик и встроенный деинсталлятор (`NoiraLimai_Setup.exe`)
- Полный редизайн `installer/NoiraLimai_Setup.cs` (x64, .NET WinForms, `920×780`) строго по `DESIGN_SYSTEM.md`: чистый `#000000 / #050507 / #0B0B0E`, рамки `1px solid #18181D`, векторная GDI+ графика, без градиентов, эмодзи и системных белых скроллбаров.
- Актуальная проверка **37** пакетов `requirements.txt` v5.0 (включая `yandex-music`, `playwright`, `winocr`, `faster-whisper`, `pyaes`, `rsa`, `audioop-lts` для Python 3.13+).
- Проверка ярлыка `NoiraLimai v5.0.lnk` (с fallback на `NoiraLimai.lnk`), чекбокс **«Запускать вместе с Windows»** (`HKCU\...\Run\NoiraLimai`).
- Полноценный **деинсталлятор** (`--uninstall` + кнопка «Удалить» в шапке) и регистрация в «Установке и удалении программ» (`HKCU\...\Uninstall\NoiraLimai`, без прав администратора):
  - чекбокс сохранения личных данных (`data/`, `.env`, `scenarios.json`, `*.session`, пользовательские `.json`, `models/`, `voices/`) **включён по умолчанию**;
  - остановка процессов строго из папки установки, очистка ярлыков и реестра, безопасное отложенное самоудаление при полном удалении.

### 6. Стабильность (Python 3.14 + PySide6 6.12) и безопасность
- **Секреты только в `.env`:** `TELEGRAM_API_ID` и `TELEGRAM_API_HASH` вынесены из исходного кода в `.env` через `shared.read_env_var(...)`.
- **Без `shell=True`:** вызовы в `command_canvas.py` и системных утилитах переведены на `shared/process_utils.py`.
- **Потокобезопасность PySide6 6.12:** `LyricsEngine` переведён с дочернего `QThread` + `deleteLater()` + кросс-поточного `Signal.emit(list)` на демон-`threading.Thread` + `queue.SimpleQueue` + `QTimer`, что полностью устранило нативный abort (`exit code 3`).
- Исправлены кнопка «В чат» на плавающем HUD (`hud_widget.py`), обновление сайдбара в `music_player_view.py`, остановка `ducking` в `MusicPlayerController.shutdown()`, обработка `QMimeData` в offscreen-тестах буфера обмена — полный прогон `pytest` завершается **`258 passed`, exit code `0`**.

---

## История изменений (v2.0 – v4.1)

| Версия | Основные изменения |
| --- | --- |
| **v4.1** | Первый релиз `NoiraMusic` (Яндекс.Музыка «Моя волна», OAuth-коллекция, локальные файлы, `ymstream://`), голосовой контроль плеера, мультиплатформенный поиск (ЯМ, SoundCloud, YouTube Music). |
| **v4.0** | Интеграция **Google AI Pro (Gemini Web + генерация картинок и видео Nano Banana)** через Playwright, 3-позиционный переключатель **`Limai \| API \| Pro`** в шапке. |
| **v3.2** | Плавающий HUD-оверлей **Dynamic Island** (`Ctrl + Alt + H`), выдвижной мини-диспетчер ПК по `Правому Alt` (CPU/RAM/GPU + Топ-4 процессов), голосовой ввод и всплывающие ответы с кнопкой «В чат». |
| **v3.1** | Контекстная память диалога, сохранение истории чата, глобальный хоткей `Ctrl + Alt + Space`, быстрый поиск файлов и «Утренний брифинг», токен-защита Discord MJPEG-стрима (`403` без токена), исправления Gmail IMAP. |
| **v3.0** | Локальная LLM **Limai** (`Qwen2.5-1.5B/3B` GGUF + `llama-cpp-python`), встроенный YouTube-загрузчик (`MP4`/`MP3`), 37+ утилит и 1-клик пакет базового софта Windows, обновлённая база знаний FAQ. |
| **v2.1** | Первый C#-установщик `NoiraLimai_Setup.exe`, оффлайн STT (`Faster-Whisper`), конструктор команд, профили ПК, кольцевая запись клипов-откатов (WASAPI + NVENC/QSV/AMF), Smart Click (UIA/WinOCR/Vision), клонирование голоса `.wav`, импорт плейлистов Spotify/ЯМ, нативный лаунчер `NoiraLimai.exe`. |
| **v2.0** | Локальный TTS (`Coqui XTTS-v2`), Hands-Free голосовой режим (Wake Word + Silero VAD + Barge-in), сценарии, голосовое управление Discord/Telegram, Live-консоль диагностики. |

---

## Все функции приложения

### Вкладки бокового меню (`Assistant/app.py`)
1. **Диалог** — главный чат с потоковым выводом, анимированной чёрной дырой, быстрыми чипсами команд, вложениями, копированием/озвучкой ответов и встроенным мини-плеером `NoiraMusic`.
2. **Список дел** (`todo_view.py`, `todo_service.py`) — задачи с приоритетами, сроками, напоминаниями и созданием из естественной речи/чата.
3. **Очистка RAM** (`memory_cleaner_view.py`, `memory_cleaner.py`) — анализ потребления памяти и безопасная очистка рабочего набора процессов.
4. **Очистка диска** (`disk_cleaner_view.py`, `disk_analyzer.py`) — анализ крупных папок/файлов и безопасная очистка временного кэша.
5. **Утилиты** (`utilities_view.py`, `utilities_manager.py`, `youtube_downloader_view.py`) — каталог утилит Windows с 1-клик установкой и встроенный YouTube-загрузчик (`MP4`/`MP3`).
6. **Сценарии** (`command_canvas.py`, `canvas_nodes_extra.py`, `scenario_manager.py`) — визуальный редактор автоматизаций с Drag-and-Drop, триггерами, условиями `Да / Иначе`, переменными `{{...}}` и действиями.
7. **NoiraMusic** (`music_player_view.py`, `music_ui/`, `music_player_controller.py`) — полнофункциональный плеер, «Моя волна», рекомендации, оффлайн-библиотека, караоке-тексты, профиль артиста, поиск и Wrapped.
8. **Интеграции** (`integrations_view.py`, `integrations_ui/`) — личный Telegram-аккаунт, Telegram-бот управления ПК, Discord-бот (плеер, громкость, доверенные пользователи, логи), Gmail IMAP, Google Gemini API и Google AI Pro (Web).
9. **Настройки** (`settings_view.py`, `live_console_widget.py`, `sdk_views.py`) — выбор ИИ-движка, микрофона, wake-word, STT/TTS, тактильных звуков интерфейса, плагины `Noira SDK`, Live-консоль и логи системных событий.

### Дополнительные поверхности и хоткеи
- **Плавающий HUD** (`hud_widget.py`): **`Ctrl + Alt + H`** — показать/скрыть, **`Правый Alt`** — выдвижной мини-диспетчер ПК, живой мини-плеер и караоке-строка.
- **Быстрый вызов окна:** **`Ctrl + Alt + Space`**.
- **Мультимедийные клавиши:** Play/Pause, Next, Prev (работают и поверх полноэкранных игр).
- **Telegram Userbot (`tgbotforpc/`):** удалённое управление ПК, обмен файлами, защита мастер-паролем, логирование активности.
- **Discord-бот (`discordbot/`):** музыка в голосовых каналах (`yt-dlp` + FFmpeg + DAVE E2EE патч), TTS-озвучка, трансляция экрана с токен-защитой (`stream_server.py`), белый список владельца.
- **Чёрный ящик ПК (`pc_blackbox.py`):** циклическая телеметрия с сохранением снимка при реальном сбое/перезагрузке ОС (`boot_time` проверка).

---

## Плагины Noira SDK

| ID | Название | Категория | Назначение |
| --- | --- | --- | --- |
| `crash_detective` | ИИ-детектив сбоев (Crash Profiler) | Диагностика | Анализ Kernel-Power 41, BSOD/WHEA и Event ID 1000/1001/1002 в связке с `PCBlackboxLogger`. |
| `predictive_health` | Цифровой двойник системы | Мониторинг | Сбор метрик (CPU/GPU °C, RAM, диск C) в `data/health_history.db` и раннее предупреждение о перегреве. |
| `startup_manager` | Менеджер автозагрузки | Система | Сканирование автозагрузки Windows (реестр, Startup, Планировщик задач) с обратимым отключением. |
| `file_courier` | Умный пересыльщик ПК ↔ Telegram | Интеграции | Автосортировка входящих файлов из Telegram в `Downloads/NoiraInbox` и отправка файлов drag-and-drop. |
| `drop_zone` | Noira Universal Drop-Zone | Интеграции | Плавающая OLED-панель у правого края экрана для drag-and-drop файлов, ссылок и текста через `EventBus`. |
| `pro_balance` | Noira ProBalance | Система | Фоновый диспетчер приоритетов CPU/I/O (Anti-Stutter), Foreground Boost и авто-схемы питания Windows. |

---

## Архитектура и структура репозитория

```text
NoiraLimai/
├── Assistant/                  # Основное десктопное приложение PySide6
│   ├── app.py                  # Точка входа, MainWindow, ленивая загрузка вкладок
│   ├── splash_screen.py        # OLED Splash Screen (чёрная дыра, 60 FPS)
│   ├── hud_widget.py           # Плавающий Dynamic Island HUD + мини-диспетчер
│   ├── command_canvas.py       # Визуальный конструктор сценариев (+ canvas_nodes_extra.py)
│   ├── backend_engine.py       # Роутинг команд, ИИ-пайплайн, брифинги, память
│   ├── music_player_view.py    # Главный контроллер интерфейса NoiraMusic
│   ├── music_player_controller.py # Двухдечный плеер, Fade, Equal-Power, оффлайн-приоритет
│   ├── music_taste_engine.py   # SQLite-движок вкусов (data/music_taste.db)
│   ├── music_recommender.py    # 4-ступенчатый отбор, скоринг и MMR-ранжирование
│   ├── music_download_manager.py # Оффлайн-загрузки (2 воркера, Local-First)
│   ├── lyrics_engine.py        # Каскад текстов + 2-Stage DP-Sync + калибровка
│   ├── lyrics_aligner.py       # Silero VAD + FFT XCorr + DP-выравнивание
│   ├── noira_music_widgets.py  # Фасад обратной совместимости (re-export music_ui)
│   ├── music_ui/               # Модульный UI-пакет NoiraMusic (8 файлов)
│   │   ├── common.py
│   │   ├── wave_hero.py
│   │   ├── collection.py
│   │   ├── settings_and_local.py
│   │   ├── player_bar.py
│   │   ├── lyrics_overlay.py
│   │   ├── search_and_artist.py
│   │   └── __init__.py
│   ├── integrations_view.py    # Фасад обратной совместимости (re-export integrations_ui)
│   ├── integrations_ui/        # Модульный UI-пакет «Интеграции» (8 файлов)
│   │   ├── common.py
│   │   ├── dialogs.py
│   │   ├── telegram_section.py
│   │   ├── discord_section.py
│   │   ├── gmail_section.py
│   │   ├── ai_section.py
│   │   ├── main_view.py
│   │   └── __init__.py
│   ├── NoiraLimai_Launcher.cs  # Нативный C#-лаунчер (x64, PerMonitorV2)
│   └── ...                     # Голос, TTS, клипы, утилиты, память, диск, плагины SDK
├── plugins/                    # 6 встроенных плагинов Noira SDK
├── shared/                     # Общие модули (local_llm, local_xtts, gemini_web_bridge, process_utils, system_event_hub)
├── discordbot/                 # Discord-бот (музыка, голос, стриминг экрана, security)
├── tgbotforpc/                 # Telegram Userbot (Telethon)
├── Supervisor/                 # Утилиты системной автоматизации и захвата окон
├── installer/                  # C#-установщик/деинсталлятор и скрипт сборки
│   ├── NoiraLimai_Setup.cs
│   └── build_installer.ps1
├── tests/                      # 51 файл автотестов pytest (258 тестов)
├── .env.example                # Шаблон переменных окружения без секретов
├── apply_dave_patch.py         # Патч DAVE E2EE для discord.py 2.7.1
├── DESIGN_SYSTEM.md            # Спецификация OLED-дизайна v5.0
├── pyproject.toml              # Конфигурация проекта, pytest и ruff
├── requirements.txt            # Основные зависимости
├── requirements-tts.txt        # Зависимости изолированного .venv_tts (Coqui XTTS-v2)
└── requirements-dev.txt        # Зависимости разработки (pytest, ruff)
```

---

## Установка и запуск

### Вариант 1: Установщик `NoiraLimai_Setup.exe` (рекомендуется для v5.0)
1. Запустите **`NoiraLimai_Setup.exe`** в корне проекта.
2. Мастер автоматически проверит: Visual C++ x64, Python 3.14, 37 пакетов `.venv`, `.venv_tts` (Coqui XTTS-v2), голоса Ноиры (`XTTS-v2` + `Silero v4`), FFmpeg, опциональную локальную LLM **Limai** (`Qwen2.5-3B`), `.env`, патч DAVE и ярлык `NoiraLimai v5.0.lnk`.
3. Нажмите **«Установить»** — ставятся только недостающие компоненты. При желании отметьте **«Запускать вместе с Windows»**.
4. Для удаления используйте кнопку **«Удалить»** в шапке установщика либо стандартный раздел **«Установка и удаление программ»** Windows (чекбокс сохранения личных данных включён по умолчанию).

Поддерживаемые CLI-флаги установщика:
```powershell
.\NoiraLimai_Setup.exe --check --json --dir="C:\Path\To\NoiraLimai"
.\NoiraLimai_Setup.exe --silent --dir="C:\Path\To\NoiraLimai"
.\NoiraLimai_Setup.exe --uninstall --dir="C:\Path\To\NoiraLimai"
.\NoiraLimai_Setup.exe --uninstall --silent --keep-data --dir="C:\Path\To\NoiraLimai"
```

Сборка установщика и чистого шаблона приложения из исходников:
```powershell
powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1 -SkipWheelsDownload
```

### Вариант 2: Ручная установка (для разработчиков)
```powershell
# 1. Создание виртуального окружения
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Установка зависимостей
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install -r requirements-dev.txt

# 3. Создание .env из шаблона
Copy-Item .env.example .env

# 4. Применение патча DAVE E2EE для Discord
python apply_dave_patch.py

# 5. Запуск приложения
python Assistant/app.py
```

---

## Настройка `.env`

Скопируйте `.env.example` в `.env` и заполните нужные значения:

| Переменная | Назначение |
| --- | --- |
| `GEMINI_API_KEY` | Ключ Google Gemini API (Google AI Studio). |
| `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` | Параметры Telegram API для MTProto-клиента / юзербота. |
| `TELEGRAM_BOT_TOKEN` | Токен Telegram-бота (при использовании bot-режима). |
| `TELEGRAM_OWNER_ID` | Telegram ID владельца для уведомлений и белого списка. |
| `DISCORD_BOT_TOKEN` | Токен Discord-бота (можно также настроить во вкладке «Интеграции»). |
| `DISCORD_OWNER_ID` | Discord ID владельца. |
| `DISCORD_DEFAULT_CHANNEL_ID` | ID разрешённого текстового канала Discord. |
| `GMAIL_ADDRESS` / `GMAIL_APP_PASSWORD` | Адрес Gmail и пароль приложения для IMAP-мониторинга. |
| `NOIRA_XTTS_*` | *(Опционально)* Включение и пути к локальному Coqui XTTS-v2. |
| `NOIRA_LOCAL_RVC_PATH` / `NOIRA_RVC_URL` | *(Опционально)* Путь к Applio RVC / URL Gradio RVC-сервера. |
| `YANDEX_MUSIC_TOKEN` | *(Опционально)* OAuth-токен Яндекс.Музыки для `NoiraMusic`. |

---

## Зачем нужен `apply_dave_patch.py`

Голосовые каналы Discord используют сквозное шифрование аудио **DAVE (E2EE)**. В `discord.py == 2.7.1` есть рассинхронизация MLS-состояния при входах/выходах участников, из-за которой бот может замолкать или сбрасывать поток. Скрипт `apply_dave_patch.py` безопасно и идемпотентно исправляет эти участки в установленном пакете:

```powershell
python apply_dave_patch.py --check
python apply_dave_patch.py
```

---

## Тестирование и проверки

```powershell
# Полный прогон всех 51 тестовых файлов (offscreen)
$env:QT_QPA_PLATFORM = "offscreen"
python -X faulthandler -m pytest -q

# Проверка синтаксиса ключевых точек входа
python -m py_compile Assistant/app.py discordbot/discord_bot.py tgbotforpc/telegram_userbot.py
```

Актуальный результат полного единого прогона: **`258 passed, 0 failed`**, код выхода **`0`**.
