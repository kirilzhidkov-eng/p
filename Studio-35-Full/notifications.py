"""Opt-in browser notifications. No order content in messages."""

import os, re, asyncio, time
from storage import pack, unpack
from desk import safe


def configured():
    return (
        os.getenv("VAPID_PUBLIC", "")
        if os.getenv("VAPID_PRIVATE_FILE") and os.getenv("VAPID_EMAIL")
        else ""
    )


def register(db, u, token, p):
    db.run("DELETE FROM browserpush WHERE token=? AND uid=?", (token, u))
    s = p.get("subscription")
    if s is None:
        return
    safe(configured() and isinstance(s, dict))
    endpoint = str(s.get("endpoint"))
    safe(
        re.fullmatch(
            r"https://(?:fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|web\.push\.apple\.com|[a-z0-9-]+\.notify\.windows\.com)/[a-zA-Z0-9_:./?=&%-]{8,1700}",
            endpoint,
        ),
        "Этот сервис уведомлений не поддерживается.",
    )
    keys = s.get("keys")
    safe(
        isinstance(keys, dict)
        and all(
            re.fullmatch(r"[a-zA-Z0-9_-]{16,150}={0,2}", str(keys.get(k)))
            for k in ("auth", "p256dh")
        )
    )
    db.run(
        "INSERT OR REPLACE INTO browserpush VALUES(?,?,?,?,0)",
        (u, token, endpoint, pack(dict(endpoint=endpoint, keys=keys))),
    )


def notify(sub):
    from pywebpush import webpush, WebPushException

    try:
        webpush(
            subscription_info=unpack(sub),
            data="Откройте личный кабинет, чтобы посмотреть изменения.",
            vapid_private_key=os.environ["VAPID_PRIVATE_FILE"],
            vapid_claims={"sub": "mailto:" + os.environ["VAPID_EMAIL"]},
            timeout=10,
        )
        return "ok"
    except WebPushException as exc:
        if exc.response is not None and exc.response.status_code in (404, 410):
            return "expired"
        return "retry"
    except Exception:
        return "retry"


async def run(db):
    while True:
        for token, sub, pending in db.all(
            "SELECT p.token,p.sub,p.pending FROM browserpush p JOIN login l ON l.token=p.token AND l.uid=p.uid WHERE l.expires>unixepoch() AND p.pending>0 LIMIT 40"
        ):
            r = await asyncio.to_thread(notify, sub)
            with db.db:
                if r == "expired":
                    db.run("DELETE FROM browserpush WHERE token=?", (token,))
                else:
                    db.run(
                        "UPDATE browserpush SET pending=? WHERE token=? AND pending=?",
                        (
                            pending + 1 if r == "retry" and pending < 4 else 0,
                            token,
                            pending,
                        ),
                    )
        await asyncio.sleep(30)
