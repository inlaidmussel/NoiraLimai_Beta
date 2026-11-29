"""
discord_bridge.py - Высокоскоростной двухсторонний мост между Discord-ботом и приложением NoiraLimai.

Обеспечивает:
1. Передачу событий, сообщений и команд из Discord в десктопное приложение NoiraLimai (discord_incoming.json)
2. Прием и мгновенное выполнение команд из приложения NoiraLimai в Discord (discord_outgoing.json)
3. Публикацию детального реального состояния бота (плеер, трек, очередь, войс-каналы) в bot_control_bridge.json
"""

import sys
import os
import time
import json
import uuid
import asyncio
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import discord

BOT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BOT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from shared.activity_logger import global_discord_activity_logger

logger = logging.getLogger("DiscordBridge")

INCOMING_FILE = BOT_DIR / "discord_incoming.json"
OUTGOING_FILE = BOT_DIR / "discord_outgoing.json"
STATUS_FILE = BOT_DIR / "bot_control_bridge.json"


class DiscordBridgeManager:
    """Менеджер двухстороннего моста обмена данными между Discord-ботом и NoiraLimai."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self._last_state_write = 0.0
        self._last_owner_guild_id: Optional[int] = None

    # -------------------------------------------------------------------------
    # 1. Отправка событий из Discord в NoiraLimai App
    # -------------------------------------------------------------------------
    def push_incoming(
        self,
        event_type: str,
        author: str,
        author_id: int,
        content: str,
        reply: str = "",
        channel_name: str = "",
        channel_id: int = 0,
        guild_name: str = "",
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """Регистрирует входящее событие из Discord для десктопного приложения."""
        event_id = str(uuid.uuid4())
        item = {
            "id": event_id,
            "type": event_type,
            "author": author,
            "author_id": author_id,
            "content": content,
            "reply": reply,
            "channel_name": channel_name,
            "channel_id": channel_id,
            "guild_name": guild_name,
            "metadata": metadata or {},
            "timestamp": time.time(),
            "status": "pending"
        }

        try:
            items: List[Dict[str, Any]] = []
            if INCOMING_FILE.exists():
                try:
                    raw = INCOMING_FILE.read_text(encoding="utf-8").strip()
                    if raw:
                        parsed = json.loads(raw)
                        if isinstance(parsed, list):
                            items = parsed
                except Exception:
                    items = []

            items.append(item)
            # Ограничиваем историю последними 50 записями
            if len(items) > 50:
                items = items[-50:]

            INCOMING_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
            return event_id
        except Exception as e:
            logger.error(f"Ошибка записи в discord_incoming.json: {e}")
            return ""

    def _get_owner_ids(self, bot: discord.Client) -> Set[int]:
        """Возвращает множество Discord ID владельца и доверенных пользователей."""
        ids: Set[int] = set()
        try:
            from security import get_discord_owner_id, global_security

            env_owner = get_discord_owner_id()
            if env_owner:
                ids.add(env_owner)
            ids.update(global_security.authorized_users)
        except Exception:
            pass
        if hasattr(bot, "owner_id") and bot.owner_id:
            ids.add(bot.owner_id)
        if hasattr(bot, "application") and bot.application and bot.application.owner:
            ids.add(bot.application.owner.id)
        try:
            from config import load_config
            cfg = load_config()
            for u in cfg.get("authorized_users", []):
                try:
                    ids.add(int(u))
                except Exception:
                    pass
        except Exception:
            pass
        return ids

    def find_owner_voice_channel(self, bot: discord.Client) -> Tuple[Optional[discord.Guild], Optional[discord.VoiceChannel]]:
        """Сканирует ВСЕ серверы бота и находит голосовой канал, в котором сейчас сидит владелец."""
        owner_ids = self._get_owner_ids(bot)
        for g in bot.guilds:
            for ch in g.voice_channels:
                # voice_states работает всегда при intents.voice_states=True даже без Privileged Members Intent
                voice_states = getattr(ch, "voice_states", None)
                if isinstance(voice_states, dict) and (owner_ids & set(voice_states.keys())):
                    return g, ch
                for m in ch.members:
                    if m.id in owner_ids:
                        return g, ch
        return None, None

    def find_voice_channel_by_name(
        self, bot: discord.Client, channel_query: str
    ) -> Tuple[Optional[discord.Guild], Optional[discord.VoiceChannel]]:
        """Ищет голосовой канал на серверах бота по названию (с приоритетом активного сервера владельца)."""
        q = (channel_query or "").strip().lower().lstrip("#")
        if not q:
            return None, None

        guilds = list(bot.guilds)
        last_gid = getattr(self, "_last_owner_guild_id", None)
        if last_gid:
            guilds.sort(key=lambda g: 0 if g.id == last_gid else 1)

        # Сначала точное совпадение
        for g in guilds:
            for ch in g.voice_channels:
                if ch.name.lower().strip() == q:
                    return g, ch

        # Затем по подстроке
        for g in guilds:
            for ch in g.voice_channels:
                if q in ch.name.lower():
                    return g, ch

        return None, None

    def _get_active_guild_and_voice(self, bot: discord.Client) -> Tuple[Optional[discord.Guild], Optional[discord.VoiceClient], Optional[discord.VoiceChannel]]:
        """
        Интеллектуально определяет активную гильдию, голосовой клиент и канал:
        1. БЕЗУСЛОВНЫЙ ПРИОРИТЕТ ВЛАДЕЛЬЦА:
           Если владелец (или доверенный пользователь) прямо сейчас находится в голосовом канале
           на ЛЮБОМ из серверов бота -> возвращаем именно этот сервер и этот голосовой канал!
           Бот подключается к владельцу, где бы тот ни находился.
        2. Если владелец не в войсе:
           - Если бот уже подключен к какому-то голосовому каналу -> используем текущий канал бота.
           - Иначе определяем сервер владельца (сервер последней активности владельца, сервер из allowed_channels,
             или сервер где владелец онлайн/состоит) и берем первый голосовой канал.
        """
        # 1. Приоритет №1: голосовой канал, где ПРЯМО СЕЙЧАС сидит владелец на любом из серверов!
        owner_guild, owner_channel = self.find_owner_voice_channel(bot)
        if owner_guild and owner_channel:
            target_vc = owner_guild.voice_client
            if not target_vc:
                for vc in bot.voice_clients:
                    if vc.guild.id == owner_guild.id:
                        target_vc = vc
                        break
            return owner_guild, target_vc, owner_channel

        # 2. Если владелец не в войсе, но бот уже сидит в голосовом канале:
        for vc in bot.voice_clients:
            if vc.is_connected() and vc.channel:
                return vc.guild, vc, vc.channel

        # 3. Если ни владелец, ни бот не в войсе: определяем сервер владельца
        target_guild: Optional[discord.Guild] = None
        if getattr(self, "_last_owner_guild_id", None):
            target_guild = bot.get_guild(self._last_owner_guild_id)

        owner_ids = self._get_owner_ids(bot)

        # Проверяем, на каком сервере владелец сейчас онлайн (presence) или состоит
        if not target_guild:
            for g in bot.guilds:
                for m in g.members:
                    if m.id in owner_ids and getattr(m, "raw_status", "offline") != "offline":
                        target_guild = g
                        break
                if target_guild:
                    break

        if not target_guild:
            from config import load_config
            cfg = load_config()
            allowed = [str(c).strip() for c in cfg.get("allowed_channels", []) if str(c).strip()]
            if allowed:
                for c_id in allowed:
                    try:
                        ch = bot.get_channel(int(c_id))
                        if ch and ch.guild:
                            target_guild = ch.guild
                            break
                    except Exception:
                        pass

        if not target_guild:
            for g in bot.guilds:
                if any(m.id in owner_ids for m in g.members):
                    target_guild = g
                    break

        if not target_guild and bot.guilds:
            target_guild = bot.guilds[0]

        if target_guild:
            target_vc = target_guild.voice_client or next((vc for vc in bot.voice_clients if vc.guild.id == target_guild.id), None)
            first_chan = target_guild.voice_channels[0] if target_guild.voice_channels else None
            return target_guild, target_vc, first_chan

        return None, None, None

    # -------------------------------------------------------------------------
    # 2. Обработка исходящих команд из NoiraLimai App -> в Discord
    # -------------------------------------------------------------------------
    async def process_outgoing_commands(self, bot: discord.Client):
        """Асинхронно опрашивает discord_outgoing.json и выполняет команды из приложения."""
        if not OUTGOING_FILE.exists():
            return

        async with self._lock:
            try:
                raw = OUTGOING_FILE.read_text(encoding="utf-8").strip()
                if not raw:
                    return
                commands: List[Dict[str, Any]] = json.loads(raw)
                if not isinstance(commands, list) or not commands:
                    return

                pending = [c for c in commands if c.get("status") == "pending"]
                if not pending:
                    return

                # Оставляем остальные команды
                remaining: List[Dict[str, Any]] = []
                for cmd in commands:
                    if cmd.get("status") == "pending":
                        # Выполняем
                        try:
                            res = await self._execute_outgoing_command(bot, cmd)
                            cmd["status"] = "completed"
                            cmd["result"] = res
                        except Exception as e:
                            logger.error(f"Ошибка выполнения команды моста {cmd.get('action')}: {e}")
                            cmd["status"] = "error"
                            cmd["error"] = str(e)
                    remaining.append(cmd)

                # Ограничиваем историю выполненных 30 записями
                if len(remaining) > 30:
                    remaining = remaining[-30:]

                OUTGOING_FILE.write_text(json.dumps(remaining, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception as e:
                logger.error(f"Ошибка в process_outgoing_commands: {e}")

    async def _execute_outgoing_command(self, bot: discord.Client, cmd: Dict[str, Any]) -> Any:
        action = cmd.get("action", "").lower().strip()
        params = cmd.get("params", {})
        logger.info(f"Выполнение команды моста из NoiraLimai: {action} (params={params})")

        # А. Отправка сообщения в текстовый канал Discord
        if action in ("send_message", "message", "chat"):
            text = params.get("text", "").strip()
            if not text:
                return "Текст пуст."

            target_chan = None
            chan_id = params.get("channel_id")
            chan_name_req = str(params.get("channel_name") or params.get("channel") or "").strip().lower().lstrip("#")

            # Проверяем фильтрацию разрешенных каналов из настроек
            from config import load_config
            cfg = load_config()
            allowed = [str(c).strip() for c in cfg.get("allowed_channels", []) if str(c).strip()]

            if chan_name_req:
                for g in bot.guilds:
                    for ch in g.text_channels:
                        perms = ch.permissions_for(g.me)
                        if perms.send_messages and (
                            ch.name.lower() == chan_name_req or chan_name_req in ch.name.lower()
                        ):
                            target_chan = ch
                            break
                    if target_chan:
                        break
            elif allowed:
                # Всегда пишем строго в настроенный канал
                for c_id in allowed:
                    try:
                        target_chan = bot.get_channel(int(c_id))
                        if target_chan:
                            break
                    except Exception:
                        pass
            elif chan_id:
                try:
                    target_chan = bot.get_channel(int(chan_id))
                except Exception:
                    pass

            if not target_chan and not allowed:
                # Ищем первый доступный текстовый канал только если фильтр не задан
                for g in bot.guilds:
                    for ch in g.text_channels:
                        perms = ch.permissions_for(g.me)
                        if perms.send_messages:
                            target_chan = ch
                            break
                    if target_chan:
                        break

            if target_chan:
                # Отправляем стильное сообщение от NoiraLimai
                embed = discord.Embed(
                    title="💬 Сообщение от NoiraLimai",
                    description=text,
                    color=0x7C3AED,
                    timestamp=discord.utils.utcnow()
                )
                embed.set_footer(text="Отправлено из десктопного приложения NoiraLimai PC Control")
                await target_chan.send(embed=embed)
                global_discord_activity_logger.log_bridge("Отправка сообщения в чат", details=f"#{target_chan.name}: {text[:60]}")
                return f"Отправлено в канал #{target_chan.name}"
            return "Не найден подходящий текстовый канал."

        # Б. Управление музыкой (MusicCog)
        music_cog = bot.get_cog("Музыка")

        if action in ("play", "play_track"):
            query = params.get("query", "").strip()
            if not query:
                return "Запрос на трек пуст."
            if not music_cog:
                return "Модуль музыки не загружен."

            target_guild, vc, target_vc_channel = self._get_active_guild_and_voice(bot)
            if not target_guild:
                return "Бот не состоит ни на одном сервере."

            # Подключаемся к голосовому каналу владельца или перемещаемся в него
            needs_connect = (not vc or not vc.is_connected() or vc.guild.id != target_guild.id)
            needs_move = bool(vc and vc.is_connected() and target_vc_channel and vc.channel and vc.channel.id != target_vc_channel.id and vc.guild.id == target_guild.id)

            if needs_connect or needs_move:
                if target_vc_channel:
                    try:
                        # Отключаем войс-клиенты на ДРУГИХ серверах, так как Discord разрешает боту только 1 войс глобально
                        for old_vc in list(bot.voice_clients):
                            if old_vc.guild.id != target_guild.id:
                                try:
                                    await old_vc.disconnect(force=True)
                                except Exception:
                                    pass
                        if needs_move and vc:
                            await vc.move_to(target_vc_channel)
                        else:
                            vc = await target_vc_channel.connect(timeout=12.0, reconnect=True)
                    except discord.ClientException:
                        vc = target_guild.voice_client or next((c_vc for c_vc in bot.voice_clients if c_vc.guild.id == target_guild.id and c_vc.is_connected()), None)
                    except Exception as e_conn:
                        logger.error(f"Не удалось подключиться к каналу {target_vc_channel.name}: {e_conn}")
                        vc = target_guild.voice_client or next((c_vc for c_vc in bot.voice_clients if c_vc.guild.id == target_guild.id and c_vc.is_connected()), None)

            if not vc or not vc.is_connected():
                return f"Бот не смог подключиться к голосовому каналу на сервере «{target_guild.name}». Зайдите в голосовой канал и нажмите «🎙️ Войти»."

            queue = music_cog.get_queue(target_guild.id)
            try:
                track_data = await asyncio.to_thread(music_cog._extract_track_data, query)
            except Exception as e_track:
                logger.error(f"Ошибка поиска трека '{query}': {e_track}")
                return f"Ошибка поиска трека: {e_track}"

            if not track_data:
                return f"Трек по запросу «{query}» не найден."

            from music_player import Song
            if "entries" in track_data and track_data["entries"]:
                entries = [e for e in track_data["entries"] if e]
                if entries:
                    track_data = entries[0]
                else:
                    return f"По запросу «{query}» ничего не найдено."

            song = Song(track_data, requester="NoiraLimai PC")
            queue.add(song)

            if not vc.is_playing() and not vc.is_paused():
                await music_cog._play_next(target_guild)
                await self.update_live_state(bot, force=True)
                global_discord_activity_logger.log_bridge(f"Воспроизведение: «{song.title}»", details=f"Сервер: {target_guild.name}", status="success")
                return f"Начато воспроизведение: «{song.title}»"
            else:
                await self.update_live_state(bot, force=True)
                global_discord_activity_logger.log_bridge(f"Добавлено в очередь: «{song.title}»", details=f"Сервер: {target_guild.name}", status="info")
                return f"Добавлено в очередь: «{song.title}»"

        if action == "pause":
            for vc in bot.voice_clients:
                if vc.is_playing():
                    vc.pause()
                    global_discord_activity_logger.log_bridge("Музыка поставлена на паузу", status="info")
                    return "Музыка поставлена на паузу."
            return "Ничего не воспроизводится."

        if action == "resume":
            for vc in bot.voice_clients:
                if vc.is_paused():
                    vc.resume()
                    global_discord_activity_logger.log_bridge("Воспроизведение возобновлено", status="info")
                    return "Воспроизведение возобновлено."
            if music_cog:
                for vc in bot.voice_clients:
                    if vc.is_connected() and not vc.is_playing():
                        q = music_cog.get_queue(vc.guild.id)
                        if len(q) > 0:
                            await music_cog._play_next(vc.guild)
                            await self.update_live_state(bot, force=True)
                            return "Воспроизведение трека из очереди запущено."
            return "Музыка не на паузе. Назовите трек, например: «включи трек Название»."

        if action in ("skip", "next"):
            for vc in bot.voice_clients:
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
                    global_discord_activity_logger.log_bridge("Пропуск трека", status="info")
                    return "Трек пропущен."
            return "Нет активного воспроизведения."

        if action in ("stop", "stop_music"):
            for vc in bot.voice_clients:
                guild_id = vc.guild.id
                if music_cog:
                    q = music_cog.get_queue(guild_id)
                    q.clear()
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
            global_discord_activity_logger.log_bridge("Остановка воспроизведения и очистка очереди", status="info")
            return "Воспроизведение остановлено, очередь очищена."

        if action in ("volume", "set_volume"):
            vol = int(params.get("volume", 50))
            vol = max(0, min(100, vol))
            if music_cog:
                for guild in bot.guilds:
                    q = music_cog.get_queue(guild.id)
                    q.volume = vol / 100.0
                for vc in bot.voice_clients:
                    if vc.source and hasattr(vc.source, "volume"):
                        vc.source.volume = vol / 100.0
            # Мгновенно обновляем bot_control_bridge.json
            try:
                await self.update_live_state(bot, force=True)
            except Exception:
                pass
            global_discord_activity_logger.log_bridge(f"Громкость изменена: {vol}%", status="info")
            return f"Громкость установлена: {vol}%"

        if action in ("remove", "remove_track"):
            idx = int(params.get("index", 1))
            if music_cog:
                for guild in bot.guilds:
                    q = music_cog.get_queue(guild.id)
                    removed = q.remove_by_index(idx)
                    if removed:
                        return f"Удален трек: {removed.title}"
            return "Трек не найден."

        if action in ("playlist", "pl", "play_playlist", "load_playlist"):
            pl_name = params.get("name", "").strip() or params.get("query", "").strip()
            if not pl_name:
                return "Название плейлиста не указано."
            if not music_cog:
                return "Модуль музыки не загружен."
            target_guild, vc, target_vc_channel = self._get_active_guild_and_voice(bot)
            if not target_guild:
                return "Бот не состоит ни на одном сервере."

            if not vc or not vc.is_connected():
                if target_vc_channel:
                    try:
                        for old_vc in list(bot.voice_clients):
                            if old_vc.guild.id != target_guild.id:
                                try:
                                    await old_vc.disconnect(force=True)
                                except Exception:
                                    pass
                            elif old_vc.is_connected():
                                vc = old_vc
                                if vc.channel != target_vc_channel:
                                    await vc.move_to(target_vc_channel)
                                break
                        if not vc or not vc.is_connected():
                            vc = await target_vc_channel.connect(timeout=12.0, reconnect=True)
                    except discord.ClientException:
                        vc = target_guild.voice_client or next((c_vc for c_vc in bot.voice_clients if c_vc.guild.id == target_guild.id and c_vc.is_connected()), None)
                    except Exception:
                        vc = target_guild.voice_client or next((c_vc for c_vc in bot.voice_clients if c_vc.guild.id == target_guild.id and c_vc.is_connected()), None)

            from config import load_config
            cfg = load_config()
            allowed = [str(c).strip() for c in cfg.get("allowed_channels", []) if str(c).strip()]
            target_chan = None
            if allowed:
                for c_id in allowed:
                    ch = target_guild.get_channel(int(c_id)) or bot.get_channel(int(c_id))
                    if ch:
                        target_chan = ch
                        break
            if not target_chan and target_guild.text_channels:
                target_chan = target_guild.text_channels[0]

            ok, res_msg = await music_cog._start_playback_of_playlist(target_guild, pl_name, target_channel=target_chan)
            await self.update_live_state(bot, force=True)
            return res_msg

        if action in ("add_to_playlist", "addtrack", "like_track"):
            pl_name = str(params.get("playlist_name") or params.get("name") or "Избранное").strip()
            if not music_cog:
                return "Модуль музыки не загружен."
            from playlist_manager import add_track_to_playlist

            for g in bot.guilds:
                q = music_cog.get_queue(g.id)
                if q and q.current:
                    track_label = q.current.title or q.current.webpage_url
                    _, res_msg = add_track_to_playlist(pl_name, track_label, author="NoiraLimai PC")
                    await self.update_live_state(bot, force=True)
                    return res_msg
            return "Сейчас в Discord ничего не играет."

        if action in ("clear_queue", "clear"):
            if music_cog:
                for vc in bot.voice_clients:
                    if vc.is_connected() and vc.guild:
                        music_cog.get_queue(vc.guild.id).clear()
                        await self.update_live_state(bot, force=True)
                        return "Очередь воспроизведения очищена."
                for g in bot.guilds:
                    music_cog.get_queue(g.id).clear()
                return "Очередь очищена."
            return "Модуль музыки не загружен."

        if action in ("stream_start", "start_stream", "livestream"):
            try:
                from stream_server import global_stream_server

                ok, msg_text = global_stream_server.start()
                urls = global_stream_server.get_stream_urls() if ok else []
                url_preview = urls[0] if urls else ""
                for g in bot.guilds:
                    for ch in g.text_channels:
                        if ch.permissions_for(g.me).send_messages and urls:
                            embed = discord.Embed(
                                title="🔴 Прямая трансляция экрана хоста",
                                description="\n".join(f"🌐 {u}" for u in urls),
                                color=0xEF4444,
                            )
                            await ch.send(embed=embed)
                            break
                    break
                global_discord_activity_logger.log_bridge("Веб-трансляция экрана запущена", details=url_preview, status="success" if ok else "error")
                return f"Трансляция запущена: {url_preview}" if urls else msg_text
            except Exception as e_st:
                return f"Ошибка запуска трансляции: {e_st}"

        if action in ("stream_stop", "stop_stream", "endstream"):
            try:
                from stream_server import global_stream_server

                if not global_stream_server.is_running:
                    return "Веб-трансляция экрана не была запущена."
                global_stream_server.stop()
                global_discord_activity_logger.log_bridge("Веб-трансляция экрана остановлена", status="info")
                return "Прямая веб-трансляция экрана остановлена."
            except Exception as e_st:
                return f"Ошибка остановки трансляции: {e_st}"

        # В. Голосовые каналы
        if action == "leave":
            for vc in bot.voice_clients:
                await vc.disconnect(force=True)
            await self.update_live_state(bot, force=True)
            global_discord_activity_logger.log_bridge("Отключение от голосового канала", status="info")
            return "Бот отключился от голосового канала."

        if action == "join":
            req_channel = str(params.get("channel") or params.get("channel_name") or "").strip()
            owner_in_target = False
            if req_channel:
                target_guild, target_vc_channel = self.find_voice_channel_by_name(bot, req_channel)
                if not target_vc_channel:
                    return f"Голосовой канал «{req_channel}» не найден на серверах."
                vc = target_guild.voice_client or next(
                    (c_vc for c_vc in bot.voice_clients if c_vc.guild.id == target_guild.id),
                    None,
                )
            else:
                owner_guild, owner_chan = self.find_owner_voice_channel(bot)
                if owner_guild and owner_chan:
                    owner_in_target = True
                    target_guild = owner_guild
                    target_vc_channel = owner_chan
                    vc = owner_guild.voice_client or next(
                        (c_vc for c_vc in bot.voice_clients if c_vc.guild.id == owner_guild.id),
                        None,
                    )
                else:
                    target_guild, vc, target_vc_channel = self._get_active_guild_and_voice(bot)

            if not target_guild or not target_vc_channel:
                return "Вы сейчас не в голосовом канале, и на сервере нет доступных голосовых каналов."

            prefix_note = (
                f"Вы сейчас не в голосовом канале — подключилась к #{target_vc_channel.name} ({target_guild.name})"
                if (not req_channel and not owner_in_target)
                else f"Подключилась к вам в #{target_vc_channel.name} ({target_guild.name})"
                if not req_channel
                else f"Подключилась к каналу #{target_vc_channel.name} ({target_guild.name})"
            )

            # 1. Если бот уже именно в этом канале на целевом сервере
            if vc and vc.is_connected() and vc.channel and vc.channel.id == target_vc_channel.id and vc.guild.id == target_guild.id:
                global_discord_activity_logger.log_bridge(f"Подключение: уже в #{vc.channel.name} ({target_guild.name})", status="info")
                return f"Уже нахожусь в #{vc.channel.name} ({target_guild.name})"

            # 2. Если бот на этом же сервере, но в другом канале
            if vc and vc.is_connected() and vc.guild.id == target_guild.id:
                try:
                    await vc.move_to(target_vc_channel)
                    await self.update_live_state(bot, force=True)
                    global_discord_activity_logger.log_bridge(f"Перемещение в #{target_vc_channel.name} ({target_guild.name})", status="success")
                    return f"Переместилась в #{target_vc_channel.name} ({target_guild.name})"
                except Exception as e_mv:
                    logger.warning(f"Ошибка перемещения: {e_mv}")

            # 3. Если бот на другом сервере или отключен
            try:
                for old_vc in list(bot.voice_clients):
                    if old_vc.guild.id != target_guild.id:
                        try:
                            await old_vc.disconnect(force=True)
                        except Exception:
                            pass
                if not vc or not vc.is_connected() or vc.guild.id != target_guild.id:
                    vc = await target_vc_channel.connect(timeout=12.0, reconnect=True)
                else:
                    await vc.move_to(target_vc_channel)
                await self.update_live_state(bot, force=True)
                global_discord_activity_logger.log_bridge(f"Подключилась к #{target_vc_channel.name} ({target_guild.name})", status="success")
                return prefix_note
            except discord.ClientException:
                if target_guild.voice_client and target_guild.voice_client.is_connected():
                    return f"Уже в канале #{target_guild.voice_client.channel.name} ({target_guild.name})"
                return f"Подключена к голосовому каналу ({target_guild.name})"
            except Exception as e_j:
                global_discord_activity_logger.log_bridge(f"Ошибка подключения к #{target_vc_channel.name}", details=str(e_j), status="error")
                return f"Ошибка подключения к #{target_vc_channel.name}: {e_j}"

        if action == "say":
            text = params.get("text", "").strip()
            if not text:
                return "Текст пуст."

            target_guild, vc, target_vc_channel = self._get_active_guild_and_voice(bot)
            if target_vc_channel and (not vc or not vc.is_connected() or (vc and vc.guild.id != target_guild.id)):
                try:
                    for old_vc in list(bot.voice_clients):
                        if old_vc.guild.id != target_guild.id:
                            try:
                                await old_vc.disconnect(force=True)
                            except Exception:
                                pass
                    vc = await target_vc_channel.connect(timeout=12.0, reconnect=True)
                except Exception as e_s:
                    logger.warning(f"Ошибка автоподключения для say: {e_s}")
            elif vc and vc.is_connected() and target_vc_channel and vc.channel and vc.channel.id != target_vc_channel.id:
                try:
                    await vc.move_to(target_vc_channel)
                except Exception:
                    pass

            target_clients = []
            if vc and vc.is_connected():
                target_clients.append(vc)
            for c in bot.voice_clients:
                if c.is_connected() and c not in target_clients:
                    target_clients.append(c)

            for active_vc in target_clients:
                audio_file = None
                try:
                    from voice_engine import global_voice_engine
                    audio_file, _ = await global_voice_engine.generate_speech(text)
                except Exception as e_ve:
                    logger.warning(f"Ошибка voice_engine в мосту: {e_ve}")
                if not audio_file:
                    import edge_tts
                    import tempfile
                    tmp_mp3 = os.path.join(tempfile.gettempdir(), f"noira_bridge_tts_{int(time.time()*1000)}.mp3")
                    comm = edge_tts.Communicate(text, voice="ru-RU-SvetlanaNeural")
                    await comm.save(tmp_mp3)
                    audio_file = tmp_mp3
                if active_vc.is_playing() or active_vc.is_paused():
                    active_vc.stop()
                source = discord.FFmpegPCMAudio(audio_file)
                source = discord.PCMVolumeTransformer(source, volume=1.0)
                active_vc.play(source, after=lambda e: os.remove(audio_file) if audio_file and os.path.exists(audio_file) else None)
                global_discord_activity_logger.log_bridge(f"Озвучка речи: «{text[:60]}»", details=f"Канал: #{active_vc.channel.name}", status="success")
                return f"Фраза произнесена в канале #{active_vc.channel.name}: «{text}»"

            return "Бот не подключен к голосовому каналу для воспроизведения речи."

        if action in ("execute_command", "cmd", "command"):
            cmd_raw = params.get("command", "").strip()
            if not cmd_raw:
                return "Команда не указана."
            clean_cmd = cmd_raw.lstrip("!").strip()
            parts = clean_cmd.split(maxsplit=1)
            verb = parts[0].lower() if parts else ""
            arg = parts[1] if len(parts) > 1 else ""

            if verb in ("say", "скажи", "озвучь"):
                return await self._execute_outgoing_command(bot, {"action": "say", "params": {"text": arg}})
            elif verb in ("play", "плей", "включи", "музыка"):
                return await self._execute_outgoing_command(bot, {"action": "play", "params": {"query": arg}})
            elif verb in ("pause", "пауза"):
                return await self._execute_outgoing_command(bot, {"action": "pause", "params": {}})
            elif verb in ("resume", "продолжи"):
                return await self._execute_outgoing_command(bot, {"action": "resume", "params": {}})
            elif verb in ("skip", "скип", "следующий", "next"):
                return await self._execute_outgoing_command(bot, {"action": "skip", "params": {}})
            elif verb in ("stop", "стоп"):
                return await self._execute_outgoing_command(bot, {"action": "stop", "params": {}})
            elif verb in ("volume", "громкость"):
                try:
                    vol_val = int(arg)
                    return await self._execute_outgoing_command(bot, {"action": "volume", "params": {"volume": vol_val}})
                except Exception:
                    return "Укажите число громкости от 0 до 100."
            elif verb in ("join", "войди", "подключись"):
                return await self._execute_outgoing_command(bot, {"action": "join", "params": {}})
            elif verb in ("leave", "выйди", "отключись"):
                return await self._execute_outgoing_command(bot, {"action": "leave", "params": {}})
            elif verb in ("msg", "message", "send", "напиши"):
                return await self._execute_outgoing_command(bot, {"action": "send_message", "params": {"text": arg}})
            else:
                for guild in bot.guilds:
                    for ch in guild.text_channels:
                        if ch.permissions_for(guild.me).send_messages:
                            await ch.send(f"!{clean_cmd}")
                            return f"Команда «!{clean_cmd}» отправлена в канал #{ch.name}"
                return f"Не удалось найти канал для отправки команды «!{clean_cmd}»."

        return f"Неизвестное действие: {action}"

    # -------------------------------------------------------------------------
    # 3. Публикация живого состояния в bot_control_bridge.json
    # -------------------------------------------------------------------------
    async def update_live_state(self, bot: discord.Client, force: bool = False):
        """Регулярно обновляет детальное состояние бота для приложения."""
        now = time.time()
        # Ограничиваем частоту записи раз в 1.0 сек, если не форсировано
        if not force and (now - self._last_state_write < 1.0):
            return
        self._last_state_write = now

        try:
            bot_name = f"{bot.user.name}#{bot.user.discriminator}" if bot.user else "NoiraLimai"
            bot_id = bot.user.id if bot.user else 0

            target_guild, active_vc, active_vc_chan = self._get_active_guild_and_voice(bot)

            # Войс-клиенты
            vc_info = {"connected": False, "channel_name": "", "channel_id": 0, "guild_name": ""}
            for vc in bot.voice_clients:
                if vc.is_connected() and vc.channel:
                    vc_info = {
                        "connected": True,
                        "channel_name": vc.channel.name,
                        "channel_id": vc.channel.id,
                        "guild_name": vc.guild.name
                    }
                    break

            # Музыка
            music_info = {
                "is_playing": False,
                "is_paused": False,
                "current_track": None,
                "volume": 50,
                "queue": []
            }
            music_cog = bot.get_cog("Музыка")
            if music_cog:
                # Сканируем все гильдии, начиная с той, где подключен бот
                candidate_guilds = []
                for vc in bot.voice_clients:
                    if vc.is_connected() and vc.guild and vc.guild not in candidate_guilds:
                        candidate_guilds.append(vc.guild)
                if target_guild and target_guild not in candidate_guilds:
                    candidate_guilds.append(target_guild)
                for g in bot.guilds:
                    if g not in candidate_guilds:
                        candidate_guilds.append(g)

                for guild in candidate_guilds:
                    q = music_cog.get_queue(guild.id)
                    vc = guild.voice_client
                    is_p = bool(vc and vc.is_playing())
                    is_paused = bool(vc and vc.is_paused())

                    if q.current or is_p or is_paused:
                        cur_dict = None
                        if q.current:
                            cur_dict = {
                                "title": q.current.title,
                                "url": q.current.webpage_url,
                                "duration": q.current.format_duration(),
                                "requester": q.current.requester,
                                "thumbnail": q.current.thumbnail
                            }
                        queue_list = [
                            {
                                "index": idx + 1,
                                "title": s.title,
                                "duration": s.format_duration(),
                                "requester": s.requester
                            }
                            for idx, s in enumerate(q.queue_list[:10])
                        ]
                        music_info = {
                            "is_playing": is_p,
                            "is_paused": is_paused,
                            "current_track": cur_dict,
                            "volume": int(q.volume * 100),
                            "queue": queue_list
                        }
                        break
                else:
                    active_g = target_guild or (bot.guilds[0] if bot.guilds else None)
                    if active_g:
                        q = music_cog.get_queue(active_g.id)
                        music_info["volume"] = int(q.volume * 100)

            # Текстовые каналы
            channels = []
            for g in bot.guilds:
                for ch in g.text_channels:
                    channels.append({
                        "id": ch.id,
                        "name": ch.name,
                        "guild": g.name
                    })

            state = {
                "status": "online",
                "bot_name": bot_name,
                "bot_id": bot_id,
                "guilds_count": len(bot.guilds),
                "guilds": [g.name for g in bot.guilds],
                "voice": vc_info,
                "music": music_info,
                "channels": channels,
                "authorized_users_count": len(getattr(bot, "authorized_users", [])),
                "updated_at": now
            }

            STATUS_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            logger.error(f"Ошибка обновления bot_control_bridge.json: {e}")


# Глобальный синглтон моста для Discord-бота
global_discord_bridge = DiscordBridgeManager()
