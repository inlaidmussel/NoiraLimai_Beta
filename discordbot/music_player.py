"""
music_player.py - Музыкальный модуль для Discord-бота NoiraLimai.
Поддерживает воспроизведение музыки из YouTube, SoundCloud, прямых аудио-потоков,
веб-радио и локальных файлов в голосовом канале Discord через FFmpeg и yt-dlp.
"""

import sys
import os
import io
import time
import socket
import json
import asyncio
import itertools
import logging
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple
import discord
from discord.ext import commands
import yt_dlp

from playlist_manager import (
    get_playlist,
    save_playlist,
    delete_playlist,
    list_playlists,
    add_track_to_playlist,
    remove_track_from_playlist,
    parse_external_playlist_tracks,
    _clean_name,
)

_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from shared.activity_logger import global_discord_activity_logger

logger = logging.getLogger("DiscordBot")

# Предварительная загрузка Opus
if not discord.opus.is_loaded():
    try:
        discord.opus._load_default()
    except Exception:
        pass

# Настройки FFmpeg для стабильного сетевого воспроизведения без прерываний
FFMPEG_BEFORE_OPTIONS = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
FFMPEG_OPTIONS = "-vn"


def check_port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        s.close()
        return True
    except Exception:
        return False


def get_best_music_proxy() -> Optional[str]:
    """
    Автоматически определяет доступный рабочий прокси для yt-dlp и FFmpeg:
    1. Настройка 'proxy' в discord_config.json (с проверкой доступности)
    2. Системные переменные HTTP_PROXY / HTTPS_PROXY
    3. Локальные HTTP-шлюзы (10809, 7890, 8080)
    4. Локальные SOCKS5-шлюзы (10808, 7891, 2080, 1080)
    """
    chosen_proxy = None

    # 1. Из файла конфигурации бота
    try:
        cfg_path = Path(__file__).resolve().parent / "discord_config.json"
        if cfg_path.exists():
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            p = cfg.get("proxy", "").strip()
            if p:
                # Если указан локальный адрес 127.0.0.1, проверим открыт ли порт
                if "127.0.0.1" in p or "localhost" in p:
                    try:
                        port_str = p.split(":")[-1].split("/")[0]
                        if check_port_open("127.0.0.1", int(port_str)):
                            chosen_proxy = p
                    except Exception:
                        chosen_proxy = p
                else:
                    chosen_proxy = p
    except Exception:
        pass

    # 2. Системные переменные окружения
    if not chosen_proxy:
        for env_var in ["HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"]:
            val = os.environ.get(env_var)
            if val:
                chosen_proxy = val.strip()
                break

    # 3. Авто-детекция локального HTTP-прокси (Xray / Sing-box / Happ / Clash)
    if not chosen_proxy:
        for port in [10809, 7890, 8080]:
            if check_port_open("127.0.0.1", port):
                chosen_proxy = f"http://127.0.0.1:{port}"
                break

    # 4. Авто-детекция локального SOCKS5-прокси
    if not chosen_proxy:
        for port in [10808, 7891, 2080, 1080]:
            if check_port_open("127.0.0.1", port):
                chosen_proxy = f"socks5://127.0.0.1:{port}"
                break

    # Экспортируем в окружение для сторонних подсистем (urllib, yt-dlp)
    if chosen_proxy:
        os.environ["HTTP_PROXY"] = chosen_proxy
        os.environ["HTTPS_PROXY"] = chosen_proxy
        os.environ["ALL_PROXY"] = chosen_proxy

    return chosen_proxy


def get_ytdl_options(proxy: Optional[str] = None) -> Dict[str, Any]:
    opts: Dict[str, Any] = {
        "format": "bestaudio/best",
        "extractaudio": True,
        "audioformat": "mp3",
        "outtmpl": "%(extractor)s-%(id)s-%(title)s.%(ext)s",
        "restrictfilenames": True,
        "noplaylist": True,
        "nocheckcertificate": True,
        "ignoreerrors": False,
        "logtostderr": False,
        "quiet": True,
        "no_warnings": True,
        "default_search": "ytsearch",
        "geo_bypass": True,
        "extractor_retries": 3,
        "socket_timeout": 15,
    }
    if proxy:
        opts["proxy"] = proxy
    else:
        opts["source_address"] = "0.0.0.0"
    return opts


class Song:
    def __init__(self, data: Dict[str, Any], requester: str):
        self.data = data
        self.requester = requester
        self.title = data.get("title", "Неизвестный трек")
        self.url = data.get("url", "")
        self.webpage_url = data.get("webpage_url", data.get("url", ""))
        self.duration = data.get("duration", 0)
        self.thumbnail = data.get("thumbnail", "")
        self.uploader = data.get("uploader", "Неизвестный исполнитель")

    def format_duration(self) -> str:
        if not self.duration:
            return "🔴 Прямой эфир"
        mins, secs = divmod(int(self.duration), 60)
        hours, mins = divmod(mins, 60)
        if hours > 0:
            return f"{hours:02d}:{mins:02d}:{secs:02d}"
        return f"{mins:02d}:{secs:02d}"


class LazySong(Song):
    """
    Ленивый трек плейлиста. Извлекает прямую аудио-ссылку
    только в момент начала реального воспроизведения,
    благодаря чему большие плейлисты (50+ треков) загружаются моментально за секунду.
    """
    def __init__(self, query: str, requester: str = "Плейлист"):
        super().__init__({
            "title": query,
            "url": "",
            "webpage_url": query if (query.startswith("http://") or query.startswith("https://")) else "",
            "duration": 0,
            "thumbnail": "",
            "uploader": "Плейлист"
        }, requester)
        self.query = query
        self.is_lazy = True

    def format_duration(self) -> str:
        if self.duration > 0:
            return super().format_duration()
        return "⏱️ Плейлист"


class MusicQueue:
    def __init__(self):
        self._queue: List[Song] = []
        self.current: Optional[Song] = None
        self.volume: float = 0.10  # 10% (комфортная громкость по умолчанию)
        self.loop: bool = False

    def add(self, song: Song):
        self._queue.append(song)

    def remove(self, index: int) -> Optional[Song]:
        """Удаляет трек из очереди по порядковому номеру (1-based)."""
        if 1 <= index <= len(self._queue):
            return self._queue.pop(index - 1)
        return None

    def next(self) -> Optional[Song]:
        if self.loop and self.current:
            return self.current
        if self._queue:
            self.current = self._queue.pop(0)
            return self.current
        self.current = None
        return None

    def clear(self):
        self._queue.clear()
        self.current = None

    def is_empty(self) -> bool:
        return len(self._queue) == 0

    @property
    def queue_list(self) -> List[Song]:
        return list(self._queue)


class MusicCog(commands.Cog, name="Музыка"):
    """Управление музыкой и воспроизведением в голосовых каналах"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.queues: Dict[int, MusicQueue] = {}
        self._playlist_drafts: Dict[Tuple[int, int], Dict[str, Any]] = {}

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        """Отслеживает перемещения владельца между голосовыми каналами и следует за ним."""
        if member.bot:
            return
        from security import get_discord_owner_id, global_security
        owner_id = get_discord_owner_id()
        is_owner = (bool(owner_id) and member.id == owner_id) or (member.id in global_security.authorized_users)
        if not is_owner:
            return

        # Фиксируем текущий активный сервер владельца
        if after.channel:
            try:
                from discord_bridge import global_discord_bridge
                global_discord_bridge._last_owner_guild_id = member.guild.id
            except Exception:
                pass

        # Если бот уже сидел в войсе с владельцем на этом сервере, и владелец перешел в другой канал:
        vc = member.guild.voice_client
        if vc and vc.is_connected() and before.channel and vc.channel and vc.channel.id == before.channel.id:
            if after.channel and after.channel.id != before.channel.id:
                try:
                    await vc.move_to(after.channel)
                    logger.info(f"Бот последовал за владельцем в #{after.channel.name} ({member.guild.name})")
                    global_discord_activity_logger.log_voice("Авто-следование за владельцем в", channel=after.channel.name, server=member.guild.name, user=member.display_name, status="success")
                except Exception as e:
                    logger.warning(f"Не удалось переместиться за владельцем: {e}")

    def get_queue(self, guild_id: int) -> MusicQueue:
        if guild_id not in self.queues:
            self.queues[guild_id] = MusicQueue()
        return self.queues[guild_id]

    def _extract_track_data(self, query: str) -> dict:
        proxy = get_best_music_proxy()
        is_url = query.startswith("http://") or query.startswith("https://")

        # Попытка 1: через обнаруженный прокси (или напрямую, если прокси нет)
        try:
            opts = get_ytdl_options(proxy=proxy)
            with yt_dlp.YoutubeDL(opts) as ydl:
                data = ydl.extract_info(query, download=False)
                if data:
                    return data
        except Exception as e1:
            logger.warning(f"Ошибка при первичном поиске трека ({e1}). Пробуем альтернативные источники...")

            # Попытка 2: если это текстовый поиск (не прямая ссылка), используем резервный поиск SoundCloud!
            # SoundCloud не подвержен DNS-блокировкам и содержит практически любые треки
            if not is_url:
                try:
                    clean_query = query.replace("ytsearch:", "").replace("scsearch:", "").strip()
                    opts_sc = get_ytdl_options(proxy=None)
                    with yt_dlp.YoutubeDL(opts_sc) as ydl_sc:
                        data_sc = ydl_sc.extract_info(f"scsearch1:{clean_query}", download=False)
                        if data_sc and "entries" in data_sc and data_sc["entries"]:
                            logger.info(f"Трек успешно найден через резервный SoundCloud: {clean_query}")
                            return data_sc
                except Exception as e_sc:
                    logger.warning(f"Резервный поиск SoundCloud также завершился с ошибкой: {e_sc}")

            # Попытка 3: инвертируем прокси (если был указан — пробуем напрямую, если не было — пробуем локальный 10809)
            alt_proxy = None if proxy else "http://127.0.0.1:10809"
            try:
                opts2 = get_ytdl_options(proxy=alt_proxy)
                with yt_dlp.YoutubeDL(opts2) as ydl2:
                    data = ydl2.extract_info(query, download=False)
                    if data:
                        return data
            except Exception:
                raise e1

        raise ValueError("Не удалось получить аудио-поток по данному запросу.")

    async def _ensure_voice(self, ctx: commands.Context) -> Optional[discord.VoiceClient]:
        """Убеждается, что бот подключен к голосовому каналу автора команды."""
        guild = ctx.guild
        if not guild:
            await ctx.send("❌ Эта команда доступна только на сервере.")
            return None

        # 1. Интеллектуальное определение голосового канала автора
        author_channel = None
        if getattr(ctx.author, "voice", None) and ctx.author.voice.channel:
            author_channel = ctx.author.voice.channel
        else:
            # Сканируем все каналы сервера, если кэш voice_state не обновился
            for vc in guild.voice_channels:
                if any(m.id == ctx.author.id for m in vc.members):
                    author_channel = vc
                    break

        # Если автор не сидит в войсе на этом сервере, сканируем ДРУГИЕ серверы бота
        if not author_channel:
            for other_g in self.bot.guilds:
                if other_g.id == guild.id:
                    continue
                for other_vc in other_g.voice_channels:
                    if any(m.id == ctx.author.id for m in other_vc.members):
                        author_channel = other_vc
                        guild = other_g
                        break
                if author_channel:
                    break

        voice_client: Optional[discord.VoiceClient] = guild.voice_client
        if not voice_client:
            for vc in self.bot.voice_clients:
                if vc.guild.id == guild.id:
                    voice_client = vc
                    if vc.is_connected():
                        try:
                            guild._state._add_voice_client(guild.id, vc)
                        except Exception:
                            pass
                    break

        # 2. Если автор не найден в войсе:
        if not author_channel:
            # Если бот уже сидит в каком-то голосовом канале — используем текущий канал бота!
            if voice_client is not None and voice_client.is_connected():
                return voice_client
            await ctx.send("❌ Вы должны находиться в голосовом канале!")
            return None

        # 3. Если voice_client уже существует и подключен
        if voice_client is not None and voice_client.is_connected():
            if voice_client.channel != author_channel:
                try:
                    await voice_client.move_to(author_channel)
                except Exception as e_mv:
                    logger.warning(f"Ошибка перемещения в канал {author_channel.name}: {e_mv}")
            return voice_client

        # 4. Очищаем устаревшие войс-клиенты на ДРУГИХ серверах (Discord разрешает только 1 войс глобально)
        for old_vc in list(self.bot.voice_clients):
            if old_vc.guild.id != guild.id or not old_vc.is_connected():
                try:
                    await old_vc.disconnect(force=True)
                except Exception:
                    pass

        # 5. Если бот застрял в зомби-состоянии на ЭТОМ сервере (me.voice есть, а подключенного voice_client нет)
        if guild.me.voice and (voice_client is None or not voice_client.is_connected()):
            logger.info("Сброс зомби-состояния Discord (me.voice без активного voice_client)...")
            if voice_client is not None:
                try:
                    await voice_client.disconnect(force=True)
                except Exception:
                    pass
            try:
                await guild.change_voice_state(channel=None)
            except Exception:
                pass
            await asyncio.sleep(0.4)

        # 6. Подключаемся заново с таймаутом
        try:
            voice_client = await author_channel.connect(timeout=15.0, reconnect=True)
            logger.info(f"Успешное подключение к голосовому каналу: {author_channel.name}")
            return voice_client
        except discord.ClientException:
            # Уже подключен
            if guild.voice_client and guild.voice_client.is_connected():
                return guild.voice_client
            for vc in self.bot.voice_clients:
                if vc.guild.id == guild.id and vc.is_connected():
                    return vc
        except Exception as e:
            logger.error(f"Не удалось подключиться к каналу {author_channel.name}: {e}", exc_info=True)
            if guild.voice_client and guild.voice_client.is_connected():
                return guild.voice_client
            for vc in self.bot.voice_clients:
                if vc.guild.id == guild.id and vc.is_connected():
                    return vc
            await ctx.send(f"❌ Ошибка подключения к голосовому каналу: {e}")
            return None

    async def _play_next(self, ctx_or_guild: Any):
        """Воспроизводит следующий трек из очереди."""
        from config import load_config
        cfg = load_config()
        allowed = [str(c).strip() for c in cfg.get("allowed_channels", []) if str(c).strip()]

        guild = None
        send_target = None

        if hasattr(ctx_or_guild, "guild"):
            guild = ctx_or_guild.guild
            send_target = ctx_or_guild
        elif hasattr(ctx_or_guild, "voice_client"):
            guild = ctx_or_guild
            send_target = None
        else:
            return

        # Если в настройках задан конкретный канал, пишем информацию о треке строго в него
        if allowed and guild:
            for c_id in allowed:
                try:
                    ch = guild.get_channel(int(c_id)) or self.bot.get_channel(int(c_id))
                    if ch:
                        send_target = ch
                        break
                except Exception:
                    pass

        if not send_target and guild and guild.text_channels:
            send_target = guild.text_channels[0]

        queue = self.get_queue(guild.id)
        voice_client: Optional[discord.VoiceClient] = guild.voice_client

        if not voice_client or not voice_client.is_connected():
            return

        next_song = queue.next()
        if not next_song:
            # Очередь пуста
            return

        # Если это отложенный трек из плейлиста (LazySong), извлекаем аудио-URL сейчас
        if getattr(next_song, "is_lazy", False) or not next_song.url:
            try:
                loop = asyncio.get_event_loop()
                raw_q = getattr(next_song, "query", next_song.title)
                data = await loop.run_in_executor(None, lambda: self._extract_track_data(raw_q))
                if "entries" in data and data["entries"]:
                    data = data["entries"][0]
                next_song.data = data
                next_song.title = data.get("title", next_song.title)
                next_song.url = data.get("url", "")
                next_song.webpage_url = data.get("webpage_url", data.get("url", ""))
                next_song.duration = data.get("duration", 0)
                next_song.thumbnail = data.get("thumbnail", "")
                next_song.uploader = data.get("uploader", "")
                next_song.is_lazy = False
            except Exception as e:
                logger.error(f"Ошибка разрешения трека плейлиста {next_song.title}: {e}")
                if send_target and hasattr(send_target, "send"):
                    try:
                        await send_target.send(f"⚠️ Не удалось загрузить трек `{next_song.title}` из плейлиста, пропускаю...")
                    except Exception:
                        pass
                await self._play_next(ctx_or_guild)
                return

        before_opts = FFMPEG_BEFORE_OPTIONS
        proxy = get_best_music_proxy()
        if proxy and (next_song.url.startswith("http://") or next_song.url.startswith("https://")):
            before_opts = f"-http_proxy {proxy} {FFMPEG_BEFORE_OPTIONS}"

        try:
            try:
                source = discord.FFmpegPCMAudio(
                    next_song.url,
                    before_options=before_opts,
                    options=FFMPEG_OPTIONS
                )
            except Exception:
                source = discord.FFmpegPCMAudio(
                    next_song.url,
                    before_options=FFMPEG_BEFORE_OPTIONS,
                    options=FFMPEG_OPTIONS
                )
            transformer = discord.PCMVolumeTransformer(source, volume=queue.volume)

            def after_play(error):
                if error:
                    logger.error(f"[!] Ошибка воспроизведения трека: {error}", exc_info=True)
                else:
                    logger.info("Воспроизведение трека успешно завершено.")
                # Рекурсивно вызываем воспроизведение следующего трека через ивент-луп
                asyncio.run_coroutine_threadsafe(self._play_next(ctx_or_guild), self.bot.loop)

            logger.info(f"Запуск воспроизведения: {next_song.title} (URL: {next_song.url[:60]}...)")
            voice_client.play(transformer, after=after_play)

            # Запись в журнал активности
            global_discord_activity_logger.log_music(
                "Воспроизведение",
                next_song.title,
                user=next_song.requester,
                server=guild.name if guild else "",
                channel=voice_client.channel.name if voice_client.channel else "",
                details=f"Длительность: {next_song.format_duration()} | Громкость: {int(queue.volume * 100)}%",
                status="success"
            )

            # Отправляем сообщение о старте воспроизведения
            embed = discord.Embed(
                title="🎵 Сейчас играет",
                description=f"[{next_song.title}]({next_song.webpage_url})",
                color=0x38bdf8
            )
            embed.add_field(name="⏱️ Длительность", value=next_song.format_duration(), inline=True)
            embed.add_field(name="👤 Запросил", value=next_song.requester, inline=True)
            embed.add_field(name="🔊 Громкость", value=f"{int(queue.volume * 100)}%", inline=True)
            if next_song.thumbnail:
                embed.set_thumbnail(url=next_song.thumbnail)
            embed.set_footer(text="NoiraLimai Music Player")

            if send_target and hasattr(send_target, "send"):
                try:
                    await send_target.send(embed=embed)
                except Exception:
                    pass

        except Exception as e:
            logger.error(f"Ошибка запуска воспроизведения: {e}", exc_info=True)
            if send_target and hasattr(send_target, "send"):
                try:
                    await send_target.send(f"⚠️ Ошибка воспроизведения трека: {e}")
                except Exception:
                    pass
            await self._play_next(ctx_or_guild)

    async def _play_next_coro(self, ctx: commands.Context):
        self._play_next(ctx)

    @commands.command(name="join", aliases=["connect", "войти"], help="Подключить бота в ваш голосовой канал")
    async def join_channel(self, ctx: commands.Context):
        vc = await self._ensure_voice(ctx)
        if vc:
            global_discord_activity_logger.log_voice("Подключение к", channel=vc.channel.name, server=ctx.guild.name, user=ctx.author.display_name, status="success")
            await ctx.send(f"🔊 Подключилась к каналу **{vc.channel.name}**!")

    @commands.command(name="leave", aliases=["disconnect", "выйти", "отключить"], help="Отключить бота от голосового канала")
    async def leave_channel(self, ctx: commands.Context):
        voice_client: Optional[discord.VoiceClient] = ctx.guild.voice_client
        if not voice_client:
            for vc in self.bot.voice_clients:
                if vc.guild.id == ctx.guild.id:
                    voice_client = vc
                    break

        if voice_client and voice_client.is_connected():
            queue = self.get_queue(ctx.guild.id)
            queue.clear()
            await voice_client.disconnect(force=True)
            global_discord_activity_logger.log_voice("Отключение от голосового канала", server=ctx.guild.name, user=ctx.author.display_name, status="info")
            await ctx.send("👋 Отключилась от голосового канала. Очередь очищена.")
        else:
            # На случай зомби-состояния
            if ctx.guild.me.voice:
                try:
                    await ctx.guild.change_voice_state(channel=None)
                except Exception:
                    pass
                await ctx.send("👋 Сброшено зависшее голосовое подключение.")
            else:
                await ctx.send("❌ Бот не подключен ни к какому голосовому каналу.")

    @commands.command(name="stop", aliases=["остановить", "стоп"], help="Остановить воспроизведение и очистить очередь")
    async def stop_music(self, ctx: commands.Context):
        queue = self.get_queue(ctx.guild.id)
        queue.clear()
        voice_client: Optional[discord.VoiceClient] = ctx.guild.voice_client
        if voice_client and (voice_client.is_playing() or voice_client.is_paused()):
            voice_client.stop()
            global_discord_activity_logger.log_music("Остановка музыки", "Очередь очищена", user=ctx.author.display_name, server=ctx.guild.name, status="info")
            await ctx.send("⏹️ Воспроизведение остановлено, очередь музыки очищена.")
        else:
            await ctx.send("⏹️ Очередь музыки очищена.")

    @commands.command(name="play", aliases=["p", "включи", "плей"], help="Включить музыку по названию или ссылке (YouTube, SoundCloud, Web-поток)")
    async def play_music(self, ctx: commands.Context, *, query: str):
        voice_client = await self._ensure_voice(ctx)
        if not voice_client:
            return

        loading_msg = await ctx.send(f"🔍 Ищу: **{query}**...")

        # Запускаем извлечение метаданных в отдельном пуле потоков
        loop = asyncio.get_event_loop()
        try:
            # Проверяем, не локальный ли это файл
            if os.path.exists(query):
                data = {
                    "title": os.path.basename(query),
                    "url": os.path.abspath(query),
                    "webpage_url": "",
                    "duration": 0,
                    "thumbnail": "",
                    "uploader": "Локальный файл"
                }
            else:
                data = await loop.run_in_executor(
                    None,
                    lambda: self._extract_track_data(query)
                )
                if "entries" in data:
                    entries = [e for e in data["entries"] if e]
                    if not entries:
                        await loading_msg.edit(content=f"❌ Ничего не найдено по запросу: `{query}`")
                        return
                    data = entries[0]

        except Exception as e:
            await loading_msg.edit(content=f"❌ Ошибка поиска трека: {e}")
            return

        song = Song(data, ctx.author.display_name)
        queue = self.get_queue(ctx.guild.id)

        # Если трек уже играет - добавляем в очередь
        if voice_client.is_playing() or voice_client.is_paused():
            queue.add(song)
            embed = discord.Embed(
                title="➕ Добавлено в очередь",
                description=f"[{song.title}]({song.webpage_url})",
                color=0x8b5cf6
            )
            embed.add_field(name="⏱️ Длительность", value=song.format_duration(), inline=True)
            embed.add_field(name="🔢 Позиция", value=str(len(queue.queue_list)), inline=True)
            if song.thumbnail:
                embed.set_thumbnail(url=song.thumbnail)
            embed.set_footer(text=f"Запросил {song.requester}")
            await loading_msg.edit(content=None, embed=embed)
        else:
            queue.add(song)
            try:
                await loading_msg.delete()
            except Exception:
                pass
            await self._play_next(ctx)

    @commands.command(name="pause", aliases=["пауза"], help="Поставить музыку на паузу")
    async def pause_music(self, ctx: commands.Context):
        voice_client: Optional[discord.VoiceClient] = ctx.guild.voice_client
        if voice_client and voice_client.is_playing():
            voice_client.pause()
            queue = self.get_queue(ctx.guild.id)
            track_name = queue.current.title if queue.current else "музыка"
            global_discord_activity_logger.log_music("Пауза", track_name, user=ctx.author.display_name, server=ctx.guild.name, status="info")
            await ctx.send("⏸️ Воспроизведение приостановлено.")
        else:
            await ctx.send("❌ Музыка сейчас не воспроизводится.")

    @commands.command(name="resume", aliases=["продолжить"], help="Продолжить воспроизведение")
    async def resume_music(self, ctx: commands.Context):
        voice_client: Optional[discord.VoiceClient] = ctx.guild.voice_client
        if voice_client and voice_client.is_paused():
            voice_client.resume()
            queue = self.get_queue(ctx.guild.id)
            track_name = queue.current.title if queue.current else "музыка"
            global_discord_activity_logger.log_music("Возобновление", track_name, user=ctx.author.display_name, server=ctx.guild.name, status="info")
            await ctx.send("▶️ Музыка возобновлена.")
        else:
            await ctx.send("❌ Музыка не на паузе.")

    @commands.command(name="skip", aliases=["next", "скип"], help="Пропустить текущий трек")
    async def skip_music(self, ctx: commands.Context):
        voice_client: Optional[discord.VoiceClient] = ctx.guild.voice_client
        if voice_client and (voice_client.is_playing() or voice_client.is_paused()):
            queue = self.get_queue(ctx.guild.id)
            track_name = queue.current.title if queue.current else "трек"
            voice_client.stop()
            global_discord_activity_logger.log_music("Пропуск трека", track_name, user=ctx.author.display_name, server=ctx.guild.name, status="info")
            await ctx.send("⏭️ Трек пропущен!")
        else:
            await ctx.send("❌ Нет играющего трека для пропуска.")

    @commands.command(name="queue", aliases=["q", "очередь"], help="Показать текущую очередь музыки")
    async def show_queue(self, ctx: commands.Context):
        queue = self.get_queue(ctx.guild.id)
        current = queue.current
        items = queue.queue_list

        if not current and not items:
            await ctx.send("📭 Очередь музыки пуста.")
            return

        embed = discord.Embed(title="📜 Очередь музыки NoiraLimai", color=0x38bdf8)
        if current:
            embed.add_field(
                name="▶️ Сейчас играет:",
                value=f"**[{current.title}]({current.webpage_url})** `[{current.format_duration()}]` (запросил {current.requester})",
                inline=False
            )

        if items:
            lines = []
            for idx, song in enumerate(items[:10], start=1):
                lines.append(f"`{idx}.` **[{song.title}]({song.webpage_url})** `[{song.format_duration()}]` — *{song.requester}*")
            if len(items) > 10:
                lines.append(f"... и еще {len(items) - 10} треков.")
            embed.add_field(name="📋 Далее в очереди:", value="\n".join(lines), inline=False)

        await ctx.send(embed=embed)

    @commands.command(name="remove", aliases=["rm", "del", "delete", "удалить", "удали"], help="Удалить трек из очереди по номеру (например, !remove 2)")
    async def remove_track(self, ctx: commands.Context, index: Optional[int] = None):
        if index is None:
            await ctx.send(
                f"ℹ️ Укажите номер трека для удаления из очереди (например: `{ctx.prefix}remove 2`).\n"
                f"Посмотреть номера треков можно командой `{ctx.prefix}queue`."
            )
            return

        queue = self.get_queue(ctx.guild.id)
        if queue.is_empty():
            await ctx.send("📭 Очередь музыки пуста, нечего удалять.")
            return

        total = len(queue.queue_list)
        if index < 1 or index > total:
            await ctx.send(f"❌ Неверный номер трека! В очереди сейчас {total} трек(ов). Укажите номер от 1 до {total}.")
            return

        removed = queue.remove(index)
        if not removed:
            await ctx.send("❌ Не удалось найти трек с указанным номером.")
            return

        embed = discord.Embed(
            title="🗑️ Трек удален из очереди",
            description=f"`#{index}` **[{removed.title}]({removed.webpage_url})** `[{removed.format_duration()}]`",
            color=0xef4444
        )
        embed.set_footer(text=f"Удалил: {ctx.author.display_name} • Осталось треков в очереди: {len(queue.queue_list)}")
        await ctx.send(embed=embed)

    @commands.command(name="nowplaying", aliases=["np", "трек"], help="Информация о текущем треке")
    async def now_playing(self, ctx: commands.Context):
        queue = self.get_queue(ctx.guild.id)
        current = queue.current
        if not current:
            await ctx.send("❌ Сейчас ничего не играет.")
            return

        embed = discord.Embed(
            title="🎵 Текущий трек",
            description=f"[{current.title}]({current.webpage_url})",
            color=0x38bdf8
        )
        embed.add_field(name="⏱️ Длительность", value=current.format_duration(), inline=True)
        embed.add_field(name="👤 Исполнитель / Канал", value=current.uploader, inline=True)
        embed.add_field(name="🙋‍♂️ Запросил", value=current.requester, inline=True)
        if current.thumbnail:
            embed.set_thumbnail(url=current.thumbnail)
        await ctx.send(embed=embed)

    @commands.command(name="volume", aliases=["vol", "громкость"], help="Установить громкость (0-100)")
    async def set_volume(self, ctx: commands.Context, volume: int):
        if not 0 <= volume <= 100:
            await ctx.send("❌ Громкость должна быть от 0 до 100!")
            return

        queue = self.get_queue(ctx.guild.id)
        queue.volume = volume / 100.0

        voice_client: Optional[discord.VoiceClient] = ctx.guild.voice_client
        if voice_client and voice_client.source:
            if hasattr(voice_client.source, "volume"):
                voice_client.source.volume = queue.volume

        await ctx.send(f"🔊 Громкость установлена на **{volume}%**")

    # =========================================================================
    # СИСТЕМА ПЛЕЙЛИСТОВ (Playlist System)
    # =========================================================================

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        """Перехватывает названия треков, пока пользователь находится в режиме составления плейлиста."""
        if message.author.bot or not message.guild:
            return

        key = (message.guild.id, message.author.id)
        draft = self._playlist_drafts.get(key)
        if not draft:
            return

        # Проверяем, что сообщение отправлено в тот же канал, где был вызван !cpl
        if message.channel.id != draft.get("channel_id"):
            return

        content = message.content.strip()
        if not content:
            return

        # Игнорируем команды бота (чтобы пользователь мог выполнить !save playlist или !spl)
        pfx = self.bot.command_prefix
        if isinstance(pfx, (list, tuple)):
            if any(content.startswith(p) for p in pfx):
                return
        elif content.startswith(str(pfx)) or content.startswith("/") or content.startswith("!"):
            return

        # Добавляем введенные строки как названия треков
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if not lines:
            return

        for line in lines:
            draft["tracks"].append(line)

        try:
            await message.add_reaction("🎵")
        except Exception:
            pass

        count = len(draft["tracks"])
        pl_name = draft["name"]
        if len(lines) == 1:
            await message.channel.send(
                f"➕ В плейлист **«{pl_name}»** добавлен трек **#{count}**: `{lines[0]}`\n"
                f"*Отправьте следующий трек или завершите: `!save playlist` / `!spl`*"
            )
        else:
            await message.channel.send(
                f"➕ В плейлист **«{pl_name}»** добавлено **{len(lines)}** треков (всего: **{count}**).\n"
                f"*Отправьте следующий трек или завершите: `!save playlist` / `!spl`*"
            )

    @commands.command(name="create", aliases=["создать"], help="Создать плейлист: !create playlist <название>")
    async def create_cmd(self, ctx: commands.Context, *, args: str = ""):
        lower = args.lower().strip()
        if lower.startswith("playlist "):
            name = args.strip()[len("playlist "):].strip()
        elif lower.startswith("плейлист "):
            name = args.strip()[len("плейлист "):].strip()
        elif lower.startswith("pl "):
            name = args.strip()[len("pl "):].strip()
        elif lower.startswith("пл "):
            name = args.strip()[len("пл "):].strip()
        else:
            name = args.strip()
        await self._start_playlist_creation(ctx, name)

    @commands.command(name="cpl", aliases=["createplaylist", "создатьплейлист"], help="Создать плейлист: !cpl <название>")
    async def cpl_cmd(self, ctx: commands.Context, *, name: str = ""):
        await self._start_playlist_creation(ctx, name)

    async def _start_playlist_creation(self, ctx: commands.Context, raw_name: str):
        name = _clean_name(raw_name)
        if not name:
            await ctx.send("❌ Укажите название плейлиста!\nПример: `!cpl \"Любимый Рок\"` или `!create playlist Любимый Рок`")
            return

        key = (ctx.guild.id, ctx.author.id)
        self._playlist_drafts[key] = {
            "name": name,
            "tracks": [],
            "started_at": time.time(),
            "channel_id": ctx.channel.id
        }

        embed = discord.Embed(
            title=f"📝 Создание плейлиста «{name}»",
            description=(
                f"Режим добавления треков активирован!\n\n"
                f"**Как добавлять треки:**\n"
                f"Просто отправляйте названия песен или ссылки на YouTube/SoundCloud в этот чат (по одному или списком).\n\n"
                f"**Команды завершения:**\n"
                f"• `!save playlist` или `!spl` — сохранить плейлист\n"
                f"• `!cancelpl` — отменить создание"
            ),
            color=0x8B5CF6
        )
        embed.set_footer(text=f"Автор: {ctx.author.display_name} • Отправьте первый трек...")
        await ctx.send(embed=embed)

    @commands.command(name="save", aliases=["сохранить"], help="Сохранить плейлист: !save playlist")
    async def save_cmd(self, ctx: commands.Context, *, args: str = ""):
        await self._save_playlist_draft(ctx, args)

    @commands.command(name="spl", aliases=["saveplaylist", "сохранитьплейлист"], help="Сохранить плейлист: !spl")
    async def spl_cmd(self, ctx: commands.Context, *, args: str = ""):
        await self._save_playlist_draft(ctx, args)

    async def _save_playlist_draft(self, ctx: commands.Context, args: str = ""):
        key = (ctx.guild.id, ctx.author.id)
        draft = self._playlist_drafts.get(key)

        # Если черновика нет, но пользователь передал !save playlist <name>, сохраняем текущую очередь воспроизведения
        if not draft:
            queue = self.get_queue(ctx.guild.id)
            clean_args = args.strip()
            if clean_args.lower().startswith("playlist "):
                clean_args = clean_args.split(" ", 1)[1].strip()
            elif clean_args.lower().startswith("плейлист "):
                clean_args = clean_args.split(" ", 1)[1].strip()
            name = _clean_name(clean_args)
            
            if name and (queue.current or queue.queue_list):
                tracks = []
                if queue.current:
                    tracks.append(queue.current.webpage_url or queue.current.title)
                for s in queue.queue_list:
                    tracks.append(s.webpage_url or s.title)
                ok, msg = save_playlist(name, tracks, author=ctx.author.display_name)
                if ok:
                    embed = discord.Embed(
                        title="💾 Очередь сохранена в плейлист!",
                        description=f"Плейлист **«{name}»** успешно создан из текущей очереди ({len(tracks)} треков).\nВключить: `!pl {name}`",
                        color=0x22C55E
                    )
                    await ctx.send(embed=embed)
                else:
                    await ctx.send(f"❌ {msg}")
                return

            await ctx.send(
                "❌ Нет активного черновика плейлиста!\n"
                "Сначала начните создание: `!cpl \"Название\"` или `!create playlist Название`."
            )
            return

        # Если в черновике нет треков
        if not draft["tracks"]:
            await ctx.send(
                f"⚠️ В плейлисте **«{draft['name']}»** пока нет ни одного трека!\n"
                f"Отправьте название хотя бы одного трека перед сохранением, или введите `!cancelpl` для отмены."
            )
            return

        name = draft["name"]
        tracks = draft["tracks"]
        ok, msg = save_playlist(name, tracks, author=ctx.author.display_name)
        self._playlist_drafts.pop(key, None)

        if ok:
            embed = discord.Embed(
                title=f"💾 Плейлист «{name}» успешно сохранен!",
                description=(
                    f"• **Количество треков:** `{len(tracks)}`\n"
                    f"• **Автор:** `{ctx.author.display_name}`\n\n"
                    f"▶️ **Чтобы включить плейлист:**\n"
                    f"`!pl {name}` или `!playlist {name}`"
                ),
                color=0x22C55E
            )
            preview = [f"`{idx+1}.` {t}" for idx, t in enumerate(tracks[:5])]
            if len(tracks) > 5:
                preview.append(f"*...и еще {len(tracks)-5} треков*")
            embed.add_field(name="📋 Содержимое плейлиста", value="\n".join(preview), inline=False)
            await ctx.send(embed=embed)
        else:
            await ctx.send(f"❌ Ошибка сохранения: {msg}")

    @commands.command(name="cancelpl", aliases=["cplcancel", "отменапл"], help="Отменить создание плейлиста")
    async def cancel_playlist_draft(self, ctx: commands.Context):
        key = (ctx.guild.id, ctx.author.id)
        draft = self._playlist_drafts.pop(key, None)
        if draft:
            await ctx.send(f"⏹️ Создание плейлиста **«{draft['name']}»** отменено. Черновик очищен.")
        else:
            await ctx.send("ℹ️ У вас нет активного черновика плейлиста.")

    @commands.command(name="playlist", aliases=["pl", "плейлист"], help="Включить плейлист: !playlist <название> или !pl <название>")
    async def playlist_cmd(self, ctx: commands.Context, *, args: str = ""):
        clean_args = args.strip()

        # Если аргументов нет или запрошен список: !pl list
        if not clean_args or clean_args.lower() in ("list", "все", "список"):
            pls = list_playlists()
            if not pls:
                await ctx.send(
                    "📭 Сохраненных плейлистов пока нет.\n"
                    "Создайте первый: `!cpl \"Любимый Рок\"` или `!create playlist Любимый Рок`"
                )
                return
            lines = [f"• **«{p['name']}»** — `{p['count']}` треков (включить: `!pl {p['name']}`)" for p in pls]
            embed = discord.Embed(
                title="📚 Коллекция плейлистов NoiraLimai",
                description="\n".join(lines),
                color=0x8B5CF6
            )
            embed.set_footer(text="Включить: !pl <название> • Посмотреть: !pl view <название> • Удалить: !delpl <название>")
            await ctx.send(embed=embed)
            return

        # Просмотр треков: !pl view <name>
        for view_prefix in ("view ", "показать ", "треки ", "info "):
            if clean_args.lower().startswith(view_prefix):
                target_name = clean_args[len(view_prefix):].strip()
                pl = get_playlist(target_name)
                if not pl:
                    await ctx.send(f"❌ Плейлист «{_clean_name(target_name)}» не найден.")
                    return
                tracks = pl.get("tracks", [])
                lines = [f"`{i+1}.` {t}" for i, t in enumerate(tracks[:20])]
                if len(tracks) > 20:
                    lines.append(f"*...и еще {len(tracks)-20} треков*")
                embed = discord.Embed(
                    title=f"📋 Плейлист «{pl['name']}»",
                    description=f"Всего треков: **{len(tracks)}**\nАвтор: `{pl.get('created_by', 'Неизвестно')}`\n\n" + "\n".join(lines),
                    color=0x38BDF8
                )
                embed.set_footer(text=f"Включить этот плейлист: !pl {pl['name']}")
                await ctx.send(embed=embed)
                return

        # Удаление плейлиста: !pl del <name>
        for del_prefix in ("del ", "delete ", "удалить "):
            if clean_args.lower().startswith(del_prefix):
                target_name = clean_args[len(del_prefix):].strip()
                ok, msg = delete_playlist(target_name)
                if ok:
                    await ctx.send(f"🗑️ {msg}")
                else:
                    await ctx.send(f"❌ {msg}")
                return

        # Запуск плейлиста: !pl <name>
        await self._start_playback_of_playlist(ctx, clean_args)

    @commands.command(name="playlists", aliases=["pls", "плейлисты"], help="Список всех плейлистов")
    async def list_playlists_cmd(self, ctx: commands.Context):
        await self.playlist_cmd(ctx, args="list")

    @commands.command(name="delpl", aliases=["deleteplaylist", "удалитьплейлист"], help="Удалить плейлист: !delpl <название>")
    async def delpl_cmd(self, ctx: commands.Context, *, name: str):
        ok, msg = delete_playlist(name)
        if ok:
            await ctx.send(f"🗑️ {msg}")
        else:
            await ctx.send(f"❌ {msg}")

    @commands.command(name="addtrack", aliases=["liketrack", "вплейлист", "добавитьтрек"], help="Добавить текущий трек в плейлист: !addtrack <название>")
    async def addtrack_cmd(self, ctx: commands.Context, *, playlist_name: str = "Избранное"):
        queue = self.get_queue(ctx.guild.id)
        if not queue.current:
            await ctx.send("❌ Сейчас ничего не играет — нечего добавлять в плейлист.")
            return
        track_label = queue.current.title or queue.current.webpage_url
        ok, msg = add_track_to_playlist(playlist_name, track_label, author=ctx.author.display_name)
        await ctx.send(f"{'❤️' if ok else '❌'} {msg}")

    @commands.command(
        name="pledit",
        aliases=["editpl", "редактироватьплейлист"],
        help="Редактировать плейлист: !pledit <название> [add <трек> | del <номер/название>]",
    )
    async def pledit_cmd(self, ctx: commands.Context, *, args: str = ""):
        raw = (args or "").strip()
        if not raw:
            await ctx.send(
                "✏️ **Редактирование плейлиста (`!pledit` / `!editpl`):**\n"
                "• `!pledit <название>` — показать пронумерованный список треков\n"
                "• `!pledit <название> add <трек или ссылка>` — добавить трек\n"
                "• `!pledit <название> del <номер или часть названия>` — удалить трек"
            )
            return

        import re

        m_act = re.match(
            r'^(?:"([^"]+)"|(.+?))\s+(add|добавить|del|remove|rm|удалить|show|показать)(?:\s+(.*))?$',
            raw,
            re.IGNORECASE,
        )
        if not m_act:
            pl_name = _clean_name(raw)
            action = "show"
            value = ""
        else:
            pl_name = _clean_name((m_act.group(1) or m_act.group(2) or "").strip())
            action = m_act.group(3).strip().lower()
            value = (m_act.group(4) or "").strip()

        if action in ("show", "показать"):
            pl = get_playlist(pl_name)
            if not pl:
                await ctx.send(f"❌ Плейлист **«{pl_name}»** не найден.")
                return
            tracks = pl.get("tracks", [])
            if not tracks:
                await ctx.send(f"📭 Плейлист **«{pl.get('name', pl_name)}»** пуст.")
                return
            preview = [f"`{i}.` {t}" for i, t in enumerate(tracks[:25], 1)]
            more = f"\n…и ещё {len(tracks) - 25} трек(ов)." if len(tracks) > 25 else ""
            await ctx.send(
                f"✏️ **Плейлист «{pl.get('name', pl_name)}» ({len(tracks)} треков):**\n"
                + "\n".join(preview)
                + more
                + "\n\nУдалить: `!pledit " + pl.get("name", pl_name) + " del <номер>` | Добавить: `!pledit " + pl.get("name", pl_name) + " add <трек>`"
            )
            return

        if action in ("add", "добавить"):
            if not value:
                queue = self.get_queue(ctx.guild.id)
                if queue.current:
                    value = queue.current.title or queue.current.webpage_url
            if not value:
                await ctx.send("❌ Укажите название трека или ссылку: `!pledit <название> add <трек>`")
                return
            ok, msg = add_track_to_playlist(pl_name, value, author=ctx.author.display_name)
            await ctx.send(f"{'➕' if ok else '❌'} {msg}")
            return

        if action in ("del", "remove", "rm", "удалить"):
            ok, msg = remove_track_from_playlist(pl_name, value)
            await ctx.send(f"{'🗑️' if ok else '❌'} {msg}")
            return

    async def _start_playback_of_playlist(self, ctx_or_guild: Any, playlist_name: str, target_channel: Optional[Any] = None) -> Tuple[bool, str]:
        name = _clean_name(playlist_name)
        is_url = name.lower().startswith(("http://", "https://")) and (
            "music.yandex." in name.lower() or "open.spotify.com" in name.lower()
        )
        pl: Optional[Dict[str, Any]] = None
        imported_info: Optional[Tuple[str, int]] = None
        if is_url:
            loop = asyncio.get_event_loop()
            try:
                ext_title, ext_tracks = await loop.run_in_executor(None, lambda: parse_external_playlist_tracks(name))
                if ext_tracks:
                    pl_title = ext_title or "Импорт плейлиста"
                    author_name = ctx_or_guild.author.display_name if isinstance(ctx_or_guild, commands.Context) else "Discord"
                    save_playlist(pl_title, ext_tracks, author=author_name)
                    pl = {"name": pl_title, "tracks": ext_tracks}
                    imported_info = (pl_title, len(ext_tracks))
            except Exception as exc:
                logger.warning(f"Ошибка импорта внешнего плейлиста ({name}): {exc}")
        if pl is None and not is_url:
            pl = get_playlist(name)

        is_ctx = isinstance(ctx_or_guild, commands.Context)
        ctx = ctx_or_guild if is_ctx else None
        guild = ctx.guild if is_ctx else ctx_or_guild
        send_func = ctx.send if is_ctx else (target_channel.send if target_channel else None)

        if not pl:
            if is_url:
                msg = "❌ Не удалось импортировать треки по ссылке (проверьте, что плейлист публичный и ссылка корректна)."
            else:
                pls = list_playlists()
                avail = ", ".join([f"«{p['name']}»" for p in pls[:5]]) if pls else "нет"
                msg = f"❌ Плейлист **«{name}»** не найден.\nДоступные: {avail}\nПосмотреть все: `!pls`"
            if send_func:
                await send_func(msg)
            return False, msg

        if imported_info and send_func:
            imp_title, imp_count = imported_info
            await send_func(
                f"📥 Плейлист **«{imp_title}»** ({imp_count} треков) импортирован и сохранён локально! "
                f"Редактировать: `!pledit {imp_title} add/del ...`"
            )

        tracks = pl.get("tracks", [])
        if not tracks:
            msg = f"⚠️ В плейлисте **«{pl['name']}»** нет треков."
            if send_func:
                await send_func(msg)
            return False, msg

        if is_ctx:
            voice_client = await self._ensure_voice(ctx)
            if not voice_client:
                return False, "Не удалось подключиться к голосовому каналу."
        else:
            voice_client = guild.voice_client
            if not voice_client or not voice_client.is_connected():
                target_vc = None
                for c in guild.voice_channels:
                    if len(c.members) > 0:
                        target_vc = c
                        break
                if not target_vc and guild.voice_channels:
                    target_vc = guild.voice_channels[0]
                if target_vc:
                    voice_client = await target_vc.connect()

        if not voice_client or not voice_client.is_connected():
            if send_func:
                await send_func("❌ Бот не подключен к голосовому каналу!")
            return False, "Бот не подключен к войсу."

        queue = self.get_queue(guild.id)
        author_name = ctx.author.display_name if is_ctx else "NoiraLimai"

        loading_msg = None
        if send_func:
            loading_msg = await send_func(f"⏳ Загружаю плейлист **«{pl['name']}»** (`{len(tracks)}` треков)...")

        first_track = tracks[0]
        loop = asyncio.get_event_loop()
        try:
            first_data = await loop.run_in_executor(None, lambda: self._extract_track_data(first_track))
            if "entries" in first_data and first_data["entries"]:
                first_data = first_data["entries"][0]
            first_song = Song(first_data, requester=f"Плейлист: {pl['name']}")
        except Exception as e:
            logger.error(f"Ошибка загрузки трека #1 из плейлиста: {e}")
            first_song = LazySong(first_track, requester=f"Плейлист: {pl['name']}")

        is_already_active = voice_client.is_playing() or voice_client.is_paused()
        queue.add(first_song)

        for t in tracks[1:]:
            queue.add(LazySong(t, requester=f"Плейлист: {pl['name']}"))

        if not is_already_active:
            await self._play_next(ctx_or_guild)

        embed = discord.Embed(
            title=f"🎶 Плейлист «{pl['name']}» активирован!",
            description=(
                f"• **Всего треков в плейлисте:** `{len(tracks)}`\n"
                f"• **Сейчас играет:** `{first_song.title}`\n"
                f"• **В очереди:** `{len(queue.queue_list)}` треков"
            ),
            color=0x7C3AED
        )
        if first_song.thumbnail:
            embed.set_thumbnail(url=first_song.thumbnail)
        embed.set_footer(text=f"Запросил {author_name} • Управление: !skip, !pause, !queue")

        if loading_msg:
            try:
                await loading_msg.edit(content=None, embed=embed)
            except Exception:
                await send_func(embed=embed)
        elif send_func:
            await send_func(embed=embed)

        return True, f"Плейлист «{pl['name']}» успешно запущен."


async def setup(bot: commands.Bot):
    await bot.add_cog(MusicCog(bot))
