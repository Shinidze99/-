from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from .database import Database
from .utils import (
    Config,
    Service,
    daterange,
    date_to_iso,
    format_date_ddmmyyyy,
    iter_time_slots,
    now_in_tz,
    weekday_key_for_working_hours,
)


MAIN_MENU_BUTTONS_RU = [
    ["Услуги & Цены", "Запись"],
    ["Контакты", "Помощь"],
    ["EN / RU"],
]

MAIN_MENU_BUTTONS_EN = [
    ["Services & Prices", "Book"],
    ["Contacts", "Help"],
    ["EN / RU"],
]


def main_menu_keyboard(lang: str = "ru") -> ReplyKeyboardMarkup:
    rows = MAIN_MENU_BUTTONS_RU if lang == "ru" else MAIN_MENU_BUTTONS_EN
    return ReplyKeyboardMarkup(
        [[KeyboardButton(text=txt) for txt in row] for row in rows],
        resize_keyboard=True,
    )


def services_inline_keyboard(services: Iterable[Service], lang: str = "ru") -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = []
    for s in services:
        title = s.ru_name if lang == "ru" else s.name
        text = f"{title}: {s.price}"
        buttons.append(
            [InlineKeyboardButton(text=text, callback_data=f"svc:{s.id}")]
        )
    buttons.append(
        [InlineKeyboardButton(text="⬅️ Назад" if lang == "ru" else "⬅️ Back", callback_data="back:main")]
    )
    return InlineKeyboardMarkup(buttons)


def service_details_keyboard(service_id: str, lang: str = "ru", for_booking: bool = False) -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = []
    if for_booking:
        buttons.append(
            [
                InlineKeyboardButton(
                    text="Выбрать дату" if lang == "ru" else "Choose date",
                    callback_data=f"book_date:{service_id}",
                )
            ]
        )
    buttons.append(
        [
            InlineKeyboardButton(
                text="⬅️ К услугам" if lang == "ru" else "⬅️ Services",
                callback_data="back:services",
            )
        ]
    )
    return InlineKeyboardMarkup(buttons)


def calendar_keyboard(
    *,
    cfg: Config,
    db: Database,
    service_id: str,
    start_date: date,
    days: int = 30,
    lang: str = "ru",
) -> InlineKeyboardMarkup:
    """Compact, paged calendar: 7 days per screen with prev/next arrows."""
    max_days = max(1, min(days, 60))
    today = now_in_tz(cfg.timezone).date()
    last_date = today + timedelta(days=max_days - 1)

    # clamp start_date into allowed window
    if start_date < today:
        start_date = today
    if start_date > last_date:
        start_date = last_date

    page_size = 7
    dates = daterange(start_date, min(page_size, (last_date - start_date).days + 1))
    buttons: list[list[InlineKeyboardButton]] = []

    # one row with up to 7 days, with weekday prefix
    row: list[InlineKeyboardButton] = []
    weekday_names_ru = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    weekday_names_en = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
    weekday_names = weekday_names_ru if lang == "ru" else weekday_names_en

    for d in dates:
        wd_key = weekday_key_for_working_hours(d)
        wh = cfg.working_hours.get(wd_key, [])
        label_date = format_date_ddmmyyyy(d)
        wd_label = weekday_names[d.weekday()]
        if d == today:
            prefix = "Сегодня " if lang == "ru" else "Today "
        elif d == today + timedelta(days=1):
            prefix = "Завтра " if lang == "ru" else "Tomorrow "
        else:
            prefix = ""

        # compute, есть ли хоть один свободный слот в этот день
        has_free_slot = False
        if wh:
            step = int(cfg.working_hours.get("time_step", 60))
            booked = db.get_booked_times_for_date(date_iso=date_to_iso(d))
            today_time = now_in_tz(cfg.timezone).time() if d == today else None
            for interval in wh:
                start_hhmm, end_hhmm = interval
                for hhmm in iter_time_slots(start_hhmm=start_hhmm, end_hhmm=end_hhmm, step_min=step):
                    # для сегодняшнего дня не учитываем слоты в прошлом
                    if today_time is not None:
                        hh, mm = map(int, hhmm.split(":"))
                        if (hh, mm) <= (today_time.hour, today_time.minute):
                            continue
                    if hhmm not in booked:
                        has_free_slot = True
                        break
                if has_free_slot:
                    break

        if not wh or not has_free_slot:
            # день недоступен: нет рабочего времени или все слоты заняты
            label = f"⛔ {wd_label} {label_date}"
            cb = "noop"
        else:
            # день доступен: просто день недели и дата, без значков
            label = f"{prefix}{wd_label} {label_date}"
            cb = f"date:{service_id}:{date_to_iso(d)}"
        row.append(InlineKeyboardButton(text=label, callback_data=cb))
    buttons.append(row)

    # navigation row
    nav_row: list[InlineKeyboardButton] = []
    prev_start = start_date - timedelta(days=page_size)
    next_start = start_date + timedelta(days=page_size)
    if prev_start >= today:
        nav_row.append(
            InlineKeyboardButton(
                text="⬅️ Раньше" if lang == "ru" else "⬅️ Earlier",
                callback_data=f"dates_prev:{service_id}:{date_to_iso(prev_start)}",
            )
        )
    if next_start <= last_date:
        nav_row.append(
            InlineKeyboardButton(
                text="Позже ➡️" if lang == "ru" else "Later ➡️",
                callback_data=f"dates_next:{service_id}:{date_to_iso(next_start)}",
            )
        )
    if nav_row:
        buttons.append(nav_row)

    buttons.append(
        [
            InlineKeyboardButton(
                text="⬅️ К услугам" if lang == "ru" else "⬅️ Services",
                callback_data="back:services",
            )
        ]
    )
    return InlineKeyboardMarkup(buttons)


def timeslots_keyboard(
    *,
    cfg: Config,
    db: Database,
    service_id: str,
    target_date: date,
    lang: str = "ru",
) -> InlineKeyboardMarkup:
    wd_key = weekday_key_for_working_hours(target_date)
    wh = cfg.working_hours.get(wd_key, [])
    step = int(cfg.working_hours.get("time_step", 60))
    booked_times = db.get_booked_times_for_date(date_iso=date_to_iso(target_date))

    today = now_in_tz(cfg.timezone).date()
    now_time = now_in_tz(cfg.timezone).time() if target_date == today else None

    buttons: list[list[InlineKeyboardButton]] = []
    for interval in wh:
        start_hhmm, end_hhmm = interval
        for hhmm in iter_time_slots(start_hhmm=start_hhmm, end_hhmm=end_hhmm, step_min=step):
            # пропускаем слоты в прошлом для сегодняшнего дня
            if now_time is not None:
                hh, mm = map(int, hhmm.split(":"))
                if (hh, mm) <= (now_time.hour, now_time.minute):
                    continue

            is_booked = hhmm in booked_times
            label = f"⛔ {hhmm}" if is_booked else f"{hhmm}"
            cb = "noop" if is_booked else f"time:{service_id}:{date_to_iso(target_date)}:{hhmm}"
            if not buttons or len(buttons[-1]) >= 3:
                buttons.append([])
            buttons[-1].append(InlineKeyboardButton(text=label, callback_data=cb))

    buttons.append(
        [
            InlineKeyboardButton(
                text="⬅️ К дате" if lang == "ru" else "⬅️ Date",
                callback_data=f"back:dates:{service_id}",
            )
        ]
    )
    return InlineKeyboardMarkup(buttons)

