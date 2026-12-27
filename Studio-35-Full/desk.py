"""Private correspondence and optional order proofing."""

import os, re, secrets, time
from datetime import timedelta
from storage import stamp, now, pack, unpack
from aiohttp import web

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages(mid INTEGER PRIMARY KEY AUTOINCREMENT,oid INTEGER,uid INTEGER REFERENCES users ON DELETE CASCADE,
 sent TEXT,side TEXT,body TEXT,media TEXT,kind TEXT,decision TEXT,seen INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS threads ON messages(oid,mid);
CREATE TABLE IF NOT EXISTS card(uid INTEGER PRIMARY KEY REFERENCES users ON DELETE CASCADE, name TEXT DEFAULT '', template TEXT,avatar TEXT);
CREATE TABLE IF NOT EXISTS devices(uid INTEGER REFERENCES users ON DELETE CASCADE, token TEXT PRIMARY KEY REFERENCES login(token) ON DELETE CASCADE, code TEXT UNIQUE,label TEXT, since TEXT);
CREATE TABLE IF NOT EXISTS public_reviews(oid INTEGER PRIMARY KEY, uid INTEGER REFERENCES users ON DELETE CASCADE, visible INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS shares(uid INTEGER REFERENCES users ON DELETE CASCADE,oid INTEGER PRIMARY KEY, code TEXT UNIQUE, expiry INTEGER);
CREATE TABLE IF NOT EXISTS waiting(uid INTEGER REFERENCES users ON DELETE CASCADE,day TEXT,n INTEGER,PRIMARY KEY(uid,day));
CREATE TABLE IF NOT EXISTS private_notes(oid INTEGER,uid INTEGER REFERENCES users ON DELETE CASCADE,author INTEGER,ts TEXT,body TEXT);
CREATE TABLE IF NOT EXISTS promo_rules(code TEXT PRIMARY KEY,until_day TEXT,lim INTEGER);
CREATE TABLE IF NOT EXISTS variants(id INTEGER PRIMARY KEY AUTOINCREMENT,gid INTEGER REFERENCES gallery(id) ON DELETE CASCADE,label TEXT,media TEXT);
CREATE TABLE IF NOT EXISTS samples35(uid INTEGER REFERENCES users ON DELETE CASCADE,k TEXT PRIMARY KEY,label TEXT);
CREATE TABLE IF NOT EXISTS qa35(oid INTEGER PRIMARY KEY,urgent INTEGER DEFAULT 0,quality TEXT DEFAULT 'open',defects INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS vouchers(code TEXT PRIMARY KEY,amount INTEGER,oid INTEGER UNIQUE);
CREATE TRIGGER IF NOT EXISTS cancel35 AFTER UPDATE OF status ON orders WHEN NEW.status='cancel' BEGIN UPDATE vouchers SET oid=NULL WHERE oid=NEW.id; END;
CREATE TABLE IF NOT EXISTS browserpush(uid INTEGER REFERENCES users ON DELETE CASCADE, token TEXT PRIMARY KEY REFERENCES login(token) ON DELETE CASCADE, endpoint TEXT UNIQUE, sub TEXT,pending INTEGER);
CREATE TRIGGER IF NOT EXISTS statuspush AFTER UPDATE OF status ON orders WHEN NEW.status<>OLD.status BEGIN UPDATE browserpush SET pending=1 WHERE uid=NEW.uid; END;
CREATE TRIGGER IF NOT EXISTS msgpush AFTER INSERT ON messages WHEN NEW.side='staff' BEGIN UPDATE browserpush SET pending=1 WHERE uid=NEW.uid; END;
CREATE TABLE IF NOT EXISTS events35(k TEXT PRIMARY KEY);
"""


def safe(condition, msg="Проверьте данные."):
    if not condition:
        raise ValueError(msg)


def device(db, token, uid, agent):
    label = next(
        (
            x
            for x in ["iPhone", "iPad", "Android", "Macintosh", "Windows", "Linux"]
            if x in agent
        ),
        "Браузер",
    )
    db.run(
        "INSERT OR IGNORE INTO devices VALUES(?,?,?,?,?)",
        (uid, token, secrets.token_urlsafe(15), label, stamp()),
    )


def profile(db, u, token):
    r = db.one("SELECT * FROM card WHERE uid=?", u)
    return dict(
        pushOn=bool(db.one("SELECT 1 FROM browserpush WHERE token=?", token)),
        samples=[
            dict(key=k, label=l)
            for k, l in db.all("SELECT k,label FROM samples35 WHERE uid=?", u)
        ],
        name=r["name"] if r else "",
        avatar=r["avatar"] if r else None,
        template=unpack(r["template"]) if r and r["template"] else None,
        sessions=[
            dict(code=k, label=l, since=t, current=bool(cur))
            for k, l, t, cur in db.all(
                "SELECT code,label,since,devices.token=? FROM devices JOIN login USING(token) WHERE devices.uid=? AND expires>unixepoch()",
                token,
                u,
            )
        ],
    )


def limits(db, code):
    rule = db.one("SELECT * FROM promo_rules WHERE code=?", code)
    if not rule:
        return True
    if rule["until_day"] < stamp()[:10]:
        return False
    return (
        db.one(
            "SELECT count(*) FROM orders WHERE status!='cancel' AND details IS NOT NULL AND json_extract(details,'$.promo')=?",
            code,
        )[0]
        < rule["lim"]
    )


def proof(db, i):
    return db.one(
        "SELECT mid,decision FROM messages WHERE oid=? AND kind='proof' ORDER BY mid DESC LIMIT 1",
        i,
    )


def thread(db, i):
    return [
        dict(
            id=r["mid"],
            ts=r["sent"],
            side=r["side"],
            body=r["body"],
            kind=r["kind"],
            decision=r["decision"],
            seen=bool(r["seen"]),
            image=("/site/thread/" + str(r["mid"])) if r["media"] else None,
        )
        for r in reversed(
            db.all(
                """SELECT * FROM messages WHERE oid=? AND (mid IN (SELECT mid FROM messages WHERE oid=? ORDER BY mid DESC LIMIT 60) OR (kind='proof' AND decision IS NULL)) ORDER BY mid DESC""",
                i,
                i,
            )
        )
    ]


def append(db, o, side, body, media=None, kind="chat"):
    return db.run(
        "INSERT INTO messages(oid,uid,sent,side,body,media,kind) VALUES(?,?,?,?,?,?,?)",
        (o["id"], o["uid"], stamp(), side, body, pack(media) if media else None, kind),
    ).lastrowid


def staff(s, cmd, i):
    db = s.db
    o = db.order(i)
    if not o or not o["uid"]:
        return s.panel("Заказ недоступен.")
    if cmd in ("urgent", "rejectwork", "qc") and o["status"] in ("work", "paid"):
        db.run("INSERT OR IGNORE INTO qa35(oid) VALUES(?)", (i,))
        if cmd == "urgent":
            db.run("UPDATE qa35 SET urgent=1-urgent WHERE oid=?", (i,))
        if cmd == "rejectwork":
            db.run("UPDATE qa35 SET defects=defects+1,quality='redo' WHERE oid=?", (i,))
        if cmd == "qc":
            db.run("UPDATE qa35 SET quality='ok' WHERE oid=?", (i,))
        from ops import audit

        audit(db, s.u, cmd, i)
        return s.admin_order(o)
    if cmd == "history":
        db.run("UPDATE messages SET seen=1 WHERE side='client' AND oid=?", (i,))
        for r in reversed(
            db.all("SELECT * FROM messages WHERE oid=? ORDER BY mid DESC LIMIT 8", i)
        ):
            s.say(
                f"{r['sent']} · "
                + ("Студия" if r["side"] == "staff" else "Клиент")
                + "\n"
                + r["body"],
                media=unpack(r["media"]) if r["media"] else None,
            )
        return s.admin_order(o)
    if cmd == "publish":
        db.run("UPDATE public_reviews SET visible=1-visible WHERE oid=?", (i,))
        return s.admin_order(o)
    if cmd == "proof" and o["status"] != "work":
        return s.admin_order(o)
    s.s.update(input=cmd, desk_id=i)
    return s.screen(
        "ainput",
        {
            "note": "Внутренний комментарий до 500 знаков.",
            "reply": "Пришлите текст или фотографию с подписью.",
            "proof": "Загрузите фото первой страницы для согласования.",
            "finalpic": "Загрузите фото готовой работы.",
        }[cmd],
        [[("Назад", f"a:order:{i}")]],
    )


def staff_input(s, k, t, m):
    db = s.db
    i = s.s["desk_id"]
    o = db.order(i)
    if not o or not o["uid"] or (k == "proof" and o["status"] != "work"):
        return s.panel("Проверьте статус заказа.")
    if k == "note":
        if not t or len(t) > 500:
            return staff(s, k, i)
        db.run(
            "INSERT INTO private_notes VALUES(?,?,?,?,?)",
            (i, o["uid"], s.u, stamp(), t),
        )
    else:
        if (
            (k in ("proof", "finalpic") and not m)
            or (m and (m.get("error") or m["type"] != "photo"))
            or not (t or m)
            or len(t) > 750
        ):
            return staff(s, k, i)
        if k == "proof":
            db.run(
                "UPDATE messages SET decision='old' WHERE oid=? AND kind='proof' AND decision IS NULL",
                (i,),
            )
        body = t or {
            "proof": "Согласуйте первую страницу",
            "finalpic": "Готовая работа",
        }.get(k, "Фото от студии")
        mid = append(db, o, "staff", body, m, k)
        rows = (
            [
                [
                    ("Одобрить страницу", f"proofOK:{i}:{mid}"),
                    ("Нужны правки", f"proofEdit:{i}:{mid}"),
                ]
            ]
            if k == "proof"
            else []
        )
        if s.c.get("url"):
            rows.append([("Открыть профиль", "webapp:" + s.c["url"] + "/?profile=1")])
        db.queue(
            o["uid"],
            f"Заказ №{i} · {body}\nОткройте заказ в личном кабинете сайта.",
            buttons=rows,
            media=m,
        )
    return s.admin_order(o)


def buttons(db, o):
    i = o["id"]
    rows = [
        [("Диалог", f"a:history:{i}"), ("Ответить", f"a:reply:{i}")],
        [("Заметка", f"a:note:{i}")],
    ]
    if o["status"] in ("work", "paid"):
        urgent = db.one("SELECT urgent FROM qa35 WHERE oid=?", i)
        rows.append(
            [
                (
                    "Обычная очередь" if urgent and urgent[0] else "Пометить срочным",
                    f"a:urgent:{i}",
                )
            ]
        )
    if o["status"] == "work":
        rows.append(
            [
                ("Брак · переделать", f"a:rejectwork:{i}"),
                ("Качество проверено", f"a:qc:{i}"),
            ]
        )
    if o["status"] == "work":
        rows.append(
            [
                ("Согласовать страницу", f"a:proof:{i}"),
                ("Фото результата", f"a:finalpic:{i}"),
            ]
        )
    r = db.one("SELECT visible FROM public_reviews WHERE oid=?", i)
    if r:
        rows.append(
            [("Скрыть отзыв" if r[0] else "Опубликовать отзыв", f"a:publish:{i}")]
        )
    return rows


def actions(db, u, admins, act, p, media, owned):
    if act == "revoke":
        db.run(
            "DELETE FROM login WHERE uid=? AND token IN (SELECT token FROM devices WHERE uid=? AND code=?)",
            (u, u, str(p.get("code"))),
        )
    elif act == "library":
        key = p.get("key")
        safe(
            isinstance(key, str)
            and media(u, key)["ext"] in ("jpg", "jpeg", "png", "pdf")
        )
        if p.get("remove"):
            db.run("DELETE FROM samples35 WHERE uid=? AND k=?", (u, key))
        else:
            label = " ".join(str(p.get("label", "")).split())
            safe(1 <= len(label) <= 40, "Введите название до 40 знаков.")
            safe(
                db.one("SELECT count(*) FROM samples35 WHERE uid=? AND k<>?", u, key)[0]
                < 8,
                "В коллекции может быть до восьми образцов.",
            )
            db.run("INSERT OR REPLACE INTO samples35 VALUES(?,?,?)", (u, key, label))
    elif act == "card":
        db.run("INSERT OR IGNORE INTO card(uid) VALUES(?)", (u,))
        if "name" in p:
            name = " ".join(str(p["name"]).split())
            safe(len(name) <= 35)
            db.run("UPDATE card SET name=? WHERE uid=?", (name, u))
        if "avatar" in p:
            key = p["avatar"]
            safe(not key or media(u, key)["ext"] in ("jpg", "jpeg", "png"))
            db.run("UPDATE card SET avatar=? WHERE uid=?", (key or None, u))
        if "template" in p:
            d = p["template"]
            safe(isinstance(d, dict))
            values = {
                k: v
                for k, v in d.items()
                if k
                in (
                    "kind",
                    "paper",
                    "ink",
                    "style",
                    "studioId",
                    "studioTitle",
                    "books",
                    "sleeve",
                    "pens",
                    "take",
                    "margin35",
                    "size35",
                    "heading35",
                )
                and type(v) in (str, int)
            }
            db.run("UPDATE card SET template=? WHERE uid=?", (pack(values), u))
    elif act == "wait":
        day = str(p.get("day"))
        safe(
            re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", day)
            and type(p.get("n")) is int
            and 1 <= p["n"] <= 2000
        )
        safe(db.one("SELECT count(*) FROM waiting WHERE uid=?", u)[0] < 14)
        db.run("INSERT OR REPLACE INTO waiting VALUES(?,?,?)", (u, day, p["n"]))
    elif act in ("message", "decision", "seen", "share", "unshare", "unpublish"):
        i = p.get("id")
        safe(type(i) is int and 0 < i < 2147483648)
        o = owned(u, i)
        if act == "unpublish":
            db.run("DELETE FROM public_reviews WHERE oid=?", (i,))
        elif act == "seen":
            db.run("UPDATE messages SET seen=1 WHERE oid=? AND side='staff'", (i,))
        elif act == "share":
            key = secrets.token_urlsafe(24)
            db.run(
                "INSERT OR REPLACE INTO shares VALUES(?,?,?,?)",
                (u, i, key, int(time.time()) + 86400),
            )
            return web.json_response({"code": key})
        elif act == "unshare":
            db.run("DELETE FROM shares WHERE oid=?", (i,))
        else:
            body = str(p.get("body", "")).strip()
            safe(len(body) <= 750, "Не более 750 знаков.")
            image = None
            if act == "decision":
                decision = p.get("decision")
                safe(decision in ("ok", "change") and o["status"] == "work")
                safe(decision == "ok" or body, "Опишите необходимые изменения.")
                safe(
                    db.run(
                        "UPDATE messages SET decision=? WHERE mid=? AND oid=? AND kind='proof' AND decision IS NULL",
                        (decision, p.get("mid"), i),
                    ).rowcount,
                    "Страница уже согласована или заменена.",
                )
                body = (
                    "Страница одобрена. " if decision == "ok" else "Нужны изменения. "
                ) + body
            else:
                safe(
                    db.one(
                        "SELECT count(*) FROM messages WHERE uid=? AND side='client' AND sent=?",
                        u,
                        stamp(),
                    )[0]
                    < 8,
                    "Подождите минуту.",
                )
                if p.get("key"):
                    image = media(u, p["key"])
                    safe(image["ext"] in ("jpg", "jpeg", "png"))
                safe(body or image, "Напишите сообщение.")
            append(db, o, "client", body or "Фото", image)
            db.queue(
                admins,
                f"Заказ №{i} · {body or 'Фото'}",
                [[("Ответить", f"a:reply:{i}"), ("Диалог", f"a:history:{i}")]],
                media=image,
                owner=u,
            )
    else:
        return None
    return web.json_response({"ok": True})


def routine(db, c):
    import ops

    with db.db:
        db.run("DELETE FROM shares WHERE expiry<unixepoch()")
        raw = os.getenv("RESERVE_HOURS") or "0"
        ttl = int(raw) if re.fullmatch(r"[0-9]{1,4}", raw) else 0
        if ttl > 0:
            cutoff = (now() - timedelta(hours=ttl)).strftime("%Y-%m-%d %H:%M")
            for i, u, a in db.all(
                "SELECT id,uid,attempt FROM orders WHERE status='pay' AND attempt=0 AND created<?",
                cutoff,
            ):
                if db.change(i, "pay", "cancel", a):
                    ops.transition(db, 0, i, "cancel")
                    db.queue(
                        u,
                        f"Заказ №{i} · бронь истекла. Если вы уже оплатили, свяжитесь со студией.",
                    )
        cap = int(db.setting("capacity", "0"))
        busy = ops.load(db)
        for u, day, n in db.all("SELECT * FROM waiting"):
            if day[6:] + day[3:5] + day[:2] < now().strftime("%Y%m%d"):
                pass
            elif day in db.setting("blocked").split() or (
                cap and busy.get(day, 0) + n > cap
            ):
                continue
            else:
                db.queue(
                    u,
                    "Появилось место на "
                    + day
                    + ". Откройте оформление заказа. Бронь пока не создана.",
                )
            db.run("DELETE FROM waiting WHERE uid=? AND day=?", (u, day))
        for i, details in db.all(
            "SELECT id,details FROM orders WHERE status IN ('paid','work')"
        ):
            d = unpack(details).get("date", "")
            if (
                re.fullmatch(r"\d\d\.\d\d\.\d{4}", d)
                and d[6:] + d[3:5] + d[:2] <= now().strftime("%Y%m%d")
                and db.run(
                    "INSERT OR IGNORE INTO events35 VALUES(?)", (f"due{i}{d}",)
                ).rowcount
            ):
                db.queue(
                    c["admins"],
                    f"Проверьте срок заказа №{i} · {d}",
                    [[("Открыть", f"a:order:{i}")]],
                )
