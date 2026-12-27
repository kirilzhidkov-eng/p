"""Website API. Only a verified Telegram contact can receive a website login code."""

import os
import asyncio, hashlib, hmac, re, secrets, time
from datetime import datetime
from aiohttp import web
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
import desk
import notifications
import ops
from storage import pack, unpack, now, STATUS, stamp
from pricing import KINDS, PAPER, INK, TAKE, STYLE, calculate
from studio import studio_sample, Studio, data_files, order_text, ident
from pages import LIMIT

SESSION_TTL = 90 * 86400


def normalize(phone):
    digits = re.sub(r"[ ()+\-]", "", str(phone))
    if not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        raise ValueError("Введите телефон с кодом страны.")
    if digits.startswith("8") and len(digits) == 11:
        digits = "7" + digits[1:]
    return "+" + digits


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def clock():
    return int(time.time())


def check(test, msg):
    if not test:
        raise ValueError(msg)


def issue(c, phone):
    s = c["_otp"][phone]
    code = f"{secrets.randbelow(1000000):06d}"
    s.update(hash=digest(s["key"] + code), until=clock() + 60)
    return (
        "Код входа на сайт студии · "
        + code
        + "\nДействует 60 секунд. Никому не сообщайте код. Если вы его не запрашивали, проигнорируйте сообщение."
    )


async def handle_login(db, c, bot, msg):
    u = msg.from_user.id
    auth = c.setdefault("_otp", {})
    pending = c.setdefault("_binding", {})
    t = msg.text or ""
    if t.startswith("/start bind_"):
        token = t.split("bind_", 1)[1]
        phone = next(
            (
                p
                for p, s in auth.items()
                if s["key"] == token and s["binding"] > clock()
            ),
            None,
        )
        if not phone:
            await bot.send_message(
                u, "Ссылка устарела. Запросите вход на сайте ещё раз."
            )
        else:
            pending[u] = (phone, token)
            await bot.send_message(
                u,
                f"Для входа в студию подтвердите свой номер •••{phone[-4:]}. Нажимая кнопку, вы соглашаетесь на сохранение номера, Telegram ID и имени пользователя для авторизации и заказов. Оператор — {c['operator']}. Для отмены отправьте /start.",
                reply_markup=ReplyKeyboardMarkup(
                    keyboard=[
                        [
                            KeyboardButton(
                                text="Поделиться номером", request_contact=True
                            )
                        ]
                    ],
                    resize_keyboard=True,
                    one_time_keyboard=True,
                ),
            )
        return True
    if u not in pending:
        return False
    if t.startswith("/"):
        pending.pop(u, None)
        return False
    if not msg.contact:
        return False
    phone, token = pending[u]
    s = auth.get(phone, {})
    try:
        same = msg.contact.user_id == u and normalize(msg.contact.phone_number) == phone
    except ValueError:
        same = False
    if not same:
        await bot.send_message(
            u, "Номер не совпадает. Отправьте свой контакт кнопкой ниже."
        )
        return True
    pending.pop(u, None)
    if (
        s.get("key") != token
        or s.get("binding", 0) <= clock()
        or s.get("hash")
        or db.one("SELECT 1 FROM account WHERE phone=? OR uid=?", phone, u)
    ):
        text = "Привязка недоступна или ссылка устарела. Вернитесь на сайт и запросите код заново."
    else:
        db.register(u, msg.from_user.username)
        with db.db:
            db.run("INSERT INTO account(uid,phone) VALUES(?,?)", (u, phone))
        s["uid"] = u
        text = issue(c, phone)
    await bot.send_message(u, text, reply_markup=ReplyKeyboardRemove())
    return True


def routes(app, db, c, bot, parse_file):
    codes = c.setdefault("_otp", {})
    admins = c.get("admins", (c["admin"],))
    throttle = {}
    convert = asyncio.Semaphore(2)

    def session(req):
        token = req.cookies.get("studio")
        if not token:
            return None
        return db.one(
            "SELECT uid, expires FROM login WHERE token=? AND expires>?",
            digest(token),
            clock(),
        )

    def uid(req):
        row = session(req)
        if not row:
            raise web.HTTPUnauthorized(text="Войдите на сайт ещё раз.")
        return row[0]

    def guard(req):
        if req.headers.get("X-Studio") != "1":
            raise web.HTTPForbidden()

    async def body(req):
        guard(req)
        check(
            req.content_type == "application/json"
            and (req.content_length or 0) < 65536,
            "Неверный формат.",
        )
        d = await req.json()
        check(isinstance(d, dict), "Нужен объект.")
        return d

    async def auth(req):
        data = await body(req)
        phone = normalize(data.get("phone"))
        ts = clock()
        s = codes.get(phone, {})
        if s.get("blocked", 0) > ts:
            raise ValueError("Слишком много попыток. Попробуйте через 10 минут.")
        if req.match_info["mode"] == "code":
            check(data.get("agree") is True, "Подтвердите согласие.")
            check(
                max(s.get("sent", 0) + 60, s.get("until", 0)) <= ts,
                "Следующий код можно запросить через 60 секунд.",
            )
            for k, v in list(codes.items()):
                if max(v["sent"] + 900, v.get("blocked", 0)) <= ts:
                    codes.pop(k)
            ip = req.remote
            if c.get("trusted_proxy") and req.headers.get("X-Real-IP"):
                ip = req.headers["X-Real-IP"]
            for addr, deadline in list(throttle.items()):
                if deadline[0] <= ts:
                    throttle.pop(addr)
            limits = throttle.setdefault(ip, [ts + 600, 0])
            check(
                limits[1] < 40 and len(codes) < 5000,
                "Превышен лимит запросов. Попробуйте позже.",
            )
            limits[1] += 1
            key = secrets.token_urlsafe(24)
            codes[phone] = dict(key=key, sent=ts, binding=ts + 300, tries=0)
            row = db.one("SELECT uid FROM account WHERE phone=?", phone)
            if not row:
                return web.json_response(
                    {"bind": "https://t.me/" + c["bot_name"] + "?start=bind_" + key}
                )
            codes[phone]["uid"] = row[0]
            try:
                await bot.send_message(row[0], issue(c, phone))
            except Exception:
                codes[phone].pop("hash", None)
                raise ValueError(
                    "Бот не смог отправить код. Откройте его, нажмите /start и повторите через минуту."
                ) from None
            return web.json_response({"sent": True})
        check(
            s.get("until", 0) > ts and s.get("hash"), "Код ещё не выдан или уже истёк."
        )
        if not hmac.compare_digest(s["hash"], digest(s["key"] + str(data.get("code")))):
            s["tries"] += 1
            if s["tries"] >= 5:
                s.update(blocked=ts + 600, hash="")
                raise ValueError("Пять ошибок. Вход приостановлен на 10 минут.")
            raise ValueError("Неверный код.")
        row = db.one("SELECT uid FROM account WHERE phone=?", phone)
        check(row and row[0] == s.get("uid"), "Запросите код заново.")
        s["hash"] = ""
        token = secrets.token_urlsafe(36)
        with db.db:
            db.run(
                "UPDATE users SET consent=?,version=? WHERE uid=?",
                (stamp(), "site-2", row[0]),
            )
            db.run("DELETE FROM login WHERE expires<=?", (ts,))
            db.run(
                "INSERT INTO login VALUES(?,?,?)",
                (digest(token), row[0], ts + SESSION_TTL),
            )
            device_count = db.one("SELECT count(*) FROM login WHERE uid=?", row[0])[0]
            desk.device(db, digest(token), row[0], req.headers.get("User-Agent", ""))
            if device_count > 1:
                db.queue(
                    row[0],
                    "Новый вход на сайт студии. Если это не вы, завершите другие сеансы в профиле.",
                )
        res = web.json_response({"ok": True})
        return set_session(req, res, token)

    def set_session(req, res, token):
        res.set_cookie(
            "studio",
            token,
            max_age=SESSION_TTL,
            httponly=True,
            secure=bool(c.get("url")) or req.secure,
            samesite="Lax",
            path="/",
        )
        return res

    def renew(req, res, row):
        # Limit writes even when /me is polled every six seconds.
        ts = clock()
        if row and row["expires"] <= ts + SESSION_TTL - 3600:
            token = req.cookies["studio"]
            with db.db:
                updated = db.run(
                    "UPDATE login SET expires=? WHERE token=? AND expires>?",
                    (ts + SESSION_TTL, digest(token), ts),
                )
            if updated.rowcount:
                set_session(req, res, token)
        return res

    def blocked():
        return db.setting("blocked", "").split()

    async def public(req):
        row = session(req)
        variants = {}
        for ident, gid, label in db.all(
            "SELECT id,gid,label FROM variants ORDER BY id"
        ):
            variants.setdefault(gid, []).append(dict(id=ident, label=label))
        usage = dict(
            db.all(
                "SELECT json_extract(details,'$.studioId'), count(*) FROM orders WHERE paid_at IS NOT NULL AND details IS NOT NULL GROUP BY 1"
            )
        )
        res = web.json_response(
            dict(
                signed_in=bool(row),
                push=notifications.configured(),
                prices=db.prices(),
                paused=db.setting("paused") == "1",
                blocked=blocked(),
                locations=c.get("locations", []),
                capacity=int(db.setting("capacity", "0")),
                load=ops.load(db) if int(db.setting("capacity", "0")) else {},
                today=now().date().isoformat(),
                operator=c["operator"],
                address=c.get("operator_address"),
                email=c.get("privacy_email"),
                hosting=c.get("hosting_info"),
                contact="https://t.me/" + c["contact"],
                bot=c.get("bot_name", ""),
                banner=db.setting("banner", ""),
                hours=os.getenv("PUBLIC_HOURS", "")[:140],
                mapLink=(
                    os.getenv("STUDIO_MAP_URL", "")
                    if os.getenv("STUDIO_MAP_URL", "").startswith("https://")
                    else ""
                ),
                videoId=next(
                    (
                        x
                        for x in [os.getenv("STUDIO_VIDEO_ID", "")]
                        if x.isdigit()
                        and len(x) < 12
                        and db.one(
                            "SELECT 1 FROM gallery WHERE id=? AND studio=1 AND json_extract(media,'$.type')='video'",
                            x,
                        )
                    ),
                    None,
                ),
                completed=db.one("SELECT count(*) FROM orders WHERE status='done'")[0],
                pages_done=db.one(
                    "SELECT coalesce(sum(json_extract(details,'$.pages')),0) FROM orders WHERE status='done' AND details IS NOT NULL"
                )[0],
                verified=[
                    dict(text=r[0], stars=r[1])
                    for r in db.all(
                        "SELECT review,stars FROM public_reviews JOIN orders ON oid=id WHERE visible=1 AND status='done' AND review IS NOT NULL ORDER BY id DESC LIMIT 20"
                    )
                ],
                gallery=[
                    dict(
                        id=r["id"],
                        video=unpack(r["media"])["type"] == "video",
                        **({"uses": usage[r["id"]]} if usage.get(r["id"]) else {}),
                        **(
                            {"tag": tag}
                            if (tag := db.setting("tag" + str(r["id"])))
                            else {}
                        ),
                        **({"title": r["title"]} if r["title"] else {}),
                        **(
                            {"variants": variants[r["id"]]}
                            if r["id"] in variants
                            else {}
                        ),
                    )
                    for r in db.all(
                        "SELECT * FROM gallery WHERE studio=1 ORDER BY CAST(coalesce((SELECT v FROM settings WHERE k='sort'||gallery.id),'0') AS INTEGER) DESC,id DESC"
                    )
                ],
            )
        )

        return renew(req, res, row)

    def owned(u, i):
        row = db.one("SELECT * FROM orders WHERE uid=? AND id=?", u, i)
        if not row:
            raise web.HTTPNotFound(text="Заказ не найден.")
        return row

    def account(u):
        a = db.one("SELECT * FROM account WHERE uid=?", u)
        user = db.user(u)
        orders = []
        for r in db.all(
            "SELECT o.*,reason FROM orders o LEFT JOIN rejections ON oid=o.id WHERE uid=? ORDER BY id DESC",
            u,
        ):
            d = unpack(r["details"])
            progress = db.one("SELECT progress FROM tasks WHERE oid=?", r["id"])
            files = []
            for j, m in enumerate(
                [
                    *d["files"],
                    d.get("sample"),
                    unpack(r["receipt"]) if r["receipt"] else None,
                ]
            ):
                if m:
                    files.append(
                        dict(
                            name=(
                                (
                                    "Чек · "
                                    if j > len(d["files"])
                                    else "Почерк · " if j == len(d["files"]) else ""
                                )
                                + (m.get("filename") or "Вложение " + str(j + 1))
                            ),
                            preview=(
                                m.get("upload")
                                if m.get("ext") in ("jpg", "jpeg", "png")
                                else None
                            ),
                            url=f"/site/file/{r['id']}/{j}",
                        )
                    )
            orders.append(
                dict(
                    id=r["id"],
                    status=r["status"],
                    label=STATUS[r["status"]],
                    created=r["created"],
                    progress=progress[0] if progress else None,
                    messages=desk.thread(db, r["id"]),
                    consentReview=bool(
                        db.one("SELECT 1 FROM public_reviews WHERE oid=?", r["id"])
                    ),
                    sides=ops.units(d),
                    updated=r["updated"],
                    paid=r["paid_at"],
                    stars=r["stars"],
                    review=r["review"],
                    reason=r["reason"] if r["status"] == "pay" else None,
                    attempt=r["attempt"],
                    total=r["total"],
                    bill=unpack(r["bill"]),
                    details={
                        k: d.get(k)
                        for k in (
                            "kind",
                            "paper",
                            "pages",
                            "style",
                            "studioId",
                            "studioTitle",
                            "ink",
                            "take",
                            "location",
                            "date",
                            "wish",
                            "usedPoints",
                            "topic",
                            "books",
                            "pens",
                            "sleeve",
                        )
                    },
                    files=files,
                )
            )
        sample = media(u, a["sample"]) if a["sample"] else None
        return dict(
            sample=dict(key=a["sample"], name=sample["filename"]) if sample else None,
            points=ops.points(db, u, ops.loyalty(db)),
            favorites=[
                r[0]
                for r in db.all(
                    "SELECT gid FROM fav JOIN gallery ON id=gid WHERE uid=? AND studio=1",
                    u,
                )
            ],
            devices=db.one(
                "SELECT count(*) FROM login WHERE uid=? AND expires>?", u, clock()
            )[0],
            phone=a["phone"],
            hand=bool(user["hand"]),
            deleting=bool(user["erase"]),
            draft=unpack(a["draft"]),
            orders=orders,
            payment=(
                Studio(db, c).payinfo()
                if any(o["status"] == "pay" for o in orders)
                else {}
            ),
            pickup=c["pickup"],
        )

    async def me(req):
        row = session(req)
        if not row:
            raise web.HTTPUnauthorized(text="Войдите на сайт ещё раз.")
        u = row["uid"]
        token = digest(req.cookies["studio"])
        with db.db:
            desk.device(db, token, u, req.headers.get("User-Agent", ""))
        result = account(u)
        result.update(desk.profile(db, u, token))
        return renew(req, web.json_response(result), row)

    async def file(req):
        if "gallery" in req.match_info:
            row = db.one(
                "SELECT media FROM gallery WHERE studio=1 AND id=?",
                req.match_info["gallery"],
            )
            if not row:
                raise web.HTTPNotFound()
            if "variant" in req.query:
                row = db.one(
                    "SELECT media FROM variants WHERE gid=? AND id=?",
                    req.match_info["gallery"],
                    req.query["variant"],
                )
                if not row:
                    raise web.HTTPNotFound()
            m = unpack(row[0])
            mime = "video/mp4" if m["type"] == "video" else "image/jpeg"
            headers = {}
        else:
            r = owned(uid(req), req.match_info["order"])
            d = unpack(r["details"])
            items = [
                *d["files"],
                d.get("sample"),
                unpack(r["receipt"]) if r["receipt"] else None,
            ]
            j = int(req.match_info["index"])
            if j >= len(items) or not items[j]:
                raise web.HTTPNotFound()
            m = items[j]
            mime = "application/octet-stream"
            from urllib.parse import quote

            headers = {
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(m.get("filename") or "file." + m.get("ext", "bin"), safe="")
            }
        if m.get("upload"):
            row = db.one("SELECT bytes FROM uploads WHERE key=?", m["upload"])
            if not row:
                raise web.HTTPNotFound()
            data = row[0]
        else:
            try:
                data = (await bot.download(m["id"], timeout=35)).getvalue()
            except Exception:
                raise web.HTTPBadGateway(text="Не удалось загрузить файл.") from None
        return web.Response(body=data, headers=headers, content_type=mime)

    async def preview(req):
        key = req.match_info["key"]
        u = uid(req)
        m = media(u, key)
        if m["ext"] not in ("jpg", "jpeg", "png", "pdf"):
            raise web.HTTPNotFound()
        raw = db.one("SELECT bytes FROM uploads WHERE owner=? AND key=?", u, key)[0]
        mime = {"png": "image/png", "pdf": "application/pdf"}.get(
            m["ext"], "image/jpeg"
        )
        return web.Response(
            body=raw,
            content_type=mime,
            headers={
                "Content-Disposition": (
                    "attachment"
                    if m["ext"] == "pdf" and "view" not in req.query
                    else "inline"
                ),
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    async def upload(req):
        guard(req)
        u = uid(req)
        check(
            (req.content_length or 0) <= LIMIT + 65536
            and req.content_type == "multipart/form-data",
            "Выберите файл до 15 МБ.",
        )
        part = await (await req.multipart()).next()
        check(part and part.filename, "Нет файла.")
        async with convert:
            m, raw = await parse_file(part, "website")
        check(uid(req) == u, "Повторите вход.")
        if req.query.get("role") == "source":
            for f in unpack(db.one("SELECT draft FROM account WHERE uid=?", u)[0]).get(
                "files", []
            ):
                row = db.one(
                    "SELECT meta FROM sitefiles JOIN uploads USING(key) WHERE key=? AND owner=?",
                    f.get("key"),
                    u,
                )
                check(
                    not row or unpack(row[0]).get("unique") != m["unique"],
                    "Этот файл уже прикреплён к черновику.",
                )
        check(
            db.one(
                "SELECT coalesce(sum(length(bytes)),0) FROM uploads WHERE owner=?", u
            )[0]
            + len(raw)
            <= 500 * 1024**2,
            "Лимит вложений 500 МБ. Свяжитесь со студией.",
        )
        with db.db:
            db.run("INSERT INTO uploads VALUES(?,?,?)", (m["upload"], u, raw))
            db.run(
                "INSERT INTO sitefiles VALUES(?,?,?)", (m["upload"], pack(m), clock())
            )
        return web.json_response(dict(key=m["upload"], name=m["filename"], n=m["n"]))

    def media(u, key):
        row = db.one(
            "SELECT meta FROM sitefiles JOIN uploads USING(key) WHERE key=? AND owner=?",
            str(key),
            u,
        )
        check(row, "Файл недоступен. Загрузите его ещё раз.")
        return unpack(row[0])

    def num(n, low=1, high=1000):
        check(
            type(n) is int and low <= n <= high,
            f"Нужно целое число от {low} до {high}.",
        )
        return n

    def order(u, p, confirm):
        check(
            not db.user(u)["erase"] and db.setting("paused") != "1",
            "Сейчас нельзя оформить новый заказ.",
        )
        d = {}
        for k, options in [
            ("kind", KINDS),
            ("style", STYLE),
            ("ink", INK),
            ("paper", PAPER),
            ("take", TAKE),
        ]:
            check(str(p.get(k)) in options, "Выберите все параметры.")
            d[k] = p[k]
        for k in ["books", "pens", "sleeve"]:
            d[k] = num(p.get(k), int(k != "sleeve"), 100)
        for k, n in [("topic", 250), ("wish", 500), ("promo", 20)]:
            d[k] = str(p.get(k, "")).strip()
            check(len(d[k]) <= n, "Слишком длинный текст.")
        if d["take"] == "self" and c.get("locations"):
            check(p.get("location") in c["locations"], "Выберите пункт получения.")
            d["location"] = p["location"]
        d["promo"] = d["promo"].upper()
        pct = db.pct(d["promo"])
        voucher = (
            db.one(
                "SELECT amount FROM vouchers WHERE code=? AND oid IS NULL",
                digest(d["promo"]),
            )
            if d["promo"].startswith("GIFT-")
            else None
        )
        check(not d["promo"] or pct or voucher, "Промокод или сертификат недоступен.")
        d["files"] = []
        d["without"] = p.get("without") is True
        if d["without"]:
            check(d["topic"], "Укажите тему.")
            d["pages"] = num(p.get("pages"))
        else:
            files = p.get("files")
            seen = set()
            check(
                isinstance(files, list) and 1 <= len(files) <= 30,
                "Прикрепите от 1 до 30 файлов.",
            )
            for f in files:
                check(isinstance(f, dict), "Выберите файл.")
                m = media(u, f.get("key"))
                check(
                    m["unique"] not in seen, "В заказе повторяется файл. Удалите копию."
                )
                seen.add(m["unique"])
                m["n"] = m["n"] or num(f.get("n"))
                d["files"].append(m)
            d["pages"] = num(sum(x["n"] for x in d["files"]))
        if d["style"] == "std" and p.get("studioId") is not None:
            selection = studio_sample(db, p["studioId"])
            check(
                selection
                and p.get("studioTitle", selection["studioTitle"])
                == selection["studioTitle"],
                "Образец изменился. Вернитесь к оформлению и выберите почерк заново.",
            )
            d.update(selection)
        if d["style"] == "saved":
            check(db.user(u)["hand"], "Почерк ещё не внесён в базу.")
        if d["style"] == "new":
            check(not db.user(u)["hand"], "Ваш почерк уже есть в базе.")
            for old in db.all(
                "SELECT details FROM orders WHERE uid=? AND status!='cancel' AND hand_added=0",
                u,
            ):
                check(
                    unpack(old[0])["style"] != "new",
                    "Внесение почерка уже заказано. Дождитесь подтверждения администратора.",
                )
            if p.get("sample"):
                d["sample"] = media(u, p["sample"])
                check(
                    d["sample"]["ext"] in ("jpg", "jpeg", "png", "pdf"),
                    "Нужен образец JPG, PNG или PDF.",
                )
        try:
            date = datetime.strptime(str(p.get("date")), "%Y-%m-%d").date()
        except ValueError:
            raise ValueError("Выберите дату.") from None
        d["date"] = date.strftime("%d.%m.%Y")
        check(
            date >= now().date() and d["date"] not in blocked(), "Эта дата недоступна."
        )
        check(
            not ops.full(db, d),
            "На эту дату недостаточно свободных мест. Выберите другую дату.",
        )
        b = calculate(d, db.prices(), pct)
        if voucher:
            check(
                b["total"] > voucher[0],
                "Сумма заказа должна быть больше номинала сертификата.",
            )
            d["gift"] = digest(d["promo"])
            d["promo"] = ""
            b["lines"].append(["Сертификат", 1, -voucher[0], -voucher[0]])
            b["total"] -= voucher[0]
        if p.get("usePoints") is True and not pct and not voucher:
            used = min(ops.balance(db, u), b["total"] * ops.loyalty(db)[2] // 100)
            if used > 0:
                d["usedPoints"] = used
                b["lines"].append(["Бонусы", 1, -used, -used])
                b["total"] -= used
        if not confirm:
            return dict(bill=b)
        check(
            b["total"] == p.get("total"),
            "Стоимость изменилась. Проверьте сумму заново.",
        )
        i = db.create(u, d, b)
        if voucher:
            check(
                db.run(
                    "UPDATE vouchers SET oid=? WHERE code=? AND oid IS NULL",
                    (i, d["gift"]),
                ).rowcount,
                "Сертификат уже использован.",
            )
        if d.get("usedPoints"):
            db.run(
                "INSERT INTO rewards VALUES(?,?,?,?)", (u, i, "spent", -d["usedPoints"])
            )
        if (
            ops.loyalty(db)[1]
            and isinstance(p.get("ref"), str)
            and db.one("SELECT count(*) FROM orders WHERE uid=?", u)[0] == 1
        ):
            db.run(
                "INSERT OR IGNORE INTO referrals SELECT ?,uid FROM invites WHERE uid<>? AND code=?",
                (u, u, p["ref"]),
            )
        src = p.get("src") if isinstance(p.get("src"), str) else None
        if src:
            db.run(
                "INSERT INTO attribution SELECT ?,code FROM sources WHERE code=? AND enabled=1",
                (i, src),
            )
        db.run("INSERT INTO submissions VALUES(?,?,?)", (u, p["nonce"], i))
        db.run("UPDATE account SET draft='{}' WHERE uid=?", (u,))
        db.queue(
            admins,
            "Новый заказ с сайта · "
            + ident(db.user(u))
            + "\n"
            + order_text(db.order(i)),
            [[("Открыть", f"a:order:{i}")]],
            owner=u,
        )
        db.queue(
            u, f"Заказ CS-{i:06} создан. Итог {b['total']} ₽. Прикрепите чек на сайте."
        )
        return dict(id=i)

    async def combine(u, p, req):
        from pdf_tools import assemble
        from safeguards import scan

        files = p.get("files")
        check(isinstance(files, list) and 1 <= len(files) <= 30, "Выберите документы.")
        async with convert:
            items = []
            total = 0
            for doc in files:
                check(
                    isinstance(doc, dict) and media(u, doc.get("key"))["ext"] == "pdf",
                    "Выберите PDF.",
                )
                key = doc["key"]
                total += db.one(
                    "SELECT length(bytes) FROM uploads WHERE owner=? AND key=?", u, key
                )[0]
                check(total <= 32 * 1024**2, "Общий размер исходников ограничен 32 МБ.")
                items.append(
                    (
                        db.one(
                            "SELECT bytes FROM uploads WHERE owner=? AND key=?", u, key
                        )[0],
                        doc.get("range", ""),
                    )
                )
            n, raw = await asyncio.to_thread(assemble, items)
            await scan(raw)
            check(uid(req) == u, "Войдите заново.")
            check(
                db.one(
                    "SELECT coalesce(sum(length(bytes)),0) FROM uploads WHERE owner=?",
                    u,
                )[0]
                + len(raw)
                <= 500 * 1024**2,
                "Недостаточно места.",
            )
            k = secrets.token_hex(24)
            m = dict(
                id=k,
                upload=k,
                ext="pdf",
                type="document",
                filename="Страницы.pdf",
                n=n,
                unique=hashlib.sha256(raw).hexdigest(),
                method="PDF",
            )
            with db.db:
                db.run("INSERT INTO uploads VALUES(?,?,?)", (k, u, raw))
                db.run("INSERT INTO sitefiles VALUES(?,?,?)", (k, pack(m), clock()))
            return web.json_response(dict(key=k, name=m["filename"], n=n))

    async def action(req):
        u = uid(req)
        p = await body(req)
        check(u == uid(req), "Войдите заново.")
        act = req.match_info["act"]
        if act == "push":
            with db.db:
                notifications.register(db, u, digest(req.cookies["studio"]), p)
            return web.json_response({})
        if act == "pdf":
            return await combine(u, p, req)
        with db.db:
            extra = desk.actions(db, u, admins, act, p, media, owned)
            if extra is not None:
                return extra
            if act == "favorite":
                gid = p.get("id")
                check(studio_sample(db, gid) is not None, "Образец недоступен.")
                if p.get("add") is True:
                    db.run("INSERT OR IGNORE INTO fav VALUES(?,?)", (u, gid))
                else:
                    db.run("DELETE FROM fav WHERE uid=? AND gid=?", (u, gid))
                return web.json_response({"ok": True})
            if act == "devices":
                db.run(
                    "DELETE FROM login WHERE uid=? AND token<>?",
                    (u, digest(req.cookies["studio"])),
                )
                return web.json_response({"ok": True})
            if act == "logout":
                db.run(
                    "DELETE FROM login WHERE token=?", (digest(req.cookies["studio"]),)
                )
                res = web.json_response({})
                res.del_cookie("studio")
                return res
            if act == "sample":
                key = p.get("key")
                if key is not None:
                    check(
                        isinstance(key, str)
                        and media(u, key)["ext"] in ("jpg", "jpeg", "png", "pdf"),
                        "Прикрепите JPG, PNG или PDF.",
                    )
                old = db.one("SELECT draft,sample FROM account WHERE uid=?", u)
                draft = unpack(old[0])
                if old[1] and draft.get("sample") == old[1]:
                    draft.pop("sample", None)
                    draft.pop("sampleName", None)
                db.run(
                    "UPDATE account SET sample=?,draft=? WHERE uid=?",
                    (key, pack(draft), u),
                )
                return web.json_response({"ok": True})
            if act == "draft":
                check(
                    isinstance(p.get("files"), list)
                    and len(p["files"]) <= 30
                    and all(
                        isinstance(f, dict) and isinstance(f.get("key"), str)
                        for f in p["files"]
                    ),
                    "Проверьте материалы.",
                )
                check(
                    type(p.get("nonce")) is str
                    and re.fullmatch("[a-zA-Z0-9-]{12,64}", p["nonce"]),
                    "Обновите страницу.",
                )
                check(
                    not db.one(
                        "SELECT 1 FROM submissions WHERE uid=? AND nonce=?",
                        u,
                        p["nonce"],
                    ),
                    "Заказ уже оформлен.",
                )

                db.run("UPDATE account SET draft=? WHERE uid=?", (pack(p), u))
            elif act in ("quote", "order"):
                if act == "order":
                    check(
                        re.fullmatch("[a-zA-Z0-9-]{12,64}", str(p.get("nonce", ""))),
                        "Обновите страницу.",
                    )
                    prior = db.one(
                        "SELECT oid FROM submissions WHERE uid=? AND nonce=?",
                        u,
                        p["nonce"],
                    )
                    if prior:
                        return web.json_response(dict(id=prior[0]))
                return web.json_response(order(u, p, act == "order"))
            elif act == "delete":
                if db.active(u):
                    db.run("UPDATE users SET erase=1,news=0 WHERE uid=?", (u,))
                    db.queue(
                        admins,
                        "Удаление после завершения заказов · " + ident(db.user(u)),
                        owner=u,
                    )
                    return web.json_response({"delayed": True})
                db.erase(u)
            else:
                r = owned(u, num(p.get("id"), 1, 2147483647))
                i = r["id"]
                if act == "review":
                    check(r["status"] == "done" and not r["stars"], "Отзыв недоступен.")
                    stars = num(p.get("stars"), 1, 5)
                    review = str(p.get("text", ""))[:500]
                    db.run(
                        "UPDATE orders SET stars=?,review=? WHERE id=?",
                        (stars, review, i),
                    )
                    if p.get("consent") is True and review:
                        db.run(
                            "INSERT OR REPLACE INTO public_reviews VALUES(?,?,0)",
                            (i, u),
                        )
                    db.queue(admins, f"Отзыв №{i} · {stars}/5\n{review}", owner=u)
                elif act == "receipt":
                    m = media(u, p.get("key"))
                    check(
                        m["ext"] in ("pdf", "jpg", "jpeg", "png"),
                        "Чек нужен в PDF, JPG или PNG.",
                    )
                    check(
                        db.change(i, "pay", "check", num(p.get("attempt"), 0), m),
                        "Этот чек уже обработан. Обновите заказы.",
                    )
                    r = db.order(i)
                    db.queue(
                        admins,
                        "Чек с сайта · " + ident(db.user(u)) + "\n" + order_text(r),
                        [[("Открыть", f"a:order:{i}")]],
                        owner=u,
                    )
                    for x in data_files(r):
                        db.queue(admins, owner=u, **x)
                    db.queue(u, f"Чек по заказу №{i} получен. Ждите проверки.")
                elif act == "cancel":
                    check(
                        db.change(i, "pay", "cancel", num(p.get("attempt"), 0)),
                        "Статус изменился.",
                    )
                    db.queue(admins, f"Заказ №{i} отменён клиентом.", owner=u)
                else:
                    raise web.HTTPNotFound()
        if act == "delete" or (
            act == "cancel" and db.user(u)["erase"] and not db.active(u)
        ):
            if db.user(u):
                with db.db:
                    db.erase(u)
            db.backup(purge=u)
        return web.json_response({})

    async def attachment(req):
        r = db.one(
            "SELECT media FROM messages WHERE mid=? AND uid=?",
            int(req.match_info["mid"]),
            uid(req),
        )
        if not r or not r[0]:
            raise web.HTTPNotFound()
        m = unpack(r[0])
        if m.get("upload"):
            row = db.one(
                "SELECT bytes FROM uploads WHERE key=? AND owner=?",
                m["upload"],
                uid(req),
            )
            if not row:
                raise web.HTTPNotFound()
            data = row[0]
        else:
            data = (await bot.download(m["id"], timeout=30)).getvalue()
        return web.Response(
            body=data, content_type="image/png" if m["ext"] == "png" else "image/jpeg"
        )

    async def shared(req):
        row = db.one(
            "SELECT status FROM shares JOIN orders ON oid=id WHERE code=? AND expiry>unixepoch()",
            req.match_info["code"],
        )
        if not row:
            raise web.HTTPNotFound()
        return web.json_response(dict(status=STATUS[row[0]]))

    app.router.add_get(r"/site/thread/{mid:[0-9]{1,16}}", attachment)
    app.router.add_get(r"/site/status/{code:[a-zA-Z0-9_-]{32}}", shared)

    async def ticket(req):
        u = uid(req)
        oid = int(req.match_info["oid"])
        o = owned(u, oid)
        check(o["status"] == "ready", "Заказ пока не готов к выдаче.")
        with db.db:
            db.run(
                "INSERT OR IGNORE INTO tickets VALUES(?,?)",
                (oid, secrets.token_urlsafe(24)),
            )
            token = db.one("SELECT token FROM tickets WHERE oid=?", oid)[0]
        return web.Response(
            body=ops.png(f"https://t.me/{c['bot_name']}?start=pickup_{token}"),
            content_type="image/png",
        )

    async def metric(req):
        p = await body(req)
        event = p.get("event")
        check(event in ("visit", "calc", "order", "gallery"), "Проверьте событие.")
        with db.db:
            db.run(
                "INSERT INTO counts VALUES(?,?,1) ON CONFLICT(day,event) DO UPDATE SET qty=qty+1",
                (stamp()[:10], event),
            )
            if event == "visit" and isinstance(p.get("src"), str):
                db.run(
                    "UPDATE sources SET visits=visits+1 WHERE code=? AND enabled=1",
                    (p["src"][:32],),
                )
        return web.json_response({})

    app.router.add_get(r"/site/ticket/{oid:[0-9]{1,16}}", ticket)
    app.router.add_post("/site/metric", metric)
    app.router.add_get("/site/config", public)
    app.router.add_get("/site/me", me)
    app.router.add_get(r"/site/preview/{key:[a-f0-9]+}", preview)
    app.router.add_get(r"/site/gallery/{gallery:\d+}", file)
    app.router.add_get(r"/site/file/{order:\d+}/{index:\d+}", file)
    app.router.add_post("/site/auth/{mode:code|verify}", auth)
    app.router.add_post("/site/upload", upload)
    app.router.add_post("/site/{act}", action)
