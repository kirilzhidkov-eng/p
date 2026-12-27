"""Optional protection for staff, uploaded documents and external backups."""

import os, asyncio, time, secrets, tempfile, contextlib, sqlite3, re, sys, shutil
from pathlib import Path
import pyotp
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def staff_gate(c):
    secrets_by_id = {}
    for pair in filter(None, os.getenv("STAFF_TOTP", "").split(",")):
        try:
            u, secret = pair.strip().split("=", 1)
            otp = pyotp.TOTP(secret.strip())
            otp.now()
            secrets_by_id[int(u)] = otp
        except Exception:
            raise ValueError("Проверьте STAFF_TOTP") from None
    opened = {}
    attempts = {}
    used = {}

    async def allow(msg, uid, callback=False):
        if uid not in secrets_by_id:
            return True
        t = time.monotonic()
        text = "" if callback else (msg.text or "")
        if text == "/lock":
            opened.pop(uid, None)
            await msg.answer("Доступ закрыт.")
            return False
        if not text.startswith("/unlock") and opened.get(uid, 0) > t:
            return True
        result = (
            "Вход сотрудника · отправьте /unlock и текущий код приложения через пробел."
        )
        if text.startswith("/unlock"):
            n = int(time.time() // 30)
            attempts[uid] = [ts for ts in attempts.get(uid, []) if ts > t - 300]
            if len(attempts[uid]) >= 5:
                result = "Повторите через пять минут."
            else:
                attempts[uid].append(t)
                value = text.partition(" ")[2].strip()
                if (
                    re.fullmatch(r"[0-9]{6}", value)
                    and used.get(uid, -1) < n
                    and secrets_by_id[uid].verify(value, for_time=n * 30)
                ):
                    used[uid] = n
                    opened[uid] = t + 1800
                    attempts[uid] = []
                    result = (
                        "Вход на 30 минут. Откройте /ops или /admin. Для выхода /lock."
                    )
                else:
                    result = "Нужен новый код приложения."
            with contextlib.suppress(Exception):
                await msg.delete()
        await msg.answer(result)
        return False

    return allow


async def scan(raw):
    sock = os.getenv("CLAMD_SOCKET")
    if not sock:
        return
    try:
        async with asyncio.timeout(25):
            reader, writer = await asyncio.open_unix_connection(sock)
            try:
                writer.write(b"zINSTREAM\0")
                for i in range(0, len(raw), 65536):
                    part = raw[i : i + 65536]
                    writer.write(len(part).to_bytes(4, "big") + part)
                    await writer.drain()
                writer.write(bytes(4))
                await writer.drain()
                answer = await reader.readuntil(b"\0")
            finally:
                writer.close()
    except Exception:
        raise ValueError("Проверка вложений сейчас недоступна.") from None
    if answer != b"stream: OK\0":
        raise ValueError("Файл не прошёл проверку.")


def transform(src, dest, restore=False):
    key = bytes.fromhex(os.environ["BACKUP_KEY_HEX"])
    if len(key) != 32:
        raise ValueError("Проверьте ключ копирования")
    if restore and dest.exists():
        raise FileExistsError("Для восстановления нужен новый путь")
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
        path = Path(f.name)
    try:
        with src.open("rb") as r, path.open("wb") as w:
            if restore:
                r.seek(-16, 2)
                tag = r.read(16)
                r.seek(0)
                c = Cipher(algorithms.AES(key), modes.GCM(r.read(12), tag)).decryptor()
                size = src.stat().st_size - 28
                if size <= 0:
                    raise ValueError()
            else:
                nonce = secrets.token_bytes(12)
                w.write(nonce)
                c = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
                size = src.stat().st_size
            while size:
                block = r.read(min(size, 1048576))
                if not block:
                    raise ValueError()
                size -= len(block)
                w.write(c.update(block))
            w.write(c.finalize())
            if not restore:
                w.write(c.tag)
        if restore:
            with contextlib.closing(sqlite3.connect(path)) as db:
                if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise ValueError()
            os.link(path, dest)
        else:
            path.replace(dest)
    finally:
        path.unlink(missing_ok=True)


def mirror(folder):
    root = os.getenv("BACKUP_MOUNT")
    if not root:
        return
    out = Path(root)
    if (
        not out.is_absolute()
        or not out.is_dir()
        or out.resolve().is_relative_to(folder.parent.resolve())
    ):
        raise ValueError("Проверьте внешний диск")
    copies = set()
    for f in folder.glob("????-??-??.sqlite"):
        to = out / ("studio-" + f.name + ".enc")
        copies.add(to)
        if not to.exists() or to.stat().st_mtime_ns < f.stat().st_mtime_ns:
            transform(f, to)
    if copies:
        for old in out.glob("studio-????-??-??.sqlite.enc"):
            if old not in copies:
                old.unlink()


async def watchdog(bot, db, c):
    from aiohttp import ClientSession, ClientTimeout

    failed = set()

    async def tell(key, ok):
        if ok == (key not in failed):
            return
        if ok:
            failed.discard(key)
        else:
            failed.add(key)
        with db.db:
            db.queue(
                c["admins"],
                key + (" · работа восстановлена" if ok else " · проверьте состояние"),
            )

    async with ClientSession(timeout=ClientTimeout(total=12)) as http:
        while True:
            try:
                await asyncio.wait_for(bot.get_me(), 12)
                db.one("SELECT 1")
                c["_beat"] = time.monotonic()
                await tell("Telegram и база", True)
            except Exception:
                c["_beat"] = -1000
                await tell("Telegram и база", False)
            if c.get("url") and os.getenv("CHECK_PUBLIC_URL") == "1":
                try:
                    async with http.get(
                        c["url"] + "/site/config", allow_redirects=False
                    ) as r:
                        ok = r.status == 200 and "prices" in await r.json()
                except Exception:
                    ok = False
                await tell("Сайт", ok)
            if os.getenv("BACKUP_MOUNT"):
                try:
                    await asyncio.to_thread(mirror, db.dir / "backups")
                    ok = True
                except Exception:
                    ok = False
                await tell("Внешние копии", ok)
            await asyncio.sleep(120)


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "restore":
        sys.exit("python safeguards.py restore SOURCE.enc DEST.sqlite")
    transform(Path(sys.argv[2]), Path(sys.argv[3]), True)
