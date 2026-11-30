import {useState} from 'react';
import {Check, Copy, Server, Terminal, Shield, Trash2, Video} from 'lucide-react';

interface CodeBlockProps {
  title: string;
  code: string;
}

function CodeBlock({title, code}: CodeBlockProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    await navigator.clipboard.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/90 overflow-hidden">
      <div className="flex items-center justify-between border-b border-slate-800 px-4 py-2.5 bg-slate-900">
        <span className="text-xs font-medium text-slate-300">{title}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1.5 rounded-md bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700 transition-colors cursor-pointer"
        >
          {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
          {copied ? 'Скопировано' : 'Копировать'}
        </button>
      </div>
      <pre className="overflow-x-auto p-4 text-xs leading-relaxed text-slate-200 font-mono">
        <code>{code}</code>
      </pre>
    </div>
  );
}

const DOCKER_DEPLOY_CMD = `cd /opt/projects/youtube-bot/bot
mkdir -p data
cp .env.example .env
nano .env
docker compose up -d --build
docker compose logs -f`;

const NGINX_SNIPPET = `location /youtube/ {
    proxy_pass http://127.0.0.1:8085/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 120s;
}

location = /youtube {
    return 301 /youtube/;
}`;

const ENV_SAMPLE = `BOT_TOKEN=1234567890:YOUR_TELEGRAM_BOT_TOKEN
BOT_USERNAME=your_bot_username
BOT_MODE=polling
YTDLP_PROXY=socks5://host.docker.internal:10808
COOKIES_FILE=/app/data/cookies.txt`;

export default function App() {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 py-10 px-4 sm:px-6">
      <div className="mx-auto max-w-4xl space-y-8">
        <header className="space-y-3 border-b border-slate-800 pb-6">
          <div className="inline-flex items-center gap-2 rounded-md border border-sky-500/30 bg-sky-500/10 px-2.5 py-1 text-xs font-medium text-sky-300">
            <Server className="h-3.5 w-3.5" />
            VPS 179.253.65.190 · igrovoikompas.ru/youtube/
          </div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-white">
            Video Downloader Telegram Bot (YouTube, Instagram, X.com)
          </h1>
          <p className="text-sm text-slate-400 max-w-2xl">
            Исходный код Python-бота на yt-dlp, Dockerfile и Nginx-конфигурация находятся в папке{' '}
            <code className="rounded bg-slate-900 px-1.5 py-0.5 text-slate-200">bot/</code>.
          </p>
        </header>

        <section className="grid gap-4 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
            <Video className="h-5 w-5 text-sky-400" />
            <h2 className="text-sm font-medium text-white">Выбор качества</h2>
            <p className="text-xs text-slate-400 leading-relaxed">
              Меню форматов 360p–1080p и MP3 с оценкой размера файла через yt-dlp и ffmpeg.
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
            <Trash2 className="h-5 w-5 text-emerald-400" />
            <h2 className="text-sm font-medium text-white">Чистый чат</h2>
            <p className="text-xs text-slate-400 leading-relaxed">
              Inline-меню и временный статус загрузки автоматически удаляются перед отправкой файла.
            </p>
          </div>
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-2">
            <Shield className="h-5 w-5 text-amber-400" />
            <h2 className="text-sm font-medium text-white">Прокси и Cookies для РФ</h2>
            <p className="text-xs text-slate-400 leading-relaxed">
              Трафик yt-dlp направляется через YTDLP_PROXY (SOCKS5/HTTP) и cookies.txt в data/.
            </p>
          </div>
        </section>

        <section className="space-y-4">
          <div className="flex items-center gap-2 text-sm font-medium text-white">
            <Terminal className="h-4 w-4 text-sky-400" />
            Команды установки на VPS (из папки bot/)
          </div>
          <CodeBlock title="1. Запуск Docker-контейнера" code={DOCKER_DEPLOY_CMD} />
          <CodeBlock title="2. Настройка .env (прокси нужен только если VPS в РФ)" code={ENV_SAMPLE} />
          <CodeBlock title="3. Блок Nginx для http://igrovoikompas.ru/youtube/" code={NGINX_SNIPPET} />
        </section>
      </div>
    </div>
  );
}
