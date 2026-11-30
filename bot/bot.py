import asyncio
import html
import logging
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any

from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router, types
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.filters import CommandStart
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
import yt_dlp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("yt-bot")

BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
BOT_USERNAME = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
BOT_MODE = os.getenv("BOT_MODE", "polling").strip().lower()
WEBHOOK_BASE_URL = os.getenv("WEBHOOK_BASE_URL", "https://igrovoikompas.ru/youtube").rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip() or None
YTDLP_PROXY = os.getenv("YTDLP_PROXY", "").strip() or None
COOKIES_FILE = os.getenv("COOKIES_FILE", "/app/data/cookies.txt").strip()
MAX_CONCURRENT_DOWNLOADS = max(1, int(os.getenv("MAX_CONCURRENT_DOWNLOADS", "2")))
MAX_FILE_SIZE_MB = max(1, int(os.getenv("MAX_FILE_SIZE_MB", "49")))
TELEGRAM_API_URL = os.getenv("TELEGRAM_API_URL", "https://api.telegram.org").rstrip("/")
WEB_HOST = os.getenv("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.getenv("WEB_PORT", "8080"))

YOUTUBE_URL_RE = re.compile(
    r"(https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?v=|shorts/|live/|embed/)|youtu\.be/)[^\s<>\"']+)",
    re.IGNORECASE,
)

TASK_TTL_SECONDS = 3600
PENDING_TASKS: dict[str, dict[str, Any]] = {}
DOWNLOAD_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)

router = Router()


def cleanup_old_tasks() -> None:
    now = time.time()
    expired = [k for k, v in PENDING_TASKS.items() if now - v["created_at"] > TASK_TTL_SECONDS]
    for key in expired:
        PENDING_TASKS.pop(key, None)


def base_ydl_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    if YTDLP_PROXY:
        opts["proxy"] = YTDLP_PROXY
    if COOKIES_FILE and Path(COOKIES_FILE).is_file() and Path(COOKIES_FILE).stat().st_size > 0:
        opts["cookiefile"] = COOKIES_FILE
    return opts


def format_size(num_bytes: int | float | None) -> str:
    if not num_bytes or num_bytes <= 0:
        return "~?"
    mb = num_bytes / (1024 * 1024)
    return f"~{mb:.1f} МБ"


def probe_formats_sync(url: str) -> dict[str, Any]:
    opts = base_ydl_opts()
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    formats = info.get("formats") or []
    best_audio_size = 0
    for fmt in formats:
        if fmt.get("vcodec") == "none" and fmt.get("acodec") != "none":
            size = fmt.get("filesize") or fmt.get("filesize_approx") or 0
            if size > best_audio_size:
                best_audio_size = size

    target_heights = [360, 480, 720, 1080]
    available: dict[int, int] = {}

    for h in target_heights:
        matching_sizes = []
        for fmt in formats:
            if fmt.get("vcodec") != "none" and fmt.get("height") == h:
                v_size = fmt.get("filesize") or fmt.get("filesize_approx") or 0
                if fmt.get("acodec") == "none":
                    total = v_size + best_audio_size if v_size else 0
                else:
                    total = v_size
                matching_sizes.append(total)
        if matching_sizes:
            non_zero = [s for s in matching_sizes if s > 0]
            available[h] = min(non_zero) if non_zero else 0

    return {
        "title": info.get("title") or "YouTube Video",
        "duration": info.get("duration") or 0,
        "heights": available,
        "audio_size": best_audio_size,
    }


def download_media_sync(url: str, mode: str, out_dir: str) -> tuple[Path, dict[str, Any]]:
    opts = base_ydl_opts()
    opts["outtmpl"] = f"{out_dir}/%(id)s.%(ext)s"

    if mode == "mp3":
        opts.update(
            {
                "format": "bestaudio/best",
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "192",
                    }
                ],
            }
        )
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            base_path = Path(ydl.prepare_filename(info))
            mp3_path = base_path.with_suffix(".mp3")
            if not mp3_path.exists():
                candidates = list(Path(out_dir).glob("*.mp3"))
                if not candidates:
                    raise FileNotFoundError("Не удалось сконвертировать аудио в MP3")
                mp3_path = candidates[0]
            return mp3_path, info

    height = int(mode)
    opts.update(
        {
            "format": (
                f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
                f"bestvideo[height<={height}]+bestaudio/"
                f"best[height<={height}]/best"
            ),
            "merge_output_format": "mp4",
        }
    )
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        mp4_path = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
        if not mp4_path.exists():
            candidates = list(Path(out_dir).glob("*.mp4")) + list(Path(out_dir).glob("*"))
            if not candidates:
                raise FileNotFoundError("Скачанный видеофайл не найден")
            mp4_path = candidates[0]
        return mp4_path, info


def build_quality_keyboard(task_id: str, meta: dict[str, Any]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    heights: dict[int, int] = meta["heights"]

    for h in sorted(heights.keys()):
        size_label = format_size(heights[h])
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"🎬 {h}p ({size_label})",
                    callback_data=f"dl:{task_id}:{h}",
                )
            ]
        )

    audio_label = format_size(meta.get("audio_size"))
    rows.append(
        [
            InlineKeyboardButton(
                text=f"🎵 Только аудио MP3 ({audio_label})",
                callback_data=f"dl:{task_id}:mp3",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="❌ Отмена",
                callback_data=f"cancel:{task_id}",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(CommandStart())
async def cmd_start(message: types.Message) -> None:
    await message.answer(
        "Отправьте ссылку на видео или Shorts с YouTube.\n"
        "Я покажу меню выбора качества, скачаю файл и удалю лишние сообщения меню."
    )


@router.message(F.text)
async def handle_text(message: types.Message) -> None:
    if not message.text:
        return

    match = YOUTUBE_URL_RE.search(message.text)
    if not match:
        await message.answer("Пришлите корректную ссылку на YouTube (youtube.com или youtu.be).")
        return

    url = match.group(1)
    cleanup_old_tasks()

    status_msg = await message.answer("🔍 Проверяю доступные форматы...")
    try:
        meta = await asyncio.to_thread(probe_formats_sync, url)
    except Exception as exc:
        logger.exception("Ошибка анализа ссылки %s", url)
        await status_msg.edit_text(f"Не удалось получить данные о видео: {exc}")
        return

    if not meta["heights"] and not meta.get("audio_size"):
        await status_msg.edit_text("Не найдено подходящих форматов для скачивания.")
        return

    task_id = secrets.token_hex(4)
    PENDING_TASKS[task_id] = {
        "url": url,
        "title": meta["title"],
        "user_id": message.from_user.id if message.from_user else 0,
        "created_at": time.time(),
    }

    safe_title = html.escape(meta["title"])
    await status_msg.edit_text(
        f"<b>{safe_title}</b>\n\nВыберите качество для скачивания:",
        parse_mode="HTML",
        reply_markup=build_quality_keyboard(task_id, meta),
    )


@router.callback_query(F.data.startswith("cancel:"))
async def handle_cancel(callback: types.CallbackQuery) -> None:
    _, task_id = callback.data.split(":", 1)
    task = PENDING_TASKS.get(task_id)
    if task and callback.from_user and task["user_id"] not in (0, callback.from_user.id):
        await callback.answer("Это меню открыл другой пользователь.", show_alert=True)
        return

    PENDING_TASKS.pop(task_id, None)
    await callback.answer("Отменено")
    if callback.message:
        try:
            await callback.message.delete()
        except Exception:
            pass


@router.callback_query(F.data.startswith("dl:"))
async def handle_download(callback: types.CallbackQuery, bot: Bot) -> None:
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Некорректные данные кнопки.", show_alert=True)
        return

    _, task_id, mode = parts
    task = PENDING_TASKS.get(task_id)
    if not task:
        await callback.answer("Меню устарело, отправьте ссылку ещё раз.", show_alert=True)
        if callback.message:
            try:
                await callback.message.delete()
            except Exception:
                pass
        return

    if callback.from_user and task["user_id"] not in (0, callback.from_user.id):
        await callback.answer("Это меню открыл другой пользователь.", show_alert=True)
        return

    PENDING_TASKS.pop(task_id, None)
    await callback.answer()

    chat_id = callback.message.chat.id if callback.message else callback.from_user.id

    # Удаляем сообщение с меню для сохранения чистоты переписки
    if callback.message:
        try:
            await callback.message.delete()
        except Exception:
            pass

    quality_label = "MP3" if mode == "mp3" else f"{mode}p"
    progress_msg = await bot.send_message(chat_id, f"⏳ Скачиваю ({quality_label})...")

    try:
        async with DOWNLOAD_SEMAPHORE:
            with tempfile.TemporaryDirectory(prefix="yt_") as tmpdir:
                file_path, info = await asyncio.to_thread(
                    download_media_sync, task["url"], mode, tmpdir
                )
                file_size_mb = file_path.stat().st_size / (1024 * 1024)

                if file_size_mb > MAX_FILE_SIZE_MB:
                    await progress_msg.edit_text(
                        f"Файл весит {file_size_mb:.1f} МБ — это больше лимита ({MAX_FILE_SIZE_MB} МБ). "
                        "Выберите качество ниже или подключите Local Bot API."
                    )
                    return

                # Удаляем временный статус перед отправкой файла
                try:
                    await progress_msg.delete()
                except Exception:
                    pass

                title = info.get("title") or task["title"]
                duration = info.get("duration")

                if mode == "mp3":
                    await bot.send_audio(
                        chat_id=chat_id,
                        audio=FSInputFile(file_path),
                        title=title,
                        duration=int(duration) if duration else None,
                    )
                else:
                    await bot.send_video(
                        chat_id=chat_id,
                        video=FSInputFile(file_path),
                        caption=title[:1024],
                        width=info.get("width"),
                        height=info.get("height"),
                        duration=int(duration) if duration else None,
                        supports_streaming=True,
                    )
    except Exception as exc:
        logger.exception("Ошибка скачивания %s", task["url"])
        try:
            await progress_msg.edit_text(f"Ошибка при скачивании: {exc}")
        except Exception:
            await bot.send_message(chat_id, f"Ошибка при скачивании: {exc}")


async def web_index(_request: web.Request) -> web.Response:
    bot_link_html = (
        f'<a class="btn" href="https://t.me/{html.escape(BOT_USERNAME)}">Открыть @{html.escape(BOT_USERNAME)} в Telegram</a>'
        if BOT_USERNAME
        else "<p>Бот запущен. Укажите <code>BOT_USERNAME</code> в <code>.env</code> для кнопки перехода.</p>"
    )
    body = f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>YouTube Downloader Bot — igrovoikompas.ru</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0f172a; color: #f8fafc; margin: 0;
      display: flex; min-height: 100vh; align-items: center; justify-content: center;
    }}
    .card {{
      background: #1e293b; border: 1px solid #334155; border-radius: 16px;
      padding: 32px; max-width: 460px; width: 90%; text-align: center;
      box-shadow: 0 20px 50px rgba(0,0,0,0.35);
    }}
    h1 {{ margin: 0 0 12px; font-size: 22px; }}
    p {{ color: #cbd5e1; line-height: 1.5; margin: 0 0 24px; }}
    .btn {{
      display: inline-block; background: #229ed9; color: #fff; text-decoration: none;
      padding: 12px 22px; border-radius: 10px; font-weight: 600;
    }}
    .meta {{ margin-top: 18px; font-size: 13px; color: #94a3b8; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>YouTube Downloader Telegram Bot</h1>
    <p>Отправьте боту ссылку на YouTube, выберите нужное качество видео или MP3 и получите файл в ответ.</p>
    {bot_link_html}
    <div class="meta">Режим: {html.escape(BOT_MODE)} · Сервис активен</div>
  </div>
</body>
</html>"""
    return web.Response(text=body, content_type="text/html")


async def web_health(_request: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "mode": BOT_MODE})


def create_bot() -> Bot:
    if TELEGRAM_API_URL != "https://api.telegram.org":
        session = AiohttpSession(api=TelegramAPIServer.from_base(TELEGRAM_API_URL, is_local=True))
        return Bot(token=BOT_TOKEN, session=session)
    return Bot(token=BOT_TOKEN)


async def main() -> None:
    bot = create_bot()
    dp = Dispatcher()
    dp.include_router(router)

    app = web.Application()
    app.router.add_get("/", web_index)
    app.router.add_get("/youtube", web_index)
    app.router.add_get("/youtube/", web_index)
    app.router.add_get("/health", web_health)
    app.router.add_get("/youtube/health", web_health)

    if BOT_MODE == "webhook":
        webhook_url = f"{WEBHOOK_BASE_URL}/webhook"
        logger.info("Запуск в режиме webhook: %s", webhook_url)

        async def on_startup(app_bot: Bot) -> None:
            await app_bot.set_webhook(webhook_url, secret_token=WEBHOOK_SECRET)

        dp.startup.register(on_startup)
        handler = SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=WEBHOOK_SECRET)
        handler.register(app, path="/webhook")
        handler.register(app, path="/youtube/webhook")
        setup_application(app, dp, bot=bot)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, WEB_HOST, WEB_PORT)
        await site.start()
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()
            await bot.session.close()
    else:
        logger.info("Запуск в режиме polling + web-страница на %s:%s", WEB_HOST, WEB_PORT)
        await bot.delete_webhook(drop_pending_updates=False)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, WEB_HOST, WEB_PORT)
        await site.start()
        try:
            await dp.start_polling(bot)
        finally:
            await runner.cleanup()
            await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
