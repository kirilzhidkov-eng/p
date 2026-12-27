"""Private Telegram operations. No administrative HTTP endpoints."""

import io
import os
import re
import secrets
import csv
import time
import segno
from aiogram.types import BufferedInputFile
from storage import now, stamp, unpack, STATUS
from studio import Studio

HELP = """Управление студией · команды в личном чате
/loyalty 0 0 0 — возврат %, бонус пригласившему, лимит списания %
/tag 2 Аккуратный — категория образца
/report — деньги и очередь
/export — таблица заказов CSV
/board — сроки и загрузка
/cap 120 — лимит сторон в день, 0 отключает
/task 42 123456 A1 — заказ, Telegram ID оператора, станок
/progress 42 15 — выполнено сторон
/stock — остатки
/stock pen 80 10 — остаток и минимум (book, sheet, pen, sleeve)
/expense 350 бумага 42 — расход в ₽, номер заказа необязателен
/ad cafe01 1500 — QR и бюджет в ₽
/stopad cafe01 — отключить источник
/ads — статистика за всё время
/journal — последние действия
/health — база и очередь уведомлений
/job 42 — QR карточки производства
/shift — мои задания
/in — начать смену
/out — закончить смену
/hours — отработанные часы
/service A1 замена ручки — журнал обслуживания
/machines — последние записи обслуживания
/find 42 — карточка заказа
/month — отчёт за текущий месяц
Значения в примерах не применяются автоматически."""


def png(url):
    buf = io.BytesIO()
    segno.make_qr(url, error="m").save(buf, kind="png", scale=8)
    return buf.getvalue()


def units(d):
    return int(d["pages"]) * (1 if d["paper"] == "a4" else 2)


def load(db):
    result = {}
    for r in db.all(
        "SELECT details FROM orders WHERE status IN ('pay','check','paid','work') AND details IS NOT NULL"
    ):
        d = unpack(r[0])
        if d.get("date") and d.get("pages"):
            result[d["date"]] = result.get(d["date"], 0) + units(d)
    return result


def full(db, d):
    cap = int(db.setting("capacity", "0"))
    return (
        cap
        and d.get("date")
        and re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", d["date"])
        and load(db).get(d["date"], 0) + units(d) > cap
    )


def audit(db, actor, event, oid=0):
    db.run("INSERT INTO history VALUES(?,?,?,?)", (stamp(), actor, event, oid))


def transition(db, actor, oid, dest):
    audit(db, actor, dest, oid)
    if dest == "done":
        earn(db, oid)
    if dest in ("done", "cancel"):
        db.run("DELETE FROM tickets WHERE oid=?", (oid,))
    if dest != "work":
        return
    d = unpack(db.order(oid)["details"])
    items = {"pen": d.get("pens", 1), "sleeve": int(d.get("sleeve", 0))}
    if d["paper"] == "a4":
        items["sheet"] = (d["pages"] + 1) // 2
    else:
        items["book"] = d.get("books", 1)
    for k, n in items.items():
        if (
            n
            and db.one("SELECT 1 FROM stock WHERE item=?", k)
            and db.run(
                "INSERT OR IGNORE INTO usage VALUES(?,?,?)", (oid, k, n)
            ).rowcount
        ):
            db.run("UPDATE stock SET qty=qty-? WHERE item=?", (n, k))


def report(db, day=""):
    pattern = day + "%"
    count, total = db.one(
        "SELECT count(*),coalesce(sum(total),0) FROM orders WHERE paid_at LIKE ?",
        pattern,
    )
    spending = db.one(
        "SELECT coalesce(sum(amount),0) FROM expenses WHERE ts LIKE ?", pattern
    )[0]
    lines = [
        day or "За всё время",
        f"Подтверждено оплат · {count} на {total} ₽",
        f"Внесённые расходы · {spending} ₽",
        f"Разница без поправки на возвраты · {total-spending} ₽",
        "Средний платёж · " + str(round(total / count) if count else 0) + " ₽",
        "Сейчас",
    ]
    lines += [
        f"{STATUS[s]} · {n}"
        for s, n in db.all("SELECT status,count(*) FROM orders GROUP BY status")
    ]
    lines += [
        f"Докупить · {k}, остаток {q}"
        for k, q in db.all("SELECT item,qty FROM stock WHERE qty<=minimum")
    ]
    return "\n".join(lines)


def daily(db, c):
    date = stamp()[:10]
    if (
        os.getenv("DAILY_REPORT", "1") == "1"
        and now().hour >= 21
        and db.setting("lastReport") != date
    ):
        with db.db:
            db.queue(c["admins"], report(db, date))
            db.run("INSERT OR REPLACE INTO settings VALUES('lastReport',?)", (date,))


def role(c, u):
    if u in c.get("admins", (c["admin"],)):
        return "admin"
    for name in ("operator", "marketing"):
        if str(u) in os.getenv(name.upper() + "_IDS", "").replace(" ", "").split(","):
            return name
    return ""


def ads(db):
    lines = []
    for code, cost, visits, on in db.all(
        "SELECT * FROM sources ORDER BY rowid DESC LIMIT 25"
    ):
        n, paid, total = db.one(
            """SELECT count(*),count(paid_at),coalesce(sum(CASE WHEN paid_at IS NOT NULL THEN total ELSE 0 END),0)
             FROM attribution JOIN orders ON oid=id WHERE code=?""",
            code,
        )
        lines.append(
            f"{code} {'✓' if on else '×'} · {visits} открытий, {n} заказов, {paid} оплат на {total} ₽, бюджет {cost} ₽"
        )
    lines += [
        f"{k} · {q}"
        for k, q in db.all("SELECT event,sum(qty) FROM counts GROUP BY event")
    ]
    return "\n".join(lines) or "Пока нет данных"


def num(x):
    if not re.fullmatch("[0-9]{1,16}", x):
        raise ValueError()
    return int(x)


async def command(db, c, msg):
    u = msg.from_user.id
    words = (msg.text or "").split()
    if not words:
        return False
    cmd, *a = words
    if cmd == "/start" and a and a[0].startswith(("pickup_", "job_")):
        cmd = "/" + a[0].split("_")[0]
        a = [a[0].split("_", 1)[1]]
    if cmd not in {x.split()[0] for x in HELP.splitlines() if x.startswith("/")} | {
        "/ops",
        "/pickup",
    }:
        return False
    access = role(c, u)
    allowed = {
        "marketing": {"/ad", "/ads", "/stopad"},
        "operator": {"/shift", "/progress"},
    }
    for permissions in allowed.values():
        permissions.update(("/in", "/out", "/hours"))
    allowed["operator"].update(("/service", "/machines"))
    if not access or (access != "admin" and cmd not in allowed[access] | {"/ops"}):
        await msg.answer("Команда доступна только уполномоченному сотруднику.")
        return True
    try:
        text = HELP
        if cmd == "/loyalty" and u != c["admin"]:
            await msg.answer("Только основной администратор.")
            return True
        if cmd == "/ops" and access != "admin":
            text = "\n".join(
                x for x in HELP.splitlines() if x.split()[0] in allowed[access]
            )
        if cmd == "/find":
            from chat import keyboard

            oid = num(a[0])
            o = db.order(oid)
            if not o or not o["uid"]:
                raise ValueError()
            await msg.answer(
                f"№{oid} · {STATUS[o['status']]}",
                reply_markup=keyboard([[("Открыть", f"a:order:{oid}")]]),
            )
            return True
        elif cmd == "/month":
            text = report(db, stamp()[:7])
        elif cmd == "/hours":
            text = "Часы за всё время, включая текущую смену\n" + "\n".join(
                f"{staff} · {seconds/3600:.2f} ч"
                for staff, seconds in db.all(
                    "SELECT staff,sum(coalesce(ended,unixepoch())-started) FROM shifts WHERE staff=? OR ? GROUP BY staff",
                    u,
                    access == "admin",
                )
            )
        elif cmd in ("/in", "/out"):
            with db.db:
                if cmd == "/in":
                    changed = db.run(
                        "INSERT OR IGNORE INTO shifts VALUES(?,?,NULL)",
                        (u, int(time.time())),
                    ).rowcount
                    text = "Смена начата" if changed else "Смена уже открыта"
                else:
                    changed = db.run(
                        "UPDATE shifts SET ended=? WHERE staff=? AND ended IS NULL",
                        (int(time.time()), u),
                    ).rowcount
                    text = "Смена завершена" if changed else "Нет открытой смены"
                if changed:
                    audit(db, u, cmd)
        elif cmd == "/service":
            if len(a) < 2:
                raise ValueError()
            with db.db:
                db.run(
                    "INSERT INTO maintenance VALUES(?,?,?,?)",
                    (stamp(), u, a[0][:20], " ".join(a[1:])[:160]),
                )
                audit(db, u, cmd)
            text = "Запись сохранена"
        elif cmd == "/machines":
            text = "\n".join(
                f"{t} · {machine} · {note}"
                for t, machine, note in db.all(
                    "SELECT ts,machine,note FROM maintenance ORDER BY rowid DESC LIMIT 18"
                )
            )
        elif cmd == "/pickup":
            r = db.one(
                "SELECT oid FROM tickets JOIN orders ON id=oid WHERE token=? AND status='ready'",
                a[0],
            )
            if not r:
                text = "Талон недействителен или заказ уже выдан."
            else:
                from chat import keyboard

                o = db.order(r[0])
                await msg.answer(
                    f"Заказ №{o['id']} · {o['total']} ₽. Сверьте заказ и подтвердите передачу клиенту.",
                    reply_markup=keyboard(
                        [
                            [
                                (
                                    "Подтвердить выдачу",
                                    f"move:{o['id']}:ready:done:{o['attempt']}",
                                )
                            ]
                        ]
                    ),
                )
                return True
        elif cmd == "/job":
            from chat import keyboard

            oid = num(a[0])
            if not db.order(oid):
                raise ValueError()
            if words[0] == "/start":
                await msg.answer(
                    f"Производство · №{oid}",
                    reply_markup=keyboard(
                        [[("Заказ", f"a:order:{oid}"), ("Материалы", f"a:files:{oid}")]]
                    ),
                )
            else:
                await msg.answer_photo(
                    BufferedInputFile(
                        png(f"https://t.me/{c['bot_name']}?start=job_{oid}"),
                        filename="job.png",
                    ),
                    caption=f"Производство · №{oid}",
                )
            return True
        elif cmd == "/report":
            text = report(db)
        elif cmd == "/ads":
            text = ads(db)
        elif cmd == "/health":
            text = f"База · {db.one('PRAGMA quick_check(1)')[0]}\nУведомления в очереди · {db.one('SELECT count(*) FROM queue')[0]}\nЛокальные копии · {len(list((db.dir/'backups').glob('*.sqlite')))}"
            text += (
                "\nВнешний диск · "
                + ("настроен" if os.getenv("BACKUP_MOUNT") else "не задан")
                + "\nПроверка вложений · "
                + ("настроена" if os.getenv("CLAMD_SOCKET") else "не задана")
                + "\nПроверка бота · "
                + (
                    "OK"
                    if time.monotonic() - c.get("_beat", -1000) < 300
                    else "ожидание"
                )
            )
            if "ok" not in text:
                text = "Проверьте базу"
        elif cmd == "/journal":
            text = "\n".join(
                f"{t} · {who} · {ev} · №{i}"
                for t, who, ev, i in db.all(
                    "SELECT * FROM history ORDER BY rowid DESC LIMIT 30"
                )
            )
        elif cmd == "/export":
            f = io.StringIO()
            w = csv.writer(f, delimiter=";")
            w.writerow(
                ["Заказ", "Создан", "Статус", "Оплачен", "Сумма", "Внесённые расходы"]
            )
            w.writerows(
                db.all(
                    "SELECT id,created,status,paid_at,total,coalesce((SELECT sum(amount) FROM expenses WHERE oid=orders.id),0) FROM orders"
                )
            )
            await msg.answer_document(
                BufferedInputFile(
                    f.getvalue().encode("utf-8-sig"), filename="orders.csv"
                )
            )
            return True
        elif cmd in ("/board", "/shift"):
            lines = (
                []
                if cmd == "/shift"
                else [
                    "Лимит сторон · " + db.setting("capacity", "0"),
                    *(f"{k} · {v} сторон" for k, v in load(db).items()),
                ]
            )
            for i, s, data, staff, machine, n in db.all(
                "SELECT id,status,details,staff,machine,progress FROM orders LEFT JOIN tasks ON tasks.oid=orders.id LEFT JOIN qa35 ON qa35.oid=orders.id WHERE status IN ('paid','work','ready') ORDER BY coalesce(urgent,0) DESC, id"
            ):
                if cmd == "/shift" and staff != u:
                    continue
                d = unpack(data)
                lines.append(
                    f"№{i} · {d['date']} · {STATUS[s]} · {machine or '—'} · {n or 0}/{units(d)}"
                )
            text = "\n".join(lines)
        elif cmd == "/stock" and not a:
            text = "\n".join(
                f"{k} · {q} шт., минимум {m}"
                for k, q, m in db.all("SELECT * FROM stock")
            )
        elif cmd != "/ops":
            with db.db:
                oid = 0
                text = "Сохранено"
                if cmd == "/loyalty":
                    if (
                        len(a) != 3
                        or num(a[0]) > 30
                        or num(a[1]) > 5000
                        or num(a[2]) > 50
                    ):
                        raise ValueError()
                    db.run(
                        "INSERT OR REPLACE INTO settings VALUES('rewards',?)",
                        (" ".join(a),),
                    )
                elif cmd == "/tag":
                    gid = num(a[0])
                    if (
                        not db.one("SELECT 1 FROM gallery WHERE id=?", gid)
                        or len(a) < 2
                    ):
                        raise ValueError()
                    db.run(
                        "INSERT OR REPLACE INTO settings VALUES(?,?)",
                        (f"tag{gid}", " ".join(a[1:])[:32]),
                    )
                elif cmd == "/cap":
                    db.run(
                        "INSERT OR REPLACE INTO settings VALUES('capacity',?)",
                        (str(num(a[0])),),
                    )
                elif cmd == "/stock":
                    if a[0] not in ("book", "sheet", "pen", "sleeve"):
                        raise ValueError()
                    db.run(
                        "INSERT OR REPLACE INTO stock VALUES(?,?,?)",
                        (a[0], num(a[1]), num(a[2])),
                    )
                elif cmd == "/expense":
                    oid = num(a[2]) if len(a) > 2 else 0
                    if oid and not db.order(oid):
                        raise ValueError()
                    db.run(
                        "INSERT INTO expenses VALUES(?,?,?,?)",
                        (stamp(), num(a[0]), a[1][:32], oid),
                    )
                elif cmd in ("/task", "/progress"):
                    oid = num(a[0])
                    o = db.order(oid)
                    if not o or o["status"] not in ("paid", "work"):
                        raise ValueError()
                    if cmd == "/task":
                        staff = num(a[1])
                        if role(c, staff) not in ("operator", "admin"):
                            raise ValueError()
                        db.run(
                            "INSERT INTO tasks(oid,staff,machine) VALUES(?,?,?) ON CONFLICT(oid) DO UPDATE SET staff=excluded.staff,machine=excluded.machine",
                            (oid, staff, a[2][:18]),
                        )
                        db.queue(staff, f"Назначен заказ №{oid} · /shift")
                    else:
                        n = num(a[1])
                        if (
                            o["status"] != "work"
                            or n > units(unpack(o["details"]))
                            or not db.run(
                                "UPDATE tasks SET progress=? WHERE oid=? AND (staff=? OR ?)",
                                (n, oid, u, access == "admin"),
                            ).rowcount
                        ):
                            raise ValueError()
                elif cmd in ("/ad", "/stopad"):
                    if not re.fullmatch("[A-Za-z0-9_-]{1,32}", a[0]):
                        raise ValueError()
                    if cmd == "/ad":
                        if not c.get("url", "").startswith("https://"):
                            raise ValueError()
                        db.run(
                            "INSERT INTO sources(code,cost) VALUES(?,?) ON CONFLICT(code) DO UPDATE SET cost=excluded.cost,enabled=1",
                            (a[0], num(a[1])),
                        )
                    else:
                        db.run("UPDATE sources SET enabled=0 WHERE code=?", (a[0],))
                audit(db, u, cmd, oid)
            if cmd == "/ad":
                url = (
                    c["url"]
                    + "/?src="
                    + a[0]
                    + ("&order=1" if os.getenv("QR_DIRECT") == "1" else "")
                )
                await msg.answer_document(
                    BufferedInputFile(png(url), filename=a[0] + ".png"), caption=url
                )
                return True
    except (ValueError, IndexError):
        text = "Проверьте параметры, права, статус заказа и адрес сайта. Справка /ops"
    await msg.answer((text or "Пока нет данных")[:4000])
    return True


def loyalty(db):
    return [int(x) for x in db.setting("rewards", "0 0 0").split()]


def balance(db, u):
    return db.one("SELECT coalesce(sum(amount),0) FROM rewards WHERE uid=?", u)[0]


def earn(db, oid):
    o = db.order(oid)
    rate, gift, _ = loyalty(db)
    if rate:
        db.run(
            "INSERT OR IGNORE INTO rewards VALUES(?,?,?,?)",
            (o["uid"], oid, "earned", o["total"] * rate // 100),
        )
    ref = db.one("SELECT sender FROM referrals WHERE uid=?", o["uid"])
    if (
        gift
        and ref
        and db.one(
            "SELECT count(*) FROM orders WHERE uid=? AND status='done'", o["uid"]
        )[0]
        == 1
    ):
        db.run(
            "INSERT OR IGNORE INTO rewards VALUES(?,?,?,?)", (ref[0], oid, "ref", gift)
        )


def points(db, u, policy):
    if not any(policy) and not balance(db, u):
        return None
    code = db.one("SELECT code FROM invites WHERE uid=?", u)
    if not code:
        with db.db:
            db.run(
                "INSERT OR IGNORE INTO invites VALUES(?,?)",
                (u, secrets.token_urlsafe(12)),
            )
        code = db.one("SELECT code FROM invites WHERE uid=?", u)
    return dict(
        code=code[0],
        balance=balance(db, u),
        rate=policy[0],
        gift=policy[1],
        limit=policy[2],
    )
