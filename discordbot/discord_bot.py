"""
discord_bot.py - Главный запускаемый модуль Discord-бота NoiraLimai.
Обеспечивает воспроизведение музыки в голосовых каналах, трансляцию экрана хоста,
запись клипов и дистанционное взаимодействие с NoiraLimai.
Запускается и работает автономно в фоновом режиме.
"""

import sys
import os
import time
import json
import asyncio
import logging
from pathlib import Path

BOT_ROOT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT_DIR = BOT_ROOT_DIR.parent
for _p in (str(PROJECT_ROOT_DIR), str(BOT_ROOT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from shared.logging_utils import create_rotating_handler, setup_background_stdio

_HAS_REAL_CONSOLE = (sys.stdout is not None)

# Защита потоков ввода-вывода при фоновом запуске без консоли (pythonw) с записью в ротируемый лог
setup_background_stdio(
    BOT_ROOT_DIR / "discord_stdio.log",
    max_bytes=5 * 1024 * 1024,
    backup_count=3,
)

# Скрываем окно консоли, если процесс запущен напрямую
if "--hidden" in sys.argv:
    try:
        import ctypes
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:
        pass

import discord
from discord.ext import commands, tasks

from config import load_config, BOT_DIR, BRIDGE_FILE

# Гарантируем доступ к модулям NoiraLimai Assistant (backend_engine, ai_core, telegram_user_service и др.)
ASSISTANT_DIR = str(BOT_DIR.parent / "Assistant")
if os.path.exists(ASSISTANT_DIR) and ASSISTANT_DIR not in sys.path:
    sys.path.insert(0, ASSISTANT_DIR)

from stream_server import global_stream_server
from security import get_current_master_password, get_discord_owner_id, global_security
from discord_bridge import global_discord_bridge
from shared.activity_logger import global_discord_activity_logger

# Настройка ротируемого логирования
LOG_FILE = BOT_DIR / "discord_bot.log"
log_handlers = [
    create_rotating_handler(
        LOG_FILE,
        max_bytes=5 * 1024 * 1024,
        backup_count=3,
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
]
if _HAS_REAL_CONSOLE and sys.stdout and not getattr(sys.stdout, "closed", False):
    try:
        log_handlers.append(logging.StreamHandler(sys.stdout))
    except Exception:
        pass

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=log_handlers
)
logger = logging.getLogger("DiscordBot")

# Расширенное логирование голосового соединения для диагностики DAVE E2EE
logging.getLogger("discord.voice_state").setLevel(logging.DEBUG)
logging.getLogger("discord.voice_client").setLevel(logging.DEBUG)
logging.getLogger("discord.gateway").setLevel(logging.DEBUG)

# Инициализируем библиотеку Opus для голосовых каналов
if not discord.opus.is_loaded():
    try:
        discord.opus._load_default()
        logger.info(f"Opus аудио-библиотека успешно инициализирована: {discord.opus.is_loaded()}")
    except Exception as e:
        logger.warning(f"Не удалось инициализировать Opus библиотеку: {e}")


def update_bridge_status(status_data: dict):
    try:
        BRIDGE_FILE.write_text(json.dumps(status_data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def main():
    cfg = load_config()
    token = cfg.get("token", "").strip()

    # Настройка прокси для yt-dlp, FFmpeg и TTS
    try:
        from music_player import get_best_music_proxy
        best_proxy = get_best_music_proxy()
        if best_proxy:
            os.environ["HTTP_PROXY"] = best_proxy
            os.environ["HTTPS_PROXY"] = best_proxy
            os.environ["ALL_PROXY"] = best_proxy
            logger.info(f"Музыкальный прокси успешно настроен: {best_proxy}")
    except Exception as e:
        logger.warning(f"Ошибка инициализации прокси: {e}")

    # Проверка переменной окружения DISCORD_BOT_TOKEN
    if not token:
        token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()

    if not token:
        logger.error("Токен Discord-бота не найден в discord_config.json или переменной DISCORD_BOT_TOKEN.")
        update_bridge_status({
            "status": "error",
            "error": "Токен бота не указан в настройках интеграции",
            "updated_at": time.time()
        })
        sys.exit(1)

    prefix = cfg.get("prefix", "!")

    def create_bot(with_message_content: bool = True) -> commands.Bot:
        intents = discord.Intents.default()
        intents.voice_states = True
        intents.guilds = True
        if with_message_content:
            intents.message_content = True

        new_bot = commands.Bot(
            command_prefix=commands.when_mentioned_or(prefix),
            intents=intents,
            help_command=None
        )
        new_bot.start_time = time.time()

        @new_bot.event
        async def on_ready():
            logger.info(f"Бот успешно авторизован как {new_bot.user.name}#{new_bot.user.discriminator} (ID: {new_bot.user.id})")
            logger.info(f"Подключен к {len(new_bot.guilds)} серверам.")

            # Автоматически авторизуем владельца бота
            try:
                app_info = await new_bot.application_info()
                if app_info and app_info.owner:
                    global_security.authorize(app_info.owner.id)
                    logger.info(f"Владелец приложения {app_info.owner} (ID: {app_info.owner.id}) автоматически авторизован.")
            except Exception as e:
                logger.warning(f"Не удалось получить информацию о владельце приложения: {e}")

            activity = discord.Activity(
                type=discord.ActivityType.watching,
                name=f"🖥️ Экран хоста | {prefix}help"
            )
            await new_bot.change_presence(status=discord.Status.online, activity=activity)

            update_bridge_status({
                "status": "online",
                "bot_name": str(new_bot.user),
                "bot_id": new_bot.user.id,
                "guilds_count": len(new_bot.guilds),
                "guilds": [g.name for g in new_bot.guilds],
                "started_at": new_bot.start_time,
                "updated_at": time.time()
            })

            # Логируем запуск в журнал активности
            srv_names = ", ".join(g.name for g in new_bot.guilds) if new_bot.guilds else "нет"
            global_discord_activity_logger.log(
                "system",
                f"Бот успешно запущен: {new_bot.user.name}#{new_bot.user.discriminator}",
                details=f"Подключен к серверам ({len(new_bot.guilds)}): {srv_names}",
                status="success"
            )

            # Запуск циклического двухстороннего моста между Discord и NoiraLimai Desktop
            if not bridge_background_task.is_running():
                bridge_background_task.start()
                logger.info("Двухсторонний мост Discord <-> NoiraLimai успешно активирован.")

        @tasks.loop(seconds=0.5)
        async def bridge_background_task():
            try:
                await global_discord_bridge.process_outgoing_commands(new_bot)
                await global_discord_bridge.update_live_state(new_bot)
            except Exception as e:
                logger.error(f"Ошибка в bridge_background_task: {e}")

        @new_bot.check
        def check_channel_permission(ctx: commands.Context):
            if not ctx.guild:
                return True  # ЛС с ботом разрешены
            cfg = load_config()
            allowed = [str(c).strip() for c in cfg.get("allowed_channels", []) if str(c).strip()]
            if not allowed:
                return True
            return str(ctx.channel.id) in allowed

        @new_bot.event
        async def on_message(message: discord.Message):
            if message.author.bot:
                return

            # ФИЛЬТРАЦИЯ КАНАЛОВ: бот слушает и принимает команды в чате из настроек.
            # Доверенный владелец может управлять ботом на любом сервере!
            if message.guild:
                owner_id = get_discord_owner_id()
                is_owner = (bool(owner_id) and message.author.id == owner_id) or global_security.is_authorized(message.author.id)
                if is_owner:
                    global_discord_bridge._last_owner_guild_id = message.guild.id
                else:
                    cfg = load_config()
                    allowed = [str(c).strip() for c in cfg.get("allowed_channels", []) if str(c).strip()]
                    if allowed and str(message.channel.id) not in allowed:
                        return  # Игнорируем сообщения посторонних из неразрешенных каналов

            user_text = message.content.strip()

            # Передаем команду или обращение в двухсторонний мост для приложения NoiraLimai
            if user_text.startswith(prefix) or user_text.startswith("!") or user_text.startswith("/"):
                global_discord_bridge.push_incoming(
                    event_type="command",
                    author=message.author.display_name,
                    author_id=message.author.id,
                    content=user_text,
                    channel_name=message.channel.name if hasattr(message.channel, "name") else "DM",
                    channel_id=message.channel.id,
                    guild_name=message.guild.name if message.guild else "Direct Message"
                )

            pw = get_current_master_password()

            # Проверка ввода мастер-пароля напрямую в ЛС или через префикс !auth
            is_direct_pw = bool(pw and user_text == pw)
            is_auth_cmd = False
            entered_pw = ""

            for pfx in [prefix, "!", "/", ""]:
                for keyword in ["auth ", "login ", "пароль "]:
                    full_kw = f"{pfx}{keyword}".strip()
                    if user_text.lower().startswith(full_kw):
                        entered_pw = user_text[len(full_kw):].strip()
                        if pw and entered_pw == pw:
                            is_auth_cmd = True
                            break
                if is_auth_cmd:
                    break

            if is_direct_pw or is_auth_cmd:
                # БЕЗОПАСНОСТЬ: Если пароль отправлен в общем канале сервера - СРАЗУ удаляем сообщение!
                if message.guild:
                    try:
                        await message.delete()
                    except Exception:
                        pass

                global_security.authorize(message.author.id)
                global_discord_activity_logger.log_auth(
                    message.author.display_name,
                    "Успешная авторизация по мастер-паролю",
                    server=message.guild.name if message.guild else "Direct Message",
                    status="success"
                )

                pending_ctx = global_security.pending_commands.pop(message.author.id, None)
                if pending_ctx:
                    if message.guild is None and pending_ctx.guild:
                        await message.channel.send(
                            "✅ **Доступ к управлению ПК успешно открыт!**\n"
                            f"Ваш Discord-аккаунт **{message.author.display_name}** подтвержден как доверенный владелец.\n"
                            f"Команда `{pending_ctx.message.content}` в канале **#{pending_ctx.channel.name}** выполняется... 🚀"
                        )
                        try:
                            await pending_ctx.channel.send(
                                f"✅ **Доступ к ПК подтвержден владельцем {message.author.mention} через ЛС!**"
                            )
                        except Exception:
                            pass
                    else:
                        await message.channel.send("✅ **Доступ к управлению ПК успешно открыт!** Выполняю отложенную команду... 🚀")

                    try:
                        await new_bot.invoke(pending_ctx)
                    except Exception as e:
                        logger.error(f"Ошибка выполнения отложенной команды: {e}")
                else:
                    if message.guild:
                        try:
                            await message.channel.send(
                                f"✅ {message.author.mention}, **доступ к управлению ПК успешно подтвержден!**",
                                delete_after=6
                            )
                        except Exception:
                            pass
                    else:
                        await message.channel.send(
                            "✅ **Доступ к управлению ПК успешно открыт!**\n"
                            f"Ваш Discord-аккаунт **{message.author.display_name}** добавлен в доверенный список владельцев.\n"
                            "Теперь вам доступны любые команды управления ПК, снимки экрана, стрим и системный статус как в ЛС, так и на серверах."
                        )
                return

            await new_bot.process_commands(message)

        @new_bot.event
        async def on_command_completion(ctx: commands.Context):
            # Логируем выполненную команду
            cmd_text = ctx.message.content
            # Музыкальные команды логируют расширенные данные в music_player.py, поэтому здесь пропускаем play/skip/pause
            if not any(cmd_text.startswith(f"{prefix}{c}") or cmd_text.startswith(f"!{c}") for c in ["play", "p", "skip", "pause", "resume", "stop", "screen", "clip", "say"]):
                global_discord_activity_logger.log_command(
                    cmd_text,
                    user=ctx.author.display_name,
                    server=ctx.guild.name if ctx.guild else "Direct Message",
                    channel=ctx.channel.name if hasattr(ctx.channel, "name") else "DM",
                    status="success"
                )

        @new_bot.event
        async def on_command_error(ctx: commands.Context, error: Exception):
            if isinstance(error, commands.CommandNotFound):
                return
            elif isinstance(error, commands.CheckFailure):
                global_discord_activity_logger.log_auth(
                    ctx.author.display_name,
                    f"Отклонена попытка вызова: {ctx.message.content} (требуется авторизация)",
                    server=ctx.guild.name if ctx.guild else "Direct Message",
                    status="warning"
                )
                return
            elif isinstance(error, commands.MissingRequiredArgument):
                await ctx.send(f"⚠️ Не хватает обязательного параметра: `{error.param.name}`. Используйте `{prefix}help`.")
            elif isinstance(error, commands.BadArgument):
                await ctx.send(f"⚠️ Неверный тип аргумента: {error}")
            else:
                logger.error(f"Ошибка в команде {ctx.command}: {error}", exc_info=True)
                await ctx.send(f"❌ Произошла ошибка при выполнении команды: `{error}`")

            global_discord_activity_logger.log(
                "command",
                f"Ошибка команды: {ctx.message.content}",
                details=str(error),
                user=ctx.author.display_name,
                server=ctx.guild.name if ctx.guild else "Direct Message",
                channel=ctx.channel.name if hasattr(ctx.channel, "name") else "DM",
                status="error"
            )

        return new_bot

    async def load_cogs(target_bot: commands.Bot):
        if str(BOT_DIR) not in sys.path:
            sys.path.insert(0, str(BOT_DIR))

        for ext in ["security", "music_player", "screen_streamer", "pc_control"]:
            try:
                await target_bot.load_extension(ext)
                logger.info(f"Модуль {ext} успешно загружен.")
            except Exception as e:
                logger.error(f"Ошибка загрузки {ext}: {e}", exc_info=True)

    async def runner():
        try:
            target_bot = create_bot(with_message_content=True)
            async with target_bot:
                await load_cogs(target_bot)
                await target_bot.start(token)
        except discord.errors.PrivilegedIntentsRequired:
            logger.warning("Message Content Intent не включен в Discord Developer Portal. Запускаем без привилегированных интентов...")
            target_bot = create_bot(with_message_content=False)
            async with target_bot:
                await load_cogs(target_bot)
                await target_bot.start(token)

    try:
        asyncio.run(runner())
    except KeyboardInterrupt:
        logger.info("Бот остановлен пользователем.")
    except Exception as e:
        logger.error(f"Критическая ошибка запуска бота: {e}", exc_info=True)
        update_bridge_status({
            "status": "error",
            "error": str(e),
            "updated_at": time.time()
        })
    finally:
        if global_stream_server.is_running:
            global_stream_server.stop()
        update_bridge_status({
            "status": "offline",
            "updated_at": time.time()
        })


if __name__ == "__main__":
    main()
