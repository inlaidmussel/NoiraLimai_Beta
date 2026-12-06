"""
pc_control.py - Модуль мониторинга ПК и управления NoiraLimai через Discord.
Позволяет смотреть загрузку процессора, видеокарты, активную игру (CS2),
общаться с ИИ NoiraLimai и выводить системный статус.
"""

import sys
import os
import time
import asyncio
import tempfile
import logging
import psutil
from datetime import datetime, timedelta
from typing import Optional

import discord
from discord.ext import commands

# Добавляем путь к корню проекта (shared) и NoiraLimai Assistant
from pathlib import Path
PROJECT_ROOT_DIR = Path(__file__).resolve().parent.parent
ASSISTANT_DIR = str(PROJECT_ROOT_DIR / "Assistant")
for _p in (str(PROJECT_ROOT_DIR), ASSISTANT_DIR):
    if os.path.exists(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

from screen_streamer import get_active_window_title
from security import require_auth
from shared.activity_logger import global_discord_activity_logger

logger = logging.getLogger("DiscordBot")


class PCCog(commands.Cog, name="Управление ПК"):
    """Мониторинг состояния системы и помощница NoiraLimai"""

    def __init__(self, bot: commands.Bot, start_time: float):
        self.bot = bot
        self.start_time = start_time

    @commands.command(name="status", aliases=["info", "статус", "пк"], help="Показать статус компьютера, нагрузку и активную игру")
    @require_auth()
    async def show_status(self, ctx: commands.Context):
        cpu_pct = psutil.cpu_percent(interval=0.2)
        mem = psutil.virtual_memory()
        mem_pct = mem.percent
        mem_used_gb = round(mem.used / (1024 ** 3), 1)
        mem_total_gb = round(mem.total / (1024 ** 3), 1)

        active_win = get_active_window_title()

        # Uptime бота
        uptime_sec = int(time.time() - self.start_time)
        uptime_str = str(timedelta(seconds=uptime_sec))

        latency_ms = round(self.bot.latency * 1000)

        # Проверяем GPU если возможно
        gpu_info = "N/A"
        try:
            from telemetry_service import TelemetryService
            tel = TelemetryService()
            snap = tel.get_instant_snapshot()
            gpu_pct = snap.get("gpu", {}).get("percent", 0)
            gpu_temp = snap.get("gpu", {}).get("temp", 0)
            gpu_info = f"{gpu_pct}%" + (f" ({gpu_temp}°C)" if gpu_temp else "")
        except Exception:
            pass

        embed = discord.Embed(
            title="🖥️ Состояние компьютера (NoiraLimai PC)",
            color=0x38bdf8,
            timestamp=datetime.now()
        )
        embed.add_field(name="🎮 Активное окно / Игра", value=f"**`{active_win}`**", inline=False)
        embed.add_field(name="⚙️ Процессор (CPU)", value=f"`{cpu_pct}%`", inline=True)
        embed.add_field(name="🧠 Память (RAM)", value=f"`{mem_pct}%` ({mem_used_gb}/{mem_total_gb} ГБ)", inline=True)
        embed.add_field(name="🎮 Видеокарта (GPU)", value=f"`{gpu_info}`", inline=True)
        embed.add_field(name="⏱️ Аптайм бота", value=f"`{uptime_str}`", inline=True)
        embed.add_field(name="📶 Пинг Discord", value=f"`{latency_ms} мс`", inline=True)

        embed.set_footer(text="NoiraLimai System Diagnostics")
        await ctx.send(embed=embed)
        global_discord_activity_logger.log(
            "system",
            "Запрос статуса ПК (!status)",
            details=f"CPU: {cpu_pct}%, RAM: {mem_pct}% ({mem_used_gb}/{mem_total_gb} ГБ)",
            user=ctx.author.display_name,
            server=ctx.guild.name if ctx.guild else "Direct Message",
            channel=ctx.channel.name if hasattr(ctx.channel, "name") else "DM",
            status="info"
        )

    @commands.command(name="chat", aliases=["ai", "бот", "ноира"], help="Задать вопрос искусственному интеллекту NoiraLimai")
    @require_auth()
    async def chat_ai(self, ctx: commands.Context, *, question: str):
        msg = await ctx.send("💭 NoiraLimai думает над ответом...")
        try:
            # Пытаемся получить ответ через общее ядро AssistantAICore
            from shared.ai_core import AssistantAICore, PCActionEngine, SettingsManager, TelemetryService

            try:
                from app import load_env_gemini_key
                api_key = load_env_gemini_key()
            except Exception:
                api_key = None

            sm = SettingsManager()
            core = AssistantAICore(sm, PCActionEngine(), TelemetryService())
            res_data = await asyncio.to_thread(core.process_query, question, gemini_api_key=api_key)
            resp = res_data.get("text", "") if isinstance(res_data, dict) else str(res_data)
            if not resp:
                resp = "Запрос принят, но ответ пуст."

            if len(resp) > 1950:
                resp = resp[:1950] + "..."

            embed = discord.Embed(
                title="✨ Ответ NoiraLimai",
                description=resp,
                color=0x8b5cf6
            )
            embed.set_footer(text=f"Запрос от: {ctx.author.display_name}")
            await msg.edit(content=None, embed=embed)

            try:
                from discord_bridge import global_discord_bridge
                global_discord_bridge.push_incoming(
                    event_type="ai_chat",
                    author=ctx.author.display_name,
                    author_id=ctx.author.id,
                    content=question,
                    reply=resp,
                    channel_name=ctx.channel.name if hasattr(ctx.channel, "name") else "DM",
                    channel_id=ctx.channel.id,
                    guild_name=ctx.guild.name if ctx.guild else "Direct Message"
                )
            except Exception:
                pass
        except Exception as e:
            logger.error(f"Ошибка в chat_ai: {e}", exc_info=True)
            await msg.edit(content=f"⚠️ Ошибка обработки запроса ИИ: {e}")

    @commands.command(name="say", aliases=["скажи", "озвучь"], help="Произнести фразу голосом в голосовой канал Discord или динамики ПК")
    @require_auth()
    async def say_tts(self, ctx: commands.Context, *, text: str):
        text = text.strip()
        if not text:
            await ctx.send("⚠️ Укажите текст, который нужно произнести: `!say <текст>`")
            return

        voice_client: Optional[discord.VoiceClient] = None
        target_channel: Optional[discord.VoiceChannel] = None

        # 1. Интеллектуальный поиск голосового канала
        if ctx.guild:
            # А. Проверяем кэшированное состояние автора
            if getattr(ctx.author, "voice", None) and ctx.author.voice.channel:
                target_channel = ctx.author.voice.channel
            else:
                # Б. Поиск автора в списке голосовых каналов сервера
                for vc_chan in ctx.guild.voice_channels:
                    if any(m.id == ctx.author.id for m in vc_chan.members):
                        target_channel = vc_chan
                        break

            # Если на текущем сервере автор не в войсе — ищем на остальных серверах
            if not target_channel and ctx.bot:
                for other_g in ctx.bot.guilds:
                    for other_vc in other_g.voice_channels:
                        if any(m.id == ctx.author.id for m in other_vc.members):
                            target_channel = other_vc
                            break
                    if target_channel:
                        break

            # В. Подключаемся или перемещаемся в канал автора
            if target_channel:
                music_cog = ctx.bot.get_cog("Музыка")
                if music_cog and hasattr(music_cog, "_ensure_voice"):
                    voice_client = await music_cog._ensure_voice(ctx)
                else:
                    vc = ctx.guild.voice_client
                    if not vc:
                        for c_vc in ctx.bot.voice_clients:
                            if c_vc.guild.id == ctx.guild.id:
                                vc = c_vc
                                break
                    if vc and vc.is_connected():
                        if vc.channel != target_channel:
                            await vc.move_to(target_channel)
                        voice_client = vc
                    else:
                        for old_vc in list(ctx.bot.voice_clients):
                            if old_vc.guild.id != ctx.guild.id or not old_vc.is_connected():
                                try: await old_vc.disconnect(force=True)
                                except Exception: pass
                        if ctx.guild.me.voice and (vc is None or not vc.is_connected()):
                            try: await ctx.guild.change_voice_state(channel=None)
                            except Exception: pass
                            await asyncio.sleep(0.4)
                        try:
                            voice_client = await target_channel.connect(timeout=12.0, reconnect=True)
                        except Exception as e:
                            logger.error(f"Не удалось подключиться к каналу {target_channel.name}: {e}")
                            if ctx.guild.voice_client and ctx.guild.voice_client.is_connected():
                                voice_client = ctx.guild.voice_client
                            elif vc and vc.is_connected():
                                voice_client = vc
            else:
                # Г. Автор не в войсе, но бот уже сидит в голосовом канале — используем его!
                if ctx.guild.voice_client and ctx.guild.voice_client.is_connected():
                    voice_client = ctx.guild.voice_client

        spoken_in_voice = False
        channel_name = voice_client.channel.name if (voice_client and voice_client.channel) else None

        # 2. Генерация аудиофайла (VoiceEngine: RVC клон голоса подруги + Neural Edge-TTS + SAPI fallback)
        audio_file = None
        voice_desc = "Голос NoiraLimai"
        try:
            from voice_engine import global_voice_engine
            audio_file, voice_desc = await global_voice_engine.generate_speech(text)
        except Exception as e_ve:
            logger.warning(f"VoiceEngine ошибка ({e_ve}), переключаемся на резервный генератор...")

        # Попытка 2 (Fallback): Прямой Edge-TTS
        if not audio_file:
            try:
                import edge_tts
                proxy = None
                try:
                    from music_player import get_best_music_proxy
                    proxy = get_best_music_proxy()
                except Exception:
                    pass

                tmp_mp3 = os.path.join(tempfile.gettempdir(), f"noira_tts_{int(time.time()*1000)}.mp3")
                communicate = edge_tts.Communicate(text, 'ru-RU-SvetlanaNeural', proxy=proxy)
                await asyncio.wait_for(communicate.save(tmp_mp3), timeout=7.0)
                if os.path.exists(tmp_mp3) and os.path.getsize(tmp_mp3) > 500:
                    audio_file = tmp_mp3
                    voice_desc = "Стандартный TTS (Svetlana)"
            except Exception as e_edge:
                logger.debug(f"Edge-TTS недоступен ({e_edge}), переключаемся на Windows SAPI...")

        # Попытка 3 (Fallback): Локальный оффлайн Windows SAPI SpVoice
        if not audio_file:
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

            tmp_wav = os.path.join(tempfile.gettempdir(), f"noira_tts_{int(time.time()*1000)}.wav")
            try:
                await asyncio.to_thread(generate_sapi_wav, tmp_wav, text)
                if os.path.exists(tmp_wav) and os.path.getsize(tmp_wav) > 500:
                    audio_file = tmp_wav
                    voice_desc = "Системный SAPI"
            except Exception as e_sapi:
                logger.error(f"Ошибка SAPI генерации: {e_sapi}")

        # 3. Воспроизведение звука в голосовой канал Discord
        if voice_client and voice_client.is_connected() and audio_file:
            try:
                # Если уже играет трек — плавно останавливаем
                if voice_client.is_playing() or voice_client.is_paused():
                    voice_client.stop()
                    await asyncio.sleep(0.2)  # Важнейшая пауза для выхода из цикла воспроизведения

                def cleanup_audio(err):
                    try:
                        if audio_file and os.path.exists(audio_file):
                            os.unlink(audio_file)
                    except Exception:
                        pass

                source = discord.FFmpegPCMAudio(audio_file)
                voice_client.play(source, after=cleanup_audio)
                spoken_in_voice = True
            except Exception as e_play:
                logger.error(f"Ошибка воспроизведения аудио в голосовой канал: {e_play}", exc_info=True)

        # 4. Информируем пользователя (звук идет строго в голосовой канал Discord)
        reply_msg = ""
        badge = f"[{voice_desc}]" if (voice_desc and "подруг" not in voice_desc.lower()) else ""
        if spoken_in_voice and channel_name:
            reply_msg = f"🔊 Произнесла в голосовой канал **#{channel_name}**" + (f" {badge}" if badge else "") + f": *«{text}»*"
        elif spoken_in_voice:
            reply_msg = f"🔊 Произнесла в голосовой канал" + (f" {badge}" if badge else "") + f": *«{text}»*"
        else:
            reply_msg = f"⚠️ Не удалось воспроизвести: бот не находится в голосовом канале. Зайдите в войс и напишите `{ctx.prefix}join`."
        await ctx.send(reply_msg)
        global_discord_activity_logger.log(
            "voice",
            f"Озвучка речи: «{text[:60]}»",
            details=f"{voice_desc} -> #{channel_name}" if channel_name else voice_desc,
            user=ctx.author.display_name,
            server=ctx.guild.name if ctx.guild else "Direct Message",
            channel=channel_name or (ctx.channel.name if hasattr(ctx.channel, "name") else "DM"),
            status="success" if spoken_in_voice else "warning"
        )

        try:
            from discord_bridge import global_discord_bridge
            global_discord_bridge.push_incoming(
                event_type="say",
                author=ctx.author.display_name,
                author_id=ctx.author.id,
                content=f"!say {text}",
                reply=reply_msg,
                channel_name=ctx.channel.name if hasattr(ctx.channel, "name") else "DM",
                channel_id=ctx.channel.id,
                guild_name=ctx.guild.name if ctx.guild else "Direct Message"
            )
        except Exception:
            pass

    @commands.group(name="voice", aliases=["голос"], invoke_without_command=True, help="Статус и управление клонированием голоса RVC")
    @require_auth()
    async def voice_cmd(self, ctx: commands.Context):
        """Отображает текущий статус клонированного голоса и доступных моделей."""
        from voice_engine import global_voice_engine
        status = global_voice_engine.get_status_summary()

        embed = discord.Embed(
            title="🎙️ Клонирование голоса NoiraLimai (RVC v2)",
            color=0x8b5cf6
        )
        embed.add_field(
            name="Текущий голос",
            value=f"**{'Подруга (friend_voice)' if status['active_voice'] == 'friend_voice' else 'Стандартная Noira (Neural)'}**",
            inline=True
        )
        embed.add_field(
            name="Модель (.pth)",
            value=f"{'✅ ' + str(status['model_size_mb']) + ' МБ' if status['has_model'] else '❌ Не найдена'}",
            inline=True
        )
        embed.add_field(
            name="Индекс (.index)",
            value=f"{'✅ ' + str(status['index_size_mb']) + ' МБ' if status['has_index'] else '❌ Не найден'}",
            inline=True
        )

        mode_str = "ℹ️ Автономный режим (базовый Neural TTS Светлана)"
        if status['engine_mode'] == 'colab_api':
            mode_str = f"☁️ Google Colab GPU (`{status['rvc_url'][:40]}...`)"
        elif status['engine_mode'] == 'local':
            mode_str = f"💻 Локальная видеокарта (`{status['local_path']}`)"

        embed.add_field(name="RVC-движок инференса", value=mode_str, inline=False)
        embed.add_field(
            name="Команды управления",
            value=(
                "• `!voice set friend` — включить кастомный голос для `!say`\n"
                "• `!voice set default` — вернуть стандартный голос NoiraLimai\n"
                "• `!voice url <ссылка>` — привязать публичный Gradio URL из Colab\n"
                "• `!voice pitch <-12..12>` — изменить тональность голоса\n"
                "• `!say <текст>` — произнести фразу в войс"
            ),
            inline=False
        )
        embed.set_footer(text="NoiraLimai Voice System • Edge-TTS & RVC v2")
        await ctx.send(embed=embed)

    @voice_cmd.command(name="set", aliases=["выбрать"])
    @require_auth()
    async def voice_set(self, ctx: commands.Context, mode: str):
        """Выбор активного голоса: friend или default."""
        from voice_engine import global_voice_engine, load_voice_config, save_voice_config
        cfg = load_voice_config()
        mode_clean = mode.lower().strip()
        if mode_clean in ("friend", "подруга", "клон", "custom"):
            cfg["active_voice"] = "friend_voice"
            save_voice_config(cfg)
            await ctx.send("✅ Активным голосом для команды `!say` установлен: **Кастомный голос**!")
        elif mode_clean in ("default", "дефолт", "стандарт", "ноира", "noira"):
            cfg["active_voice"] = "default"
            save_voice_config(cfg)
            await ctx.send("✅ Активным голосом для команды `!say` установлен: **Стандартный голос NoiraLimai**.")
        else:
            await ctx.send("❓ Неизвестный голос. Доступны: `friend` или `default`.")

    @voice_cmd.command(name="url", aliases=["ссылка"])
    @require_auth()
    async def voice_url(self, ctx: commands.Context, url: str):
        """Привязка публичной ссылки Gradio (из Google Colab)."""
        from voice_engine import load_voice_config, save_voice_config
        clean_url = url.strip()
        if not (clean_url.startswith("http://") or clean_url.startswith("https://")):
            await ctx.send("⚠️ Укажите корректный URL (например: `!voice url https://xxxx.gradio.live`).")
            return
        cfg = load_voice_config()
        cfg["rvc_url"] = clean_url
        cfg["active_voice"] = "friend_voice"
        save_voice_config(cfg)
        await ctx.send(f"✅ RVC-сервер Google Colab успешно подключен!\n🔗 **URL:** `{clean_url}`\nТеперь при вызове `!say <текст>` бот будет отправлять речь на облачную видеокарту для мгновенной подмены тембра!")

    @voice_cmd.command(name="pitch", aliases=["тон"])
    @require_auth()
    async def voice_pitch(self, ctx: commands.Context, shift: int):
        """Сдвиг высоты тона (в полутонах, от -12 до 12)."""
        from voice_engine import load_voice_config, save_voice_config
        if not (-24 <= shift <= 24):
            await ctx.send("⚠️ Сдвиг тона должен быть в диапазоне от -24 до +24 полутонов.")
            return
        cfg = load_voice_config()
        cfg["pitch_shift"] = shift
        save_voice_config(cfg)
        sign = "+" if shift > 0 else ""
        await ctx.send(f"✅ Сдвиг тональности установлен на: **{sign}{shift} полутонов**.")

    @commands.command(name="tg", aliases=["telegram", "тг", "телеграм"], help="Отправить сообщение в Telegram через NoiraLimai")
    @require_auth()
    async def send_to_telegram(self, ctx: commands.Context, *, text: str):
        """Отправляет сообщение в Telegram (в Избранное или указанному контакту)."""
        clean_text = text.strip()
        if not clean_text:
            await ctx.send("❓ Укажите текст сообщения. Пример: `!tg Привет из Discord!` или `!tg Имя: Привет!`")
            return

        target = "me"
        body = clean_text
        # Проверяем, есть ли указание адресата через двоеточие («Имя: текст» или «@username: текст»)
        if ":" in clean_text:
            t_cand, b_cand = clean_text.split(":", 1)
            t_cand_words = t_cand.strip().split()
            if len(t_cand_words) <= 2 and b_cand.strip():
                target = t_cand.strip()
                body = b_cand.strip()

        author_name = ctx.author.display_name
        ch_name = getattr(ctx.channel, "name", "chat")
        tg_payload = f"🎮 [{author_name} в Discord #{ch_name}]:\n{body}"

        # Отправляем через telegram_user_service
        sent_ok = False
        resolved_name = target
        err_msg = ""
        try:
            assistant_path = Path(__file__).resolve().parent.parent / "Assistant"
            if str(assistant_path) not in sys.path:
                sys.path.insert(0, str(assistant_path))
            from telegram_user_service import global_tg_service
            
            ok, r_name, r_msg = await asyncio.to_thread(global_tg_service.send_message, target, tg_payload)
            if ok:
                sent_ok = True
                resolved_name = r_name or target
            else:
                err_msg = r_msg
        except Exception as e:
            err_msg = str(e)

        # Пушим событие в мост discord_incoming.json для десктопного приложения
        try:
            from discord_bridge import global_discord_bridge
            global_discord_bridge.push_incoming(
                event_type="discord_to_telegram",
                author=author_name,
                author_id=ctx.author.id,
                content=f"!tg {clean_text}",
                reply=f"📱 Отправлено в Telegram ({resolved_name}): {body}" if sent_ok else f"⚠️ Ошибка отправки в Telegram: {err_msg}",
                channel_name=ch_name,
                channel_id=ctx.channel.id,
                guild_name=ctx.guild.name if ctx.guild else "Direct Message"
            )
        except Exception:
            pass

        if sent_ok:
            embed = discord.Embed(
                title="📱 Мост: Discord ➡️ Telegram",
                description=f"✅ Сообщение успешно доставлено в Telegram (**{resolved_name}**):\n\n> {body}",
                color=0x22c55e
            )
            embed.set_footer(text=f"Отправитель: {author_name} | NoiraLimai Bridge")
            await ctx.send(embed=embed)
        else:
            await ctx.send(f"⚠️ Не удалось доставить сообщение в Telegram: {err_msg}")

    @commands.command(name="bothelp", aliases=["help", "помощь", "команды"], help="Список всех доступных команд бота")
    async def pc_bot_help(self, ctx: commands.Context):
        p = ctx.prefix
        embed = discord.Embed(
            title="📖 Команды Discord-бота NoiraLimai",
            description="Умная ИИ-помощница для трансляции экрана, музыки и управления ПК.\n"
                        "🔒 *Команды с замком требуют подтверждения мастер-паролем владельца.*",
            color=0x38bdf8
        )

        sec_cmds = (
            f"`{p}auth <пароль>` / `<мастер-пароль в ЛС>` — авторизовать аккаунт владельца\n"
            f"`{p}lock` / `{p}logout` — заблокировать доступ к управлению ПК\n"
            f"`{p}authstatus` — проверить статус доступа текущего аккаунта\n"
            f"`{p}authlist` — список авторизованных пользователей ПК"
        )
        embed.add_field(name="🔒 Безопасность и Авторизация", value=sec_cmds, inline=False)

        music_cmds = (
            f"`{p}play <песня/ссылка>` — включить трек (YouTube, SoundCloud, радио, ссылка)\n"
            f"`{p}pause` / `{p}resume` — пауза и возобновление\n"
            f"`{p}skip` — пропустить текущий трек\n"
            f"`{p}stop` — остановить и очистить очередь\n"
            f"`{p}queue` — посмотреть очередь треков\n"
            f"`{p}remove <номер>` / `{p}rm <номер>` — удалить трек из очереди по номеру\n"
            f"`{p}nowplaying` — информация о текущем треке\n"
            f"`{p}volume <0-100>` — настройка громкости музыки\n"
            f"`{p}cpl <название>` / `{p}create playlist <название>` — создать плейлист (треки вводятся в чат)\n"
            f"`{p}spl` / `{p}save playlist` — сохранить плейлист после ввода треков\n"
            f"`{p}pl <название/ссылка>` — включить плейлист или импортировать по ссылке (Spotify / Яндекс.Музыка)\n"
            f"`{p}pls` / `{p}playlists` — список сохраненных плейлистов\n"
            f"`{p}addtrack <название>` — добавить текущий играющий трек в плейлист\n"
            f"`{p}pledit <название>` — показать треки; `add <трек>` / `del <номер|название>` — редактировать\n"
            f"`{p}delpl <название>` — удалить плейлист целиком\n"
            f"`{p}join` / `{p}leave` — подключить/отключить бота от голосового канала"
        )
        embed.add_field(name="🎵 Музыка в голосовом канале (Для всех)", value=music_cmds, inline=False)

        screen_cmds = (
            f"🔒 `{p}screen` — сделать мгновенный скриншот экрана (CS2, рабочий стол)\n"
            f"🔒 `{p}clip [3-15]` — записать короткий видеоклип экрана в MP4\n"
            f"🔒 `{p}livestream` — запустить живую веб-трансляцию экрана (30 FPS)\n"
            f"🔒 `{p}stopstream` — выключить сервер трансляции\n"
            f"🔒 `{p}watch [сек]` — непрерывное обновление скриншота в чате\n"
            f"🔒 `{p}unwatch` — остановить режим наблюдения"
        )
        embed.add_field(name="🖥️ Трансляция экрана и Клипы (Владелец)", value=screen_cmds, inline=False)

        pc_cmds = (
            f"🔒 `{p}status` — процессор, видеокарта, память и текущая активная игра\n"
            f"🔒 `{p}chat <вопрос>` — задать вопрос искусственному интеллекту NoiraLimai\n"
            f"🔒 `{p}say <текст>` — озвучить фразу голосом через колонки ПК\n"
            f"🔒 `{p}tg <текст>` — отправить сообщение в Telegram (в Избранное или `!tg Контакт: текст`)"
        )
        embed.add_field(name="⚙️ Состояние ПК и Управление (Владелец)", value=pc_cmds, inline=False)

        embed.set_footer(text="NoiraLimai • Интеграция Discord с защитой мастер-паролем")
        await ctx.send(embed=embed)


async def setup(bot: commands.Bot):
    start_time = getattr(bot, "start_time", time.time())
    await bot.add_cog(PCCog(bot, start_time))
