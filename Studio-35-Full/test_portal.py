"""Integration tests with real SQLite, HTTP and mock Telegram delivery."""

import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from aiohttp.test_utils import TestClient, TestServer
from aiohttp import FormData, CookieJar
from test_studio import CFG
from webapp import application
from storage import Store, unpack
from studio import Studio
from portal import handle_login

PHONE = "+79990001122"


class Portal(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Store(self.temp.name)
        self.bot = AsyncMock()
        self.c = dict(CFG, admins=(99, 98), bot_name="TestBot", url="")
        self.clock = patch("portal.clock", return_value=1800000000)
        self.now = self.clock.start()
        self.http = TestClient(
            TestServer(application(self.db, self.c, self.bot)),
            cookie_jar=CookieJar(unsafe=True),
        )
        await self.http.start_server()
        for u in (98, 99):
            self.db.register(u, None)

    async def asyncTearDown(self):
        self.clock.stop()
        await self.http.close()
        self.db.db.close()
        self.temp.cleanup()

    async def post(self, path, data, status=200):
        r = await self.http.post("/site/" + path, json=data, headers={"X-Studio": "1"})
        self.assertEqual(r.status, status, await r.text())
        if status == 200:
            return await r.json()

    async def me(self):
        return await (await self.http.get("/site/me")).json()

    async def bind(self):
        r = await self.post("auth/code", dict(phone=PHONE, agree=True))
        msg = SimpleNamespace(
            from_user=SimpleNamespace(id=1, username="tester"),
            text="/start " + r["bind"].split("start=")[1],
            contact=None,
        )
        await handle_login(self.db, self.c, self.bot, msg)
        msg.text = None
        msg.contact = SimpleNamespace(phone_number=PHONE, user_id=2)
        await handle_login(self.db, self.c, self.bot, msg)
        self.assertIsNone(self.db.user(1))
        msg.contact.user_id = 1
        await handle_login(self.db, self.c, self.bot, msg)
        return re.search(r"[0-9]{6}", self.bot.send_message.call_args.args[1])[0]

    async def upload(self, data, name):
        form = FormData()
        form.add_field("file", data, filename=name)
        r = await self.http.post("/site/upload", data=form, headers={"X-Studio": "1"})
        self.assertEqual(r.status, 200, await r.text())
        return await r.json()

    async def test_pdf_tools(self):
        from pypdf import PdfWriter, PdfReader
        import io

        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        w = PdfWriter()
        for size in (111, 222, 333):
            w.add_blank_page(width=size, height=400)
        buf = io.BytesIO()
        w.write(buf)
        fd = FormData()
        fd.add_field("file", buf.getvalue(), filename="lecture.pdf")
        r = await self.http.post("/site/upload", data=fd, headers={"X-Studio": "1"})
        key = (await r.json())["key"]
        await self.post("pdf", dict(files=[dict(key=key, range="4")]), 400)
        part = await self.post("pdf", dict(files=[dict(key=key, range="3,1")]))
        self.assertEqual(part["n"], 2)
        r = await self.http.get("/site/preview/" + part["key"] + "?view=1")
        self.assertEqual(
            [p.mediabox.width for p in PdfReader(io.BytesIO(await r.read())).pages],
            [333, 111],
        )
        await self.post("pdf", dict(files=[dict(key="none")]), 400)

    async def test_operations_menu(self):
        from tools_menu import tools

        act = tools(self.db, self.c)
        staff = SimpleNamespace(id=99)
        msg = SimpleNamespace(
            text="/ops",
            answer=AsyncMock(),
            answer_photo=AsyncMock(),
            answer_document=AsyncMock(),
        )
        self.assertFalse(await act(msg, SimpleNamespace(id=2)))
        self.assertTrue(await act(msg, staff))
        await act(msg, staff, "offer")
        for msg.text in ["HELLO", "12", "2099-12-01", "1"]:
            await act(msg, staff)
        self.assertEqual(self.db.pct("HELLO"), 0)
        await act(msg, staff, "yes")
        self.assertEqual(self.db.pct("HELLO"), 12)
        await act(msg, staff, "banner")
        msg.text = "Доступны образцы"
        await act(msg, staff)
        await act(msg, staff, "yes")
        self.assertEqual(
            (await (await self.http.get("/site/config")).json())["banner"], msg.text
        )
        self.assertEqual((await self.http.get("/services/notes")).status, 200)
        for path in ["/desk.py", "/data/app.log", "/safeguards.py", "/.env"]:
            self.assertEqual(
                (await self.http.get(path, headers={"Accept": "text/html"})).status, 404
            )

    async def test_guard(self):
        import safeguards, os, pyotp
        from pathlib import Path
        from cryptography.exceptions import InvalidTag

        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ,
            {
                "BACKUP_KEY_HEX": os.urandom(32).hex(),
                "BACKUP_MOUNT": tmp,
                "STAFF_TOTP": "99=JBSWY3DPEHPK3PXP",
            },
        ):
            self.db.backup()
            safeguards.mirror(self.db.dir / "backups")
            src = next(Path(tmp).glob("*.enc"))
            safeguards.transform(src, Path(tmp) / "restored.sqlite", True)
            raw = src.read_bytes()
            src.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            with self.assertRaises(InvalidTag):
                safeguards.transform(src, Path(tmp) / "bad.sqlite", True)
            gate = safeguards.staff_gate(self.c)
            msg = SimpleNamespace(text="/ops", answer=AsyncMock(), delete=AsyncMock())
            self.assertFalse(await gate(msg, 99))
            msg.text = "/unlock " + pyotp.TOTP("JBSWY3DPEHPK3PXP").now()
            await gate(msg, 99)
            self.assertTrue(await gate(msg, 99, True))
            msg.text = "/lock"
            await gate(msg, 99)
            self.assertFalse(await gate(msg, 99, True))

    async def test_push_gifts(self):
        import os
        from portal import digest

        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        with patch.dict(
            os.environ,
            dict(
                VAPID_PUBLIC="fake",
                VAPID_PRIVATE_FILE="unset",
                VAPID_EMAIL="test@example.org",
            ),
        ):
            sub = {
                "endpoint": "https://example.org/invalid",
                "keys": {"auth": "a" * 22, "p256dh": "b" * 87},
            }
            await self.post("push", dict(subscription=sub), 400)
            sub["endpoint"] = "https://fcm.googleapis.com/fcm/send/example123"
            await self.post("push", dict(subscription=sub))
            self.assertTrue((await self.me())["pushOn"])
            await self.post("push", dict(subscription=None))
            self.assertFalse((await self.me())["pushOn"])
        self.db.run("INSERT INTO vouchers VALUES(?,?,NULL)", (digest("GIFT-TEST"), 100))
        d = dict(
            files=[],
            nonce="certificate-test",
            kind="notes",
            without=True,
            topic="Тема",
            pages=5,
            books=1,
            pens=1,
            sleeve=0,
            style="std",
            paper="grid",
            ink="blue",
            take="self",
            date="2099-01-05",
            promo="GIFT-TEST",
        )
        b = (await self.post("quote", d))["bill"]
        self.assertEqual(b["total"], 560)
        await self.post("order", dict(d, total=560))
        await self.post("quote", dict(d, nonce="certificate-test-2"), 400)
        self.db.change(1, "pay", "cancel", 0)
        self.assertEqual(
            (await self.post("quote", dict(d, nonce="certificate-3")))["bill"]["total"],
            560,
        )

    async def test_saved_sample(self):
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        self.assertEqual(self.db.user(1)["version"], "site-2")
        img = b"\x89PNG\r\n\x1a\n" + bytes(56)
        pic = await self.upload(img, "letters.png")
        txt = await self.upload(b"secret", "book.txt")
        await self.post("sample", txt, 400)
        await self.post("sample", pic)
        await self.post("library", dict(key=pic["key"], label="Курсив"))
        self.assertEqual((await self.me())["samples"][0]["label"], "Курсив")
        await self.post("library", dict(key=pic["key"], remove=True))
        self.db.run("UPDATE sitefiles SET created=0")
        self.db.clean_uploads(1)
        self.assertEqual((await self.me())["sample"]["key"], pic["key"])
        url = "/site/preview/" + pic["key"]
        self.assertEqual(await (await self.http.get(url)).read(), img)
        with self.db.db:
            self.db.run("INSERT INTO account(uid,phone) VALUES(98,'+79999990098')")
            self.db.run("UPDATE login SET uid=98")
        await self.post("sample", pic, 400)
        self.assertEqual((await self.http.get(url)).status, 400)
        self.assertIsNone((await self.me())["sample"])
        self.db.run("UPDATE login SET uid=1")
        await self.post("sample", {"key": None})
        self.db.clean_uploads(1)
        self.assertIsNone((await self.me())["sample"])
        self.assertEqual((await self.http.get(url)).status, 400)
        await self.post("logout", {})
        self.assertEqual((await self.http.get(url)).status, 401)

    async def test_studio_gallery(self):
        with self.db.db:
            self.db.run(
                """INSERT INTO gallery(media) VALUES('{"type":"photo","id":"previous"}')"""
            )

        async def gallery():
            return (await (await self.http.get("/site/config")).json())["gallery"]

        self.assertEqual(await gallery(), [])
        self.assertEqual((await self.http.get("/site/gallery/1")).status, 404)
        Studio(self.db, self.c).handle(98, None, "a:publish:1:1:0")
        self.assertEqual(await gallery(), [{"id": 1, "video": False}])
        Studio(self.db, self.c).handle(99, None, "a:publish:1:0:0")
        self.assertEqual(await gallery(), [])

    async def test_book_titles(self):
        def act(user, action="", text="", media=None):
            return Studio(self.db, self.c).handle(user, None, action, text, media)

        async def sample():
            return (await (await self.http.get("/site/config")).json())["gallery"][0]

        act(99, "a:input:gallery")
        act(99, "", "Золотое перо", dict(type="photo", id="x", ext="jpg"))
        self.assertEqual((await sample())["title"], "Золотое перо")
        act(99, "a:variant:1")
        act(99, "", "Синяя ручка", dict(type="photo", id="xx", ext="jpg"))
        self.assertEqual((await sample())["variants"][0]["label"], "Синяя ручка")
        self.db.register(1, None)
        act(1, "a:rename:1")
        act(1, text="Чужой")
        act(98, "a:rename:1")
        act(98, text="А" * 41)
        self.assertEqual((await sample())["title"], "Золотое перо")
        act(99, "a:variant:1")
        act(99, "", "Синяя ручка", dict(type="photo", id="xx", ext="jpg"))
        self.assertEqual((await sample())["variants"][0]["label"], "Синяя ручка")
        act(98, text="Тонкая   линия")
        self.assertEqual((await sample())["title"], "Тонкая линия")
        act(99, "a:rename:1")
        act(99, text="-")
        self.assertNotIn("title", await sample())

    async def test_order_studio_sample(self):
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))

        def admin(action="", t="", media=None):
            Studio(self.db, self.c).handle(99, None, action, t, media)

        admin("a:input:gallery")
        admin("", "Перо", dict(type="photo", id="abc", ext="jpg"))
        d = dict(
            files=[],
            nonce="studio-order-test",
            kind="notes",
            without=True,
            topic="История",
            pages=5,
            books=1,
            pens=1,
            sleeve=0,
            style="std",
            paper="grid",
            ink="blue",
            take="self",
            date="2099-01-05",
        )
        bill = (await self.post("quote", d))["bill"]
        d.update(studioId=1, studioTitle="Перо", total=bill["total"])
        self.assertEqual((await self.post("quote", d))["bill"], bill)
        await self.post("order", dict(d, studioTitle="Другое"), 400)
        admin("a:publish:1:0:0")
        await self.post("order", d, 400)
        admin("a:publish:1:1:0")
        await self.post("order", d)
        admin("a:rename:1")
        admin("", "Новое имя")
        details = (await self.me())["orders"][0]["details"]
        self.assertEqual(details["studioTitle"], "Перо")
        self.assertNotIn("studioMedia", details)
        self.assertEqual(
            unpack(self.db.order(1)["details"])["studioMedia"]["id"], "abc"
        )

    async def test_ops(self):
        import ops
        from aiogram.types import BufferedInputFile

        msg = SimpleNamespace(
            from_user=SimpleNamespace(id=1),
            answer=AsyncMock(),
            answer_document=AsyncMock(),
            text="/ad cafe 1500",
        )
        self.c.update(url="https://studio.example")
        await ops.command(self.db, self.c, msg)
        self.assertFalse(self.db.all("SELECT * FROM sources"))
        msg.from_user.id = 99
        await ops.command(self.db, self.c, msg)
        self.assertIsInstance(msg.answer_document.call_args.args[0], BufferedInputFile)
        await self.post("metric", dict(event="visit", src="cafe"))
        self.assertIn("1 открытий", ops.ads(self.db))
        for cmd in (
            "/stock pen 10 2",
            "/loyalty 5 10 20",
            "/expense 250 бумага",
            "/report",
            "/board",
            "/export",
            "/health",
            "/journal",
            "/cap 30",
        ):
            msg.text = cmd
            await ops.command(self.db, self.c, msg)
        self.assertEqual(ops.loyalty(self.db), [5, 10, 20])
        self.assertTrue(
            ops.full(self.db, dict(date="05.01.2099", pages=16, paper="grid"))
        )
        self.assertIn("250 ₽", ops.report(self.db))
        self.assertEqual(self.db.one("SELECT qty FROM stock")[0], 10)

    async def test_operator(self):
        import ops

        msg = SimpleNamespace(
            from_user=SimpleNamespace(id=777), answer=AsyncMock(), text=""
        )
        with patch.dict("os.environ", {"OPERATOR_IDS": "777"}):
            for cmd in (
                "/in",
                "/in",
                "/hours",
                "/out",
                "/service A1 Проверка",
                "/machines",
                "/report",
            ):
                msg.text = cmd
                await ops.command(self.db, self.c, msg)
            self.assertIn("уполномоченному", msg.answer.call_args.args[0])
            self.assertEqual(
                self.db.one("SELECT count(*) FROM shifts WHERE ended IS NOT NULL")[0], 1
            )
            self.assertEqual(self.db.one("SELECT machine FROM maintenance")[0], "A1")

    async def test_account_tools(self):
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        self.db.run(
            "INSERT INTO gallery(media,studio) VALUES(?,1)",
            ('{"id":"test","type":"photo"}',),
        )
        await self.post("favorite", dict(id=1, add=True))
        self.assertEqual((await self.me())["favorites"], [1])
        self.db.run("INSERT INTO login VALUES('dummy',1,4102444800)")
        await self.post("devices", {})
        self.assertEqual((await self.me())["devices"], 1)
        self.db.run("UPDATE gallery SET studio=0")
        self.db.db.commit()
        await self.post("favorite", dict(id=1, add=True), 400)
        self.assertEqual((await self.me())["favorites"], [])

    async def test_rewards(self):
        import ops

        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        self.db.run("INSERT OR REPLACE INTO settings VALUES('rewards','5 10 20')")
        self.db.run("INSERT INTO rewards VALUES(1,0,'earned',100)")
        d = dict(
            nonce="credit-order-1",
            kind="notes",
            paper="grid",
            ink="blue",
            take="self",
            style="std",
            pages=5,
            without=True,
            topic="Тема",
            books=1,
            pens=1,
            sleeve=0,
            date="2099-01-05",
            usePoints=True,
        )
        b = (await self.post("quote", d))["bill"]
        self.assertEqual(b["total"], 560)
        await self.post("order", dict(d, total=560))
        self.assertEqual(ops.balance(self.db, 1), 0)
        self.db.change(1, "pay", "cancel", 0)
        self.assertEqual(ops.balance(self.db, 1), 100)

    async def test_coursework(self):
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        d = dict(
            files=[],
            nonce="coursework-test",
            kind="course",
            without=True,
            topic="История",
            pages=5,
            books=1,
            pens=1,
            sleeve=0,
            style="new",
            paper="grid",
            ink="blue",
            take="self",
            date="2099-01-05",
        )
        self.assertEqual((await self.post("quote", d))["bill"]["total"], 1480)
        await self.post("order", dict(d, total=1480))
        self.assertEqual((await self.me())["orders"][0]["details"]["kind"], "course")

    async def test_public_assets(self):
        for name in [
            "studio35.js",
            "studio35.css",
            "offline.html",
            "404.html",
            "sw.js",
            "book.css",
            "reviews.js",
            "legal.js",
            *[f"note{i}.webp" for i in range(6)],
        ]:
            response = await self.http.get("/" + name)
            self.assertEqual(response.status, 200)
            await response.read()

    async def test_remember_profile(self):
        day = 86400
        config = "/site/config"
        self.assertFalse((await (await self.http.get(config)).json())["signed_in"])
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        # Existing sessions from the previous release should also be extended.
        with self.db.db:
            self.db.run("UPDATE login SET expires=?", (self.now.return_value + day,))
        r = await self.http.get(config)
        self.assertTrue((await r.json())["signed_in"])
        cookie = r.cookies["studio"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(int(cookie["max-age"]), 90 * day)
        self.now.return_value += 89 * day
        self.assertEqual((await self.me())["phone"], PHONE)
        self.now.return_value += 2 * day
        self.assertEqual((await self.me())["phone"], PHONE)
        self.now.return_value += 91 * day
        self.assertFalse((await (await self.http.get(config)).json())["signed_in"])
        self.assertEqual((await self.http.get("/site/me")).status, 401)

    async def test_login(self):
        code = await self.bind()
        await self.post("auth/code", dict(phone=PHONE, agree=True), 400)
        self.now.return_value += 60
        await self.post("auth/verify", dict(phone=PHONE, code=code), 400)
        await self.post("auth/code", dict(phone=PHONE, agree=True))
        for _ in range(5):
            await self.post("auth/verify", dict(phone=PHONE, code="invalid"), 400)
        self.now.return_value += 61
        await self.post("auth/code", dict(phone=PHONE, agree=True), 400)
        self.now.return_value += 600
        await self.post("auth/code", dict(phone=PHONE, agree=True))
        code = re.search(r"[0-9]{6}", self.bot.send_message.call_args.args[1])[0]
        await self.post("auth/verify", dict(phone=PHONE, code=code))
        await self.post("auth/verify", dict(phone=PHONE, code=code), 400)
        self.assertEqual((await self.me())["phone"], PHONE)
        await self.post("logout", {})
        self.assertEqual((await self.http.get("/site/me")).status, 401)

    async def test_flow(self):
        await self.post("auth/verify", dict(phone=PHONE, code=await self.bind()))
        pic = b"\x89PNG\r\n\x1a\n" + bytes(50)
        one = await self.upload(pic, "pic.png")
        two = await self.upload(b"sample", "test.txt")
        two["n"] = 1
        d = dict(
            files=[one, two],
            nonce="nonce-for-order",
            kind="essay",
            books=1,
            pens=1,
            sleeve=0,
            style="std",
            paper="grid",
            ink="blue",
            take="self",
            date="2099-01-05",
        )
        await self.post("draft", d)
        self.assertEqual((await self.me())["draft"], d)
        self.assertEqual((await self.post("quote", d))["bill"]["total"], 300)
        await self.post("order", dict(d, total=1), 400)
        d["total"] = 300
        for _ in range(2):
            self.assertEqual((await self.post("order", d))["id"], 1)
        self.assertEqual(len((await self.me())["orders"]), 1)
        self.assertEqual((await self.http.get("/site/file/1/1")).status, 200)
        rec = await self.upload(pic, "check.png")
        await self.post("receipt", dict(id=1, key=rec["key"], attempt=0))
        for u in (98, 99):
            self.assertTrue(
                any(
                    unpack(r[0]).get("buttons") and "Чек №1" in unpack(r[0])["body"]
                    for r in self.db.all("SELECT payload FROM queue WHERE uid=?", u)
                )
            )

        def move(u, a, t=""):
            return Studio(self.db, self.c).handle(u, None, a, t)

        move(98, "move:1:check:pay:1")
        move(98, "", "Нужна дата")
        self.assertEqual((await self.me())["orders"][0]["reason"], "Нужна дата")
        await self.post("receipt", dict(id=1, key=rec["key"], attempt=1))
        move(99, "move:1:check:paid:1")
        self.assertEqual(self.db.order(1)["status"], "check")
        move(99, "move:1:check:paid:2")
        move(98, "move:1:check:paid:2")
        self.assertEqual(
            self.db.one(
                "SELECT count(*) FROM queue WHERE payload LIKE '%Перевод одобрен%'"
            )[0],
            1,
        )
        self.db.run("INSERT INTO stock VALUES('pen',10,1)")
        move(98, "move:1:paid:work:2")
        move(98, "move:1:paid:work:2")
        self.assertEqual(self.db.one("SELECT qty FROM stock")[0], 9)
        await self.post(
            "card", dict(name="Тест", template=dict(ink="blue", topic="private"))
        )
        self.assertEqual((await self.me())["template"], {"ink": "blue"})
        await self.post("message", dict(id=1, body="Согласуем первую страницу?"))
        move(98, "a:history:1")
        self.assertTrue((await self.me())["orders"][0]["messages"][-1]["seen"])
        move(98, "a:proof:1")
        Studio(self.db, self.c).handle(
            98, None, "", "", dict(id="photox", type="photo", ext="jpg")
        )
        m = (await self.me())["orders"][0]["messages"][-1]
        self.assertEqual(m["kind"], "proof")
        move(98, "move:1:work:ready:2")
        self.assertEqual(self.db.order(1)["status"], "work")
        await self.post("decision", dict(id=1, mid=m["id"], decision="change"), 400)
        move(99, f"proofOK:1:{m['id']}")
        self.assertIsNone(
            self.db.one("SELECT decision FROM messages WHERE mid=?", m["id"])[0]
        )
        move(1, f"proofEdit:1:{m['id']}")
        move(98, "move:1:work:ready:2")
        self.assertEqual(self.db.order(1)["status"], "work")
        move(98, "a:proof:1")
        Studio(self.db, self.c).handle(
            98, None, "", "", dict(id="photox2", type="photo", ext="jpg")
        )
        m = (await self.me())["orders"][0]["messages"][-1]
        await self.post("decision", dict(id=1, mid=m["id"], decision="ok"))
        await self.post("decision", dict(id=1, mid=m["id"], decision="ok"), 400)
        link = "/site/status/" + (await self.post("share", dict(id=1)))["code"]
        self.assertEqual(list(await (await self.http.get(link)).json()), ["status"])
        move(98, "a:rejectwork:1")
        move(98, "move:1:work:ready:2")
        self.assertEqual(self.db.order(1)["status"], "work")
        move(98, "a:qc:1")
        await self.post("unshare", dict(id=1))
        self.assertEqual((await self.http.get(link)).status, 404)
        move(98, "move:1:work:ready:2")
        r = await self.http.get("/site/ticket/1")
        self.assertTrue((await r.read()).startswith(b"\x89PNG"))
        self.db.run("UPDATE orders SET uid=98 WHERE id=1")
        self.assertEqual((await self.http.get("/site/ticket/1")).status, 404)
        self.db.run("UPDATE orders SET uid=1 WHERE id=1")
        move(98, "move:1:ready:done:2")
        self.assertFalse(self.db.all("SELECT * FROM tickets"))
        self.assertEqual((await self.http.get("/site/ticket/1")).status, 400)
        await self.post("review", dict(id=1, stars=5, text="Хорошо", consent=True))
        self.assertFalse(
            (await (await self.http.get("/site/config")).json())["verified"]
        )
        move(98, "a:publish:1")
        self.assertEqual(
            (await (await self.http.get("/site/config")).json())["verified"][0]["text"],
            "Хорошо",
        )
        await self.post("unpublish", dict(id=1))
        self.assertFalse(
            (await (await self.http.get("/site/config")).json())["verified"]
        )
        self.db.backup()
        await self.post("delete", {})
        self.assertIsNone(self.db.user(1))
        self.assertFalse(self.db.all("SELECT * FROM account"))
        self.assertEqual((await self.http.get("/site/file/1/1")).status, 401)
