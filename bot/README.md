# Video Downloader Telegram Bot — деплой на VPS (179.253.65.190)

Готовый проект (YouTube, Instagram, X.com) под путь `http://igrovoikompas.ru/youtube/` через Docker Compose и Nginx.

## 1. Публикация в репозиторий `doktorpull/twitch-youtube-tg-parser`

Запушьте проект в репозиторий, после чего клонируйте его на VPS:

## 2. Установка на VPS (`179.253.65.190`) с GitHub

Подключитесь к серверу по SSH:
```bash
ssh root@179.253.65.190
cd /opt/projects
git clone https://github.com/doktorpull/twitch-youtube-tg-parser.git youtube-bot
cd /opt/projects/youtube-bot/bot
mkdir -p data
cp .env.example .env
nano .env
```

В `.env` обязательно заполните:
- `BOT_TOKEN` — токен от `@BotFather`
- `BOT_USERNAME` — юзернейм бота (без `@`)
- Если сервер находится в РФ и площадки заблокированы: укажите `YTDLP_PROXY=socks5://host.docker.internal:10808` (адрес вашего прокси-клиента на VPS).
- Для авторизации (особенно актуально для Instagram и YouTube) можно положить единый `cookies.txt` в `/opt/projects/youtube-bot/bot/data/cookies.txt` или отдельные файлы `instagram_cookies.txt`, `x_cookies.txt`, `youtube_cookies.txt` в папку `data/`.

## 3. Запуск и обновление через Docker

```bash
cd /opt/projects/youtube-bot/bot
docker compose up -d --build
```

Дальнейшие обновления с GitHub на VPS делаются командами:
```bash
cd /opt/projects/youtube-bot && git pull && cd bot && docker compose up -d --build
```

Проверка логов:
```bash
docker compose logs -f
```

## 4. Подключение к `http://igrovoikompas.ru/youtube/` через Nginx

Вставьте содержимое `nginx-youtube.conf` в блок `server { ... }` вашего сайта `igrovoikompas.ru` (обычно `/etc/nginx/sites-available/igrovoikompas.ru`), проверьте конфиг и перезагрузите Nginx:

```bash
nginx -t && systemctl reload nginx
```

После этого по адресу `http://igrovoikompas.ru/youtube/` откроется страница бота, а сам бот будет обрабатывать ссылки в Telegram в режиме `polling`.

> **Важно про `webhook`:** Telegram позволяет использовать `BOT_MODE=webhook` **только по HTTPS** (с SSL-сертификатом, например через `certbot --nginx -d igrovoikompas.ru`). Пока сайт работает по `http://`, оставляйте `BOT_MODE=polling` — бот работает полностью и без SSL.
