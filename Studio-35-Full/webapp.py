"""Mini App. Приватные действия и файлы доступны по проверенной подписи Telegram."""

import asyncio
import hashlib
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiogram.utils.web_app import safe_parse_webapp_init_data
from aiohttp import web

from chat import send_handoff
from pages import LIMIT, count
from storage import unpack
from studio import Studio

ROOT = Path(__file__).resolve().parent / "web"
PUBLIC = {
    "Manrope_700Bold.ttf",
    "PlayfairDisplay_400Regular_Italic.ttf",
    "Manrope_400Regular.ttf",
    "PlayfairDisplay_400Regular.ttf",
    "index.html",
    "style.css",
    "caveat.woff2",
    "Caveat-OFL.txt",
    "app.js",
    "album.js",
    "client.js",
    "studio35.js",
    "studio35.css",
    "offline.html",
    "404.html",
    "client.css",
    "album.css",
    "book.css",
    "legal.js",
    "reviews.js",
    *(f"note{i}.webp" for i in range(6)),
    "grain.webp",
    "logo.webp",
    "hero.webp",
    "price.jpg",
    "manifest.webmanifest",
    "icon192.png",
    "icon512.png",
    "sw.js",
}
NAV = {"home", "start", "orders:0", "profile", "price", "gallery:0", "admin"}
TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "mp4": "video/mp4",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def identity(c, raw):
    try:
        if not raw or len(raw) > 10000:
            raise ValueError()
        pairs = parse_qsl(raw, strict_parsing=True)
        if len(pairs) != len(dict(pairs)):
            raise ValueError()
        init = safe_parse_webapp_init_data(c["token"], raw)
        if not init.user or not -60 <= time.time() - init.auth_date.timestamp() <= 3600:
            raise ValueError()
        return init.user.id, init.user.username
    except Exception:
        raise web.HTTPUnauthorized(
            text="Откройте студию заново через Telegram."
        ) from None


def input_type(s):
    v = s.get("view")
    if v == "wizard":
        return s.get("step", "")
    if v == "ainput":
        return "admin_" + s["input"]
    return v or "consent"


async def parse_file(part, mode):
    name = Path(part.filename or "file").name
    ext = Path(name).suffix.lower()[1:]
    valid = {
        "source": ["docx", "pdf", "jpg", "jpeg", "png"],
        "admin_gallery": ["jpg", "jpeg", "png", "mp4"],
        "admin_photo": ["jpg", "jpeg", "png"],
    }
    valid["website"] = valid["source"] + ["txt", "doc", "rtf", "pptx", "odt", "xlsx"]
    if ext not in valid.get(mode, []):
        raise ValueError("Этот формат не подходит для текущего шага.")
    raw = bytearray()
    while chunk := await part.read_chunk(65536):
        raw.extend(chunk)
        if len(raw) > LIMIT:
            raise ValueError("Размер файла превышает 15 МБ.")
    raw = bytes(raw)
    from safeguards import scan

    await scan(raw)
    if (
        not raw
        or not {
            "jpg": raw.startswith(b"\xff\xd8\xff"),
            "jpeg": raw.startswith(b"\xff\xd8\xff"),
            "png": raw.startswith(b"\x89PNG\r\n\x1a\n"),
            "mp4": raw[4:8] == b"ftyp",
            "pdf": b"%PDF-" in raw[:1024],
            "docx": raw.startswith(b"PK"),
            "txt": True,
            "doc": raw.startswith(bytes.fromhex("d0cf11e0")),
            "rtf": raw.startswith(b"{\\rtf"),
            "pptx": raw.startswith(b"PK"),
            "xlsx": raw.startswith(b"PK"),
            "odt": raw.startswith(b"PK"),
        }[ext]
    ):
        raise ValueError("Не удалось проверить формат файла.")
    key = secrets.token_hex(24)
    kind = (
        ("video" if ext == "mp4" else "photo")
        if mode.startswith("admin_")
        else "document"
    )
    m = dict(
        id=key,
        upload=key,
        type=kind,
        ext=ext,
        filename=(re.sub(r"[^\w .()-]", "_", name) or "file")[-100:],
        unique=hashlib.sha256(raw).hexdigest(),
    )
    if mode == "website" and ext not in ("pdf", "docx", "png", "jpg", "jpeg"):
        m.update(n=0, method="вручную")
    elif mode in ("website", "source"):
        if ext in ("pdf", "docx"):
            try:
                m["n"], m["method"] = await asyncio.to_thread(count, raw, ext)
            except Exception:
                if mode == "website":
                    m.update(n=0, method="вручную")
                    return m, raw
                raise ValueError(
                    "Не удалось прочитать файл. Пришлите PDF без пароля или фото."
                ) from None
        else:
            m.update(n=1, method="фото")
    return m, raw


TRAFFIC = web.AppKey("traffic", dict)
SECURE_ORIGIN = web.AppKey("origin", str)


@web.middleware
async def protections(request, handler):
    try:
        if (
            request.method == "POST"
            and request.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            raise web.HTTPForbidden()
        if request.method == "POST" or request.path.startswith(
            ("/site/gallery/", "/site/ticket/")
        ):
            counters = request.app[TRAFFIC]
            minute = int(time.monotonic() // 60)
            if counters.get("minute") != minute:
                counters.clear()
                counters["minute"] = minute
            bucket = (
                request.path
                if request.path in ("/site/metric", "/site/upload", "/site/auth/verify")
                else "general"
            )
            key = (request.remote, bucket)
            if len(counters) > 20000 or counters.get(key, 0) >= {
                "/site/metric": 180,
                "/site/upload": 90,
                "/site/auth/verify": 120,
            }.get(bucket, 600):
                raise web.HTTPTooManyRequests(
                    text="Слишком много запросов. Повторите через минуту."
                )
            counters[key] = counters.get(key, 0) + 1
        r = await handler(request)
    except ValueError as exc:
        msg = str(exc)
        safe = (
            len(msg) < 280
            and re.match("[А-ЯЁ]", msg)
            and not any(x in msg for x in ("\n", "/", "\\"))
        )
        r = web.Response(
            status=400, text=msg if safe else "Проверьте введённые данные."
        )
    except web.HTTPException as e:
        r = web.Response(status=e.status, text=e.text)
    except Exception as exc:
        import logging

        logging.getLogger(__name__).error("Ошибка HTTP · %s", type(exc).__name__)
        r = web.Response(status=500, text="Сервис временно недоступен.")
    if request.secure or str(request.app.get(SECURE_ORIGIN, "")).startswith("https://"):
        r.headers["Strict-Transport-Security"] = "max-age=15552000"
    r.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    r.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.path.startswith(("/site/", "/api/")):
        r.headers["X-Robots-Tag"] = "noindex, nofollow"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Cache-Control"] = "no-store"
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; frame-ancestors https://web.telegram.org https://*.telegram.org 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; connect-src 'self'"
    )
    return r


def application(db, c, bot):
    app = web.Application(client_max_size=LIMIT + 65536, middlewares=[protections])
    app[TRAFFIC] = {}
    app[SECURE_ORIGIN] = c.get("url", "")
    locks = c.setdefault("_locks", [asyncio.Lock() for _ in range(257)])
    convert = asyncio.Semaphore(2)
    sessions = {}

    def state(u):
        user = db.user(u)
        return unpack(user["session"]) if user else {}

    def basic(u):
        return dict(
            prices=db.prices(),
            contact="https://t.me/" + c["contact"],
            admin=False,
            registered=bool(db.user(u)),
            bot=c.get("bot_name", ""),
        )

    async def static(request):
        from xml.sax.saxutils import escape

        root = c.get("url", "").rstrip("/")
        path = request.path
        if os.getenv("STUDIO_MAINTENANCE") == "1" and (
            path.startswith("/services/") or path in ("/", "/index.html")
        ):
            return web.Response(
                status=503,
                text=(ROOT / "offline.html")
                .read_text()
                .replace("Нет подключения", "Технические работы")
                .replace(
                    "Проверьте интернет и обновите страницу.",
                    "Скоро снова можно будет оформить заказ.",
                ),
                content_type="text/html",
            )
        if path == "/healthz":
            ok = all(
                time.monotonic() - c.get(k, -1000) < 300 for k in ("_beat", "_worker")
            )
            return web.Response(
                status=200 if ok else 503, text="OK" if ok else "Unavailable"
            )
        if path == "/robots.txt":
            return web.Response(
                text="User-agent: *\nDisallow: /site/\nDisallow: /api/\n"
                + ("Sitemap: " + root + "/sitemap.xml" if root else "")
            )
        if path == "/sitemap.xml" and root:
            paths = [
                "/",
                "/services/notes",
                "/services/essay",
                "/services/lab",
                "/services/draw",
                "/services/course",
            ]
            return web.Response(
                content_type="application/xml",
                text='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                + "".join(
                    "<url><loc>" + escape(root + x) + "</loc></url>" for x in paths
                )
                + "</urlset>",
            )
        if path.startswith("/services/") and path[10:] in (
            "notes",
            "essay",
            "lab",
            "draw",
            "course",
        ):
            from pricing import KINDS

            title = KINDS[path[10:]]
            content = (
                (ROOT / "index.html")
                .read_text()
                .replace("<head>", '<head><base href="/">')
                .replace(
                    "The Calligrapher’s Studio · Рукописные работы",
                    title + " в Уфе · Calligrapher Studio",
                )
                .replace("Конспекты и рефераты<br />", title + "<br />")
            )
            content = content.replace(
                "CALLIGRAPHER STUDIO в Уфе.", title + " на заказ в Уфе."
            ).replace(
                "CALLIGRAPHER STUDIO · Уфа", title + " · Уфа · CALLIGRAPHER STUDIO"
            )
            if root:
                content = content.replace(
                    "</head>",
                    f'<link rel="canonical" href="{escape(root+path)}"></head>',
                ).replace('content="/hero.webp"', f'content="{escape(root)}/hero.webp"')
            return web.Response(text=content, content_type="text/html")
        if root and path in ("/", "/index.html"):
            content = (
                (ROOT / "index.html")
                .read_text()
                .replace(
                    "</head>", f'<link rel="canonical" href="{escape(root)}/"></head>'
                )
                .replace('content="/hero.webp"', f'content="{escape(root)}/hero.webp"')
            )
            return web.Response(text=content, content_type="text/html")
        name = request.match_info.get("name") or "index.html"
        if (
            name not in PUBLIC
            or (ROOT / name).is_symlink()
            or not (ROOT / name).is_file()
        ):
            if "text/html" in request.headers.get("Accept", "") and not path.startswith(
                ("/site/", "/api/")
            ):
                return web.Response(
                    status=404,
                    text=(ROOT / "404.html").read_text(),
                    content_type="text/html",
                )
            raise web.HTTPNotFound()
        return web.FileResponse(ROOT / name)

    async def config(request):
        return web.json_response(
            {
                "live": True,
                "bot": c.get("bot_name", ""),
                "prices": db.prices(),
                "contact": "https://t.me/" + c["contact"],
            }
        )

    async def media(request):
        u, _ = identity(c, request.headers.get("X-Telegram-Init-Data"))
        entry = sessions.get(u, {})
        m = entry.get("media", {}).get(request.match_info["ticket"])
        if not m or not db.user(u) or entry["rev"] != state(u).get("rev"):
            raise web.HTTPForbidden()
        ext = m.get("ext", "jpg")
        if m["type"] == "local":
            return web.FileResponse(ROOT / "price.jpg")
        if m.get("upload"):
            row = db.one("SELECT bytes FROM uploads WHERE key=?", m["upload"])
            if not row:
                raise web.HTTPNotFound()
            data = row[0]
        else:
            try:
                data = (await bot.download(m["id"], timeout=35)).getvalue()
            except Exception:
                raise web.HTTPBadGateway(text="Файл доступен в чате бота.") from None
        return web.Response(
            body=data, content_type=TYPES.get(ext, "application/octet-stream")
        )

    async def event(request):
        u, name = identity(c, request.headers.get("X-Telegram-Init-Data"))
        if request.query.get("action") == "admin":
            raise web.HTTPForbidden()
        async with locks[u % len(locks)]:
            if request.query.get("open") == "1":
                return web.json_response(basic(u))
            session = sessions.get(u, {})
            s = state(u)
            action = request.query.get("action", "")
            m = None
            t = ""
            if action not in NAV:
                if (
                    not session
                    or session.get("rev") != s.get("rev")
                    or request.query.get("key") != session.get("key")
                ):
                    raise web.HTTPConflict(
                        text="Этот шаг изменился. Вернитесь в меню и откройте нужный раздел."
                    )
                if action == "input":
                    mode = input_type(s)
                    if mode == "receipt":
                        raise web.HTTPConflict(
                            text="Чек нужно прикрепить в личном чате с ботом."
                        )
                    action = ""
                    if request.content_type == "multipart/form-data":
                        if (
                            not db.user(u)
                            or (request.content_length or 0) > LIMIT + 65536
                        ):
                            raise ValueError("Файл слишком большой.")
                        reader = await request.multipart()
                        part = await reader.next()
                        if not part or part.name != "file":
                            raise ValueError("Выберите файл.")
                        async with convert:
                            m, raw = await parse_file(part, mode)
                        if state(u).get("rev") != session.get("rev"):
                            raise web.HTTPConflict(text="Повторите загрузку.")
                        with db.db:
                            db.run(
                                "INSERT INTO uploads VALUES(?,?,?)",
                                (
                                    m["upload"],
                                    None if mode.startswith("admin_") else u,
                                    raw,
                                ),
                            )
                    else:
                        if not request.content_length or request.content_length > 16000:
                            raise ValueError("Проверьте длину текста.")
                        t = (await request.text()).strip()
                else:
                    if action not in session["allowed"]:
                        raise web.HTTPForbidden()
            try:
                studio = Studio(db, {**c, "_web": True})
                replies = studio.handle(u, name, action, t, m)
            finally:
                if m:
                    db.clean_uploads(u)
            handoff = None
            if studio.handoff:
                status = await send_handoff(bot, db, c, u, studio.handoff)
                handoff = dict(status=status, order=studio.handoff["id"])
                if status == "closed":
                    replies = studio.handle(u, name, "orders:0")
            s = state(u)
            entry = dict(
                rev=s.get("rev"),
                key=secrets.token_hex(12),
                allowed=set(),
                media={},
                ts=time.time(),
            )
            if len(sessions) > 1000:
                for k in list(sessions):
                    if sessions[k]["ts"] < time.time() - 3600:
                        del sessions[k]
            sessions[u] = entry
            output = []
            for item in replies:
                if "to" in item:
                    await bot.send_message(chat_id=item["to"], text=item["body"])
                    continue
                rows = []
                for row in item.get("buttons") or []:
                    buttons = []
                    for label, v in row:
                        if v.startswith("webapp:"):
                            continue
                        if not v.startswith("https://"):
                            entry["allowed"].add(v)
                        buttons.append([label, v])
                    if buttons:
                        rows.append(buttons)
                block = dict(text=item["body"], buttons=rows)
                if f := item.get("media"):
                    ticket = secrets.token_urlsafe(20)
                    entry["media"][ticket] = f
                    block["media"] = dict(
                        ticket=ticket,
                        ext=f.get("ext", "jpg"),
                        name=f.get("filename", "Вложение"),
                    )
                output.append(block)
            return web.json_response(
                dict(
                    **basic(u),
                    key=entry["key"],
                    mode=input_type(s),
                    view=s.get("view"),
                    blocks=output,
                    handoff=handoff,
                )
            )

    from portal import routes

    routes(app, db, c, bot, parse_file)
    app.router.add_get("/api/config", config)
    app.router.add_post("/api/action", event)
    app.router.add_get("/api/media/{ticket}", media)
    app.router.add_get("/{name:.*}", static)
    return app


async def launch(db, c, bot):
    runner = web.AppRunner(application(db, c, bot), access_log=None)
    await runner.setup()
    if os.getenv("RENDER_EXTERNAL_URL") or os.getenv("RENDER") == "true":
        host = "0.0.0.0"
        port = int(os.getenv("PORT", "10000"))
    else:
        host = os.getenv("WEB_HOST", "127.0.0.1")
        port = int(os.getenv("WEB_PORT", "8080"))
    if c.get("_socket"):
        await web.SockSite(runner, c["_socket"]).start()
    else:
        await web.TCPSite(runner, host, port).start()
    print(f"Mini App · {c.get('url') or f'http://{host}:{port}'}", flush=True)
    return runner
