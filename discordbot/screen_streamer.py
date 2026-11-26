"""
screen_streamer.py - Модуль трансляции и захвата экрана для Discord-бота NoiraLimai.
Поддерживает:
1. Мгновенные полноэкранные скриншоты высокой четкости (!screen)
2. Запись коротких видеоклипов рабочего стола (!clip 5)
3. Живую веб-трансляцию экрана в 30 FPS (!livestream)
4. Непрерывный мониторинг экрана в реальном времени (!watch)
Работает полностью в фоновом режиме, не перехватывая фокус и не открывая сторонних окон.
"""

import sys
import os
import io
import time
import asyncio
import subprocess
from datetime import datetime
from typing import Optional, Dict, Any

import discord
from discord.ext import commands
from PIL import Image

from security import require_auth

try:
    import mss
except ImportError:
    mss = None

from stream_server import global_stream_server, ensure_desktop

# Загружаем вспомогательные функции проверки активного окна
from pathlib import Path
SUP_PATH = str(Path(__file__).resolve().parent.parent / "Supervisor")
if os.path.exists(SUP_PATH) and SUP_PATH not in sys.path:
    sys.path.insert(0, SUP_PATH)

try:
    import win32gui
    import win32process
    _has_win32 = True
except Exception:
    _has_win32 = False


def get_active_window_title() -> str:
    """Возвращает заголовок активного окна (например, 'Counter-Strike 2')."""
    if not _has_win32:
        return "Не определено"
    try:
        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            text = win32gui.GetWindowText(hwnd)
            return text if text else "Рабочий стол"
        return "Рабочий стол"
    except Exception:
        return "Не определено"


class ScreenStreamCog(commands.Cog, name="Трансляция и Экран"):
    """Захват экрана, запись игровых клипов и живая трансляция"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.watch_tasks: Dict[int, asyncio.Task] = {}

    @commands.command(name="screen", aliases=["shot", "скрин", "экран"], help="Сделать мгновенный снимок экрана хоста")
    @require_auth()
    async def capture_screen(self, ctx: commands.Context):
        ensure_desktop()
        if mss is None:
            await ctx.send("❌ Библиотека mss не установлена.")
            return

        loading = await ctx.send("📸 Делаю снимок экрана...")
        loop = asyncio.get_event_loop()

        def _grab():
            ensure_desktop()
            with mss.mss() as sct:
                mon = sct.monitors[1]
                raw_shot = sct.grab(mon)
                img = Image.frombytes("RGB", raw_shot.size, raw_shot.bgra, "raw", "BGRX")
                buf = io.BytesIO()
                img.save(buf, format="PNG", optimize=True)
                buf.seek(0)
                return buf, raw_shot.width, raw_shot.height

        try:
            buf, w, h = await loop.run_in_executor(None, _grab)
            active_win = get_active_window_title()
            timestamp = datetime.now().strftime("%H:%M:%S")

            file = discord.File(fp=buf, filename=f"screen_{int(time.time())}.png")
            embed = discord.Embed(
                title="🖥️ Снимок экрана компьютера",
                color=0x38bdf8,
                timestamp=datetime.now()
            )
            embed.add_field(name="🎮 Активное окно", value=f"`{active_win}`", inline=True)
            embed.add_field(name="📐 Разрешение", value=f"{w}x{h}", inline=True)
            embed.add_field(name="🕒 Время", value=timestamp, inline=True)
            embed.set_image(url=f"attachment://{file.filename}")
            embed.set_footer(text="NoiraLimai Screen Capture")

            await ctx.send(file=file, embed=embed)
            await loading.delete()
        except Exception as e:
            await loading.edit(content=f"❌ Ошибка захвата экрана: {e}")

    @commands.command(name="clip", aliases=["клип", "запись"], help="Записать видеоклип экрана (3-15 сек): !clip 5")
    @require_auth()
    async def record_clip(self, ctx: commands.Context, seconds: int = 5):
        if not 3 <= seconds <= 15:
            await ctx.send("❌ Длительность клипа должна быть от 3 до 15 секунд!")
            return

        ensure_desktop()
        if mss is None:
            await ctx.send("❌ Библиотека mss не установлена.")
            return

        active_win = get_active_window_title()
        msg = await ctx.send(f"🎬 Записываю видеоклип экрана ({seconds} сек) в окне `{active_win}`...")

        loop = asyncio.get_event_loop()
        temp_dir = os.path.join(os.environ.get("TEMP", r"C:\Windows\Temp"), "noira_clips")
        os.makedirs(temp_dir, exist_ok=True)
        clip_path = os.path.join(temp_dir, f"clip_{int(time.time())}.mp4")

        def _record():
            ensure_desktop()
            with mss.mss() as sct:
                mon = sct.monitors[1]
                w, h = mon["width"], mon["height"]
                cmd = [
                    "ffmpeg", "-y",
                    "-f", "rawvideo",
                    "-pix_fmt", "bgra",
                    "-s", f"{w}x{h}",
                    "-r", "24",
                    "-i", "-",
                    "-c:v", "libx264",
                    "-pix_fmt", "yuv420p",
                    "-preset", "ultrafast",
                    "-crf", "28",
                    clip_path
                ]
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )
                start_time = time.time()
                while time.time() - start_time < seconds:
                    ensure_desktop()
                    raw = sct.grab(mon).raw
                    try:
                        proc.stdin.write(raw)
                    except (BrokenPipeError, OSError):
                        break
                    time.sleep(0.04)  # ~24 fps

                try:
                    proc.stdin.close()
                    proc.wait(timeout=5)
                except Exception:
                    pass

        try:
            await loop.run_in_executor(None, _record)

            if os.path.exists(clip_path) and os.path.getsize(clip_path) > 0:
                file_size_mb = os.path.getsize(clip_path) / (1024 * 1024)
                if file_size_mb > 25:
                    await msg.edit(content=f"⚠️ Размер клипа ({file_size_mb:.1f} МБ) превышает лимит загрузки Discord.")
                    return

                file = discord.File(clip_path, filename=f"clip_{int(time.time())}.mp4")
                embed = discord.Embed(
                    title="🎬 Видеоклип экрана компьютера",
                    description=f"🎮 **Активное окно:** `{active_win}`\n⏱️ **Длительность:** {seconds} сек.",
                    color=0xa855f7
                )
                await ctx.send(file=file, embed=embed)
                await msg.delete()
            else:
                await msg.edit(content="❌ Не удалось сформировать видеоклип.")
        except Exception as e:
            await msg.edit(content=f"❌ Ошибка записи клипа: {e}")
        finally:
            # Очищаем временный файл через 10 секунд
            def _clean():
                time.sleep(10)
                try:
                    if os.path.exists(clip_path):
                        os.remove(clip_path)
                except Exception:
                    pass
            loop.run_in_executor(None, _clean)

    @commands.command(name="livestream", aliases=["stream", "стрим", "эфир"], help="Запустить сервер живой веб-трансляции экрана")
    @require_auth()
    async def start_stream(self, ctx: commands.Context):
        ok, msg_text = global_stream_server.start()
        urls = global_stream_server.get_stream_urls()

        embed = discord.Embed(
            title="🔴 Прямая трансляция экрана хоста",
            description="Сервер трансляции запущен в реальном времени (до 30 кадров/сек)!\n"
                        "Любой участник может открыть ссылку в браузере или на телефоне:",
            color=0xef4444
        )
        for i, u in enumerate(urls, start=1):
            embed.add_field(name=f"🌐 Ссылка #{i}", value=f"[Смотреть трансляцию]({u})\n`{u}`", inline=False)

        embed.add_field(
            name="💡 Как смотреть?",
            value="Просто кликните по ссылке в браузере. Трансляция идет напрямую с минимальной задержкой.",
            inline=False
        )
        embed.set_footer(text="Для остановки трансляции используйте: !stopstream")
        await ctx.send(embed=embed)

    @commands.command(name="stopstream", aliases=["стопстрим", "endstream"], help="Остановить живую веб-трансляцию")
    @require_auth()
    async def stop_stream(self, ctx: commands.Context):
        if not global_stream_server.is_running:
            await ctx.send("❌ Трансляция экрана в данный момент не активна.")
            return

        global_stream_server.stop()
        await ctx.send("🛑 Прямая веб-трансляция экрана остановлена.")

    @commands.command(name="watch", aliases=["слежка", "монитор"], help="Включить периодическое обновление скриншота в чате: !watch 5")
    @require_auth()
    async def watch_screen(self, ctx: commands.Context, interval: int = 5):
        if interval < 3:
            await ctx.send("❌ Минимальный интервал — 3 секунды!")
            return

        channel_id = ctx.channel.id
        if channel_id in self.watch_tasks and not self.watch_tasks[channel_id].done():
            await ctx.send("⚠️ Мониторинг в этом канале уже запущен. Используйте `!unwatch` для остановки.")
            return

        msg = await ctx.send("📡 Запускаю живой монитор экрана...")

        async def _watch_loop():
            try:
                while True:
                    ensure_desktop()
                    loop = asyncio.get_event_loop()

                    def _grab_small():
                        ensure_desktop()
                        with mss.mss() as sct:
                            mon = sct.monitors[1]
                            raw = sct.grab(mon)
                            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                            img.thumbnail((1280, 720), Image.Resampling.LANCZOS)
                            buf = io.BytesIO()
                            img.save(buf, format="JPEG", quality=70)
                            buf.seek(0)
                            return buf

                    buf = await loop.run_in_executor(None, _grab_small)
                    file = discord.File(buf, filename="watch.jpg")
                    active_win = get_active_window_title()

                    embed = discord.Embed(
                        title="📡 Мониторинг экрана NoiraLimai",
                        color=0x22c55e,
                        timestamp=datetime.now()
                    )
                    embed.add_field(name="🎮 Окно", value=f"`{active_win}`", inline=True)
                    embed.add_field(name="🔄 Обновление", value=f"Каждые {interval}с", inline=True)
                    embed.set_image(url="attachment://watch.jpg")
                    embed.set_footer(text="Для остановки введите: !unwatch")

                    await msg.edit(content=None, attachments=[file], embed=embed)
                    await asyncio.sleep(interval)
            except asyncio.CancelledError:
                pass
            except Exception as e:
                print(f"[!] Watch error: {e}")

        task = self.bot.loop.create_task(_watch_loop())
        self.watch_tasks[channel_id] = task

    @commands.command(name="unwatch", aliases=["стопмонитор"], help="Остановить режим периодического обновления экрана")
    @require_auth()
    async def unwatch_screen(self, ctx: commands.Context):
        channel_id = ctx.channel.id
        if channel_id in self.watch_tasks:
            task = self.watch_tasks.pop(channel_id)
            task.cancel()
            await ctx.send("⏹️ Мониторинг экрана остановлен.")
        else:
            await ctx.send("❌ В этом канале мониторинг не был запущен.")


async def setup(bot: commands.Bot):
    await bot.add_cog(ScreenStreamCog(bot))
