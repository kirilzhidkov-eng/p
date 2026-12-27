"""Private inline menus for staff. Each execution checks the current role."""

from types import SimpleNamespace
import re, time
import ops
from chat import keyboard

ITEMS = {
    "board": ("Очередь", []),
    "find": ("Найти заказ", ["Номер заказа"]),
    "task": (
        "Назначить",
        ["Номер заказа", "Telegram ID сотрудника", "Станок, например A1"],
    ),
    "cap": ("Лимит сторон", ["Количество сторон на день. 0 отключает лимит"]),
    "progress": ("Прогресс", ["Номер заказа", "Сколько сторон выполнено"]),
    "shift": ("Мои задания", []),
    "in": ("Начать смену", []),
    "out": ("Закончить смену", []),
    "hours": ("Часы", []),
    "service": ("Обслуживание", ["Название станка", "Что сделано?"]),
    "machines": ("Журнал станков", []),
    "report": ("Все финансы", []),
    "month": ("За месяц", []),
    "export": ("Экспорт CSV", []),
    "expense": (
        "Внести расход",
        ["Сумма в рублях", "Категория одним словом", "Номер заказа или 0"],
    ),
    "ad": (
        "Создать QR",
        ["Код площадки латиницей, например cafe01", "Бюджет в рублях"],
    ),
    "ads": ("Статистика рекламы", []),
    "stopad": ("Отключить QR", ["Код площадки"]),
    "job": ("QR производства", ["Номер заказа"]),
    "stock": ("Склад", []),
    "restock": (
        "Внести остаток",
        ["Материал", "Фактический остаток", "Минимум для уведомления"],
    ),
    "journal": ("Действия", []),
    "health": ("Диагностика", []),
    "tag": ("Категория", ["Номер образца", "Название категории"]),
    "loyalty": ("Бонусы", ["Возврат в %", "Бонус приглашающему", "Лимит списания в %"]),
    "banner": ("Баннер сайта", ["Текст до 160 знаков. Минус отключает"]),
    "offer": (
        "Промокод",
        [
            "Код латиницей или цифрами",
            "Скидка от 1 до 99",
            "Срок в формате 2027-12-31",
            "Максимум применений",
        ],
    ),
    "sort": (
        "Порядок книги",
        ["Номер образца", "Приоритет от 0 до 999. Чем выше, тем раньше в книге"],
    ),
    "voucher": ("Сертификат", ["Скидка в рублях на один заказ от суммы выше номинала"]),
    "analytics": ("Спрос", []),
}


def tools(db, c):
    states = {}

    async def execute(msg, user, action=None):
        u = user.id
        access = ops.role(c, u)
        if not access:
            return False
        allowed = (
            set(ITEMS)
            if access == "admin"
            else {"in", "out", "hours"}
            | (
                {"progress", "shift", "service", "machines"}
                if access == "operator"
                else {"ad", "ads", "stopad"}
            )
        )
        if u != c["admin"]:
            allowed.difference_update({"loyalty", "voucher"})

        async def answer(body, rows):
            await msg.answer(body, reply_markup=keyboard(rows))

        cancel = [("← К инструментам", "tools:root")]
        if action == "root" or (action is None and msg.text == "/ops"):
            states.pop(u, None)
            buttons = [(v[0], "tools:" + k) for k, v in ITEMS.items() if k in allowed]
            await answer(
                "CALLIGRAPHER STUDIO · инструменты",
                [buttons[j : j + 2] for j in range(0, len(buttons), 2)]
                + ([[("Администрирование", "admin")]] if access == "admin" else []),
            )
            return True
        if action and action not in ("yes", "pen", "book", "sheet", "sleeve"):
            if action not in allowed:
                return True
            key, values = action, []
        else:
            pending = states.pop(u, None)
            if (
                not pending
                or pending[2] < time.monotonic()
                or (not action and (msg.text or "").startswith("/"))
            ):
                return bool(action)
            key, values, _ = pending
            if key not in allowed:
                return True
            if action == "yes":
                if len(values) != len(ITEMS[key][1]):
                    return True
            elif len(values) < len(ITEMS[key][1]):
                value = action or " ".join((msg.text or "").split())
                if not value or len(value) > 160:
                    await answer("Нужно от 1 до 160 символов.", [cancel])
                    return True
                values.append(value)
            else:
                return False
        prompts = ITEMS[key][1]
        if prompts and action != "yes":
            states[u] = (key, values, time.monotonic() + 300)
            if len(values) == len(prompts):
                await answer(
                    ITEMS[key][0] + " · " + " / ".join(values),
                    [[("Подтвердить", "tools:yes")], cancel],
                )
            else:
                buttons = []
                if key == "restock" and not values:
                    buttons = [
                        [("Тетради", "tools:book"), ("Бумага", "tools:sheet")],
                        [("Ручки", "tools:pen"), ("Файлы", "tools:sleeve")],
                    ]
                await answer(prompts[len(values)], buttons + [cancel])
            return True
        if key in ("banner", "sort", "offer", "analytics", "voucher"):
            try:
                with db.db:
                    response = "Сохранено"
                    if key == "voucher":
                        from portal import digest
                        import secrets

                        amount = ops.num(values[0])
                        if not 1 <= amount <= 100000:
                            raise ValueError()
                        code = "GIFT-" + secrets.token_hex(7).upper()
                        db.run(
                            "INSERT INTO vouchers VALUES(?,?,NULL)",
                            (digest(code), amount),
                        )
                        response = f"Одноразовый сертификат на {amount} ₽ · {code}\nДействует на сайте при сумме выше номинала. Код вводится в поле промокода."
                    elif key == "analytics":
                        rows = db.all(
                            """SELECT json_extract(details,'$.kind'),coalesce(json_extract(details,'$.studioTitle'),json_extract(details,'$.style')),count(*) FROM orders WHERE paid_at IS NOT NULL AND details IS NOT NULL GROUP BY 1,2 ORDER BY 3 DESC LIMIT 25"""
                        )
                        response = "Оплаченные заказы\n" + "\n".join(
                            f"{k} · {s} · {n}" for k, s, n in rows
                        )
                    elif key == "offer":
                        from datetime import date

                        code, pct, until, limit = values
                        if (
                            code.upper().startswith("GIFT-")
                            or not re.fullmatch("[A-Za-z0-9_-]{2,20}", code)
                            or not 1 <= ops.num(pct) <= 99
                            or ops.num(limit) < 1
                            or date.fromisoformat(until).isoformat() != until
                        ):
                            raise ValueError()
                        db.run(
                            "INSERT OR REPLACE INTO promo VALUES(?,?)",
                            (code.upper(), int(pct)),
                        )
                        db.run(
                            "INSERT OR REPLACE INTO promo_rules VALUES(?,?,?)",
                            (code.upper(), until, int(limit)),
                        )
                    else:
                        if key == "sort" and (
                            ops.num(values[1]) > 999
                            or not db.one(
                                "SELECT 1 FROM gallery WHERE id=?", ops.num(values[0])
                            )
                        ):
                            raise ValueError()
                        field = (
                            "banner"
                            if key == "banner"
                            else "sort" + str(int(values[0]))
                        )
                        db.run(
                            "INSERT OR REPLACE INTO settings VALUES(?,?)",
                            (field, values[-1] if values[-1] != "-" else ""),
                        )
                    ops.audit(db, u, key)
            except ValueError:
                response = "Проверьте параметры."
            await answer(response, [cancel])
            return True
        if key == "expense" and values[-1] == "0":
            values.pop()
        cmd = "/" + ("stock" if key == "restock" else key)
        proxy = SimpleNamespace(
            text=" ".join([cmd] + values),
            from_user=user,
            answer=msg.answer,
            answer_document=msg.answer_document,
            answer_photo=msg.answer_photo,
        )
        await ops.command(db, c, proxy)
        return True

    return execute
