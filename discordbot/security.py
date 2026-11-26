"""
security.py - Модуль защиты и авторизации Discord-бота NoiraLimai.
Аналогичен системе защиты Telegram-бота NoiraLimai:
1. Защита команд управления ПК (скриншоты, клипы, стрим, статус ПК, озвучка, ИИ) мастер-паролем.
2. Белый список доверенных пользователей (authorized_users.json и discord_config.json).
3. Автоматическое мгновенное удаление пароля при случайном вводе в общий канал сервера.
4. Отложенное выполнение команды (pending_commands) после успешного ввода пароля в ЛС.
5. Команды управления доступом (!lock, !authstatus, !authlist, !authrevoke).
"""

import sys
import os
import json
import logging
from pathlib import Path
from typing import Set, Dict, Any, Optional

import discord
from discord.ext import commands

logger = logging.getLogger("DiscordSecurity")

BOT_DIR = Path(__file__).resolve().parent
AUTH_USERS_FILE = BOT_DIR / "authorized_users.json"
DISCORD_CONFIG_FILE = BOT_DIR / "discord_config.json"
ASSISTANT_CONFIG_FILE = BOT_DIR.parent / "Assistant" / "integrations_config.json"
TG_CONFIG_FILE = BOT_DIR.parent / "tgbotforpc" / "bot_config.json"


def get_discord_owner_id() -> int:
    """Читает Discord ID владельца из DISCORD_OWNER_ID (.env/окружение) или discord_config.json."""
    try:
        from shared import read_env_var

        env_val = read_env_var("DISCORD_OWNER_ID", "")
    except Exception:
        env_val = os.environ.get("DISCORD_OWNER_ID", "").strip()
    if env_val.isdigit():
        return int(env_val)

    if DISCORD_CONFIG_FILE.exists():
        try:
            cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
            raw_id = str(cfg.get("owner_id", "") or "").strip()
            if raw_id.isdigit():
                return int(raw_id)
        except Exception:
            pass
    return 0


def get_current_master_password() -> str:
    """
    Возвращает актуальный мастер-пароль:
    1. discord_config.json -> master_password
    2. integrations_config.json -> telegram_bot.master_password (единая база NoiraLimai)
    3. tgbotforpc/bot_config.json -> master_password
    """
    # 1. Из discord_config.json
    if DISCORD_CONFIG_FILE.exists():
        try:
            cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
            pw = cfg.get("master_password")
            if pw and isinstance(pw, str) and pw.strip():
                return pw.strip()
        except Exception:
            pass

    # 2. Из integrations_config.json (единый мастер-пароль приложения)
    if ASSISTANT_CONFIG_FILE.exists():
        try:
            cdata = json.loads(ASSISTANT_CONFIG_FILE.read_text(encoding="utf-8"))
            pw = cdata.get("telegram_bot", {}).get("master_password")
            if pw and isinstance(pw, str) and pw.strip():
                return pw.strip()
        except Exception:
            pass

    # 3. Из tgbotforpc/bot_config.json
    if TG_CONFIG_FILE.exists():
        try:
            tg_cfg = json.loads(TG_CONFIG_FILE.read_text(encoding="utf-8"))
            pw = tg_cfg.get("master_password")
            if pw and isinstance(pw, str) and pw.strip():
                return pw.strip()
        except Exception:
            pass

    return ""


class DiscordSecurityManager:
    def __init__(self):
        self.pending_commands: Dict[int, commands.Context] = {}  # user_id -> Context
        self.authorized_users: Set[int] = self._load_authorized_users()

    def _load_authorized_users(self) -> Set[int]:
        users = set()
        # 1. Из authorized_users.json
        if AUTH_USERS_FILE.exists():
            try:
                data = json.loads(AUTH_USERS_FILE.read_text(encoding="utf-8"))
                for u in data.get("users", []):
                    users.add(int(u))
            except Exception:
                pass

        # 2. Из discord_config.json -> authorized_users
        if DISCORD_CONFIG_FILE.exists():
            try:
                cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
                for u in cfg.get("authorized_users", []):
                    users.add(int(u))
            except Exception:
                pass

        return users

    def _save_authorized_users(self):
        try:
            AUTH_USERS_FILE.write_text(
                json.dumps({"users": sorted(list(self.authorized_users))}, indent=2),
                encoding="utf-8"
            )
        except Exception as e:
            logger.warning(f"Не удалось сохранить authorized_users.json: {e}")

        # Синхронизируем с discord_config.json
        if DISCORD_CONFIG_FILE.exists():
            try:
                cfg = json.loads(DISCORD_CONFIG_FILE.read_text(encoding="utf-8"))
                cfg["authorized_users"] = sorted(list(self.authorized_users))
                DISCORD_CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass

    def is_authorized(self, user_id: int) -> bool:
        self.authorized_users = self._load_authorized_users()
        return user_id in self.authorized_users

    def authorize(self, user_id: int) -> bool:
        self.authorized_users.add(user_id)
        self._save_authorized_users()
        logger.info(f"✅ Пользователь Discord {user_id} успешно авторизован.")
        return True

    def deauthorize(self, user_id: int) -> bool:
        self.authorized_users = self._load_authorized_users()
        if user_id in self.authorized_users:
            self.authorized_users.discard(user_id)
            self._save_authorized_users()
            logger.info(f"🔒 Доступ для пользователя Discord {user_id} отозван.")
            return True
        return False

    def clear_all(self):
        self.authorized_users.clear()
        self._save_authorized_users()


global_security = DiscordSecurityManager()


def require_auth():
    """
    Декоратор команды discord.py, требующий подтверждения доступа через мастер-пароль
    (полный аналог системы защиты Telegram-бота).
    """
    async def predicate(ctx: commands.Context) -> bool:
        user_id = ctx.author.id
        if global_security.is_authorized(user_id):
            return True

        # Не авторизован - сохраняем контекст отложенной команды
        global_security.pending_commands[user_id] = ctx
        pw = get_current_master_password()

        if not pw:
            await ctx.send(
                "🔒 **Доступ к управлению ПК закрыт.**\n"
                "⚠️ Мастер-пароль подтверждения доступа еще не установлен на ПК. "
                "Установите пароль в приложении NoiraLimai (раздел «Интеграции»)."
            )
            return False

        if ctx.guild:
            # Команда вызвана в общем канале сервера
            bot_user = ctx.bot.user.mention
            await ctx.send(
                "🔒 **Доступ к управлению ПК закрыт.**\n\n"
                "⚠️ **Внимание: НЕ отправляйте мастер-пароль сюда в общий чат!**\n"
                "Чтобы никто на сервере не увидел ваш мастер-пароль:\n"
                f"1️⃣ Напишите мастер-пароль {bot_user} в **личные сообщения (ЛС)**.\n"
                "2️⃣ Либо отправьте команду `!auth <пароль>` в ЛС бота.\n\n"
                "После ввода пароля в ЛС ваш Discord-аккаунт подтвердится, а команда выполнится автоматически! 🚀"
            )
        else:
            # Команда вызвана в ЛС бота
            await ctx.send(
                "🔒 **Доступ к управлению ПК закрыт.**\n"
                "Введите мастер-пароль подтверждения доступа (или `!auth <пароль>`):"
            )

        return False

    return commands.check(predicate)


class SecurityCog(commands.Cog, name="Безопасность"):
    """Управление доступом и сессиями управления ПК"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="auth", aliases=["login", "пароль", "авторизоваться"], help="Авторизоваться с помощью мастер-пароля: !auth <пароль>")
    async def auth_cmd(self, ctx: commands.Context, *, password: str = ""):
        # Если команда введена на сервере - сразу удаляем сообщение с паролем!
        if ctx.guild:
            try:
                await ctx.message.delete()
            except Exception:
                pass

        pw = get_current_master_password()
        if not pw:
            await ctx.send("⚠️ Мастер-пароль еще не настроен в приложении NoiraLimai на ПК.")
            return

        if password.strip() == pw:
            global_security.authorize(ctx.author.id)

            pending_ctx = global_security.pending_commands.pop(ctx.author.id, None)
            if pending_ctx:
                if ctx.guild is None and pending_ctx.guild:
                    await ctx.send(
                        "✅ **Доступ к управлению ПК успешно открыт!**\n"
                        f"Ваш Discord-аккаунт **{ctx.author.display_name}** подтвержден как доверенный владелец.\n"
                        f"Команда в канале **#{pending_ctx.channel.name}** выполняется... 🚀"
                    )
                    try:
                        await pending_ctx.channel.send(
                            f"✅ **Доступ к ПК подтвержден владельцем {ctx.author.mention} через ЛС!**"
                        )
                    except Exception:
                        pass
                else:
                    await ctx.send("✅ **Доступ к управлению ПК успешно открыт!** Выполняю команду... 🚀")

                try:
                    await self.bot.invoke(pending_ctx)
                except Exception as e:
                    logger.error(f"Ошибка вызова отложенной команды: {e}")
            else:
                if ctx.guild:
                    await ctx.send(f"✅ {ctx.author.mention}, доступ к управлению ПК успешно подтвержден!", delete_after=6)
                else:
                    await ctx.send(
                        "✅ **Доступ к управлению ПК успешно открыт!**\n"
                        f"Ваш Discord-аккаунт **{ctx.author.display_name}** добавлен в доверенный список владельцев.\n"
                        "Теперь вам доступны любые команды управления ПК, снимки экрана, стрим и системный статус как в ЛС, так и на серверах."
                    )
        else:
            if ctx.guild:
                await ctx.send(f"❌ {ctx.author.mention}, неверный мастер-пароль!", delete_after=5)
            else:
                await ctx.send("❌ Неверный мастер-пароль. Проверьте пароль в меню «Интеграции» на ПК.")

    @commands.command(name="lock", aliases=["logout", "заблокировать", "замок"], help="Заблокировать доступ к управлению ПК")
    async def lock_session(self, ctx: commands.Context):
        if global_security.deauthorize(ctx.author.id):
            await ctx.send("🔒 **Сессия заблокирована.** Доступ к управлению ПК закрыт. Для повторного доступа потребуется мастер-пароль.")
        else:
            await ctx.send("ℹ️ Ваш аккаунт не был авторизован.")

    @commands.command(name="authstatus", aliases=["whoami", "доступ"], help="Проверить статус доступа текущего пользователя")
    async def auth_status(self, ctx: commands.Context):
        is_auth = global_security.is_authorized(ctx.author.id)
        status_txt = "✅ **Авторизован (Владелец ПК)**" if is_auth else "🔒 **Не авторизован**"
        await ctx.send(
            f"👤 Пользователь: **{ctx.author.display_name}** (`ID: {ctx.author.id}`)\n"
            f"Статус доступа к ПК: {status_txt}"
        )

    @commands.command(name="authlist", aliases=["список_доступа"], help="Список авторизованных пользователей")
    @require_auth()
    async def auth_list(self, ctx: commands.Context):
        users = global_security.authorized_users
        if not users:
            await ctx.send("Список доверенных пользователей пуст.")
            return
        lines = [f"• `{uid}`" for uid in sorted(list(users))]
        await ctx.send("👥 **Доверенные пользователи управления ПК:**\n" + "\n".join(lines))

    @commands.command(name="authrevoke", aliases=["отозвать"], help="Отозвать доступ: !authrevoke <ID или @mention>")
    @require_auth()
    async def auth_revoke(self, ctx: commands.Context, user: discord.User):
        if global_security.deauthorize(user.id):
            await ctx.send(f"🔒 Доступ для {user.mention} (`{user.id}`) отозван.")
        else:
            await ctx.send(f"⚠️ Пользователь {user.mention} не был в списке доверенных.")


async def setup(bot: commands.Bot):
    await bot.add_cog(SecurityCog(bot))
