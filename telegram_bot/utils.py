from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Iterable, Optional

import pytz


BYN_RE = re.compile(r"^\d+(?:\.\d{1,2})?\sBYN$")
PHONE_RE = re.compile(r"^\+375\s\d{2}\s\d{3}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def format_date_ddmmyyyy(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def parse_time_hhmm(s: str) -> time:
    if not TIME_RE.match(s.strip()):
        raise ValueError(f"Invalid time HH:MM: {s!r}")
    hh, mm = s.split(":")
    return time(int(hh), int(mm))


def format_time_hhmm(t: time) -> str:
    return t.strftime("%H:%M")


def date_to_iso(d: date) -> str:
    return d.isoformat()  # YYYY-MM-DD


def iso_to_date(s: str) -> date:
    return date.fromisoformat(s)


def get_tz(tz_name: str) -> pytz.BaseTzInfo:
    return pytz.timezone(tz_name)


def now_in_tz(tz_name: str) -> datetime:
    tz = get_tz(tz_name)
    return datetime.now(tz)


def clamp_days_ahead(max_days_ahead: int) -> int:
    if max_days_ahead < 1:
        return 1
    if max_days_ahead > 365:
        return 365
    return max_days_ahead


def validate_price_byn(price: str) -> bool:
    return bool(BYN_RE.match(price.strip()))


def validate_phone_by(phone: str) -> bool:
    return bool(PHONE_RE.match(phone.strip()))


def daterange(start: date, days: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(days)]


def weekday_key_for_working_hours(d: date) -> str:
    # 0=Mon .. 6=Sun
    wd = d.weekday()
    if 0 <= wd <= 4:
        return "mon-fri"
    if wd == 5:
        return "sat"
    return "sun"


def iter_time_slots(
    *,
    start_hhmm: str,
    end_hhmm: str,
    step_min: int,
) -> list[str]:
    if step_min <= 0 or step_min > 240:
        raise ValueError("time_step must be between 1 and 240 minutes")
    start_t = parse_time_hhmm(start_hhmm)
    end_t = parse_time_hhmm(end_hhmm)

    start_minutes = start_t.hour * 60 + start_t.minute
    end_minutes = end_t.hour * 60 + end_t.minute
    if end_minutes <= start_minutes:
        return []

    slots: list[str] = []
    m = start_minutes
    while m + step_min <= end_minutes:
        hh = m // 60
        mm = m % 60
        slots.append(f"{hh:02d}:{mm:02d}")
        m += step_min
    return slots


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    ru_name: str
    price: str
    desc: str
    ru_desc: str
    duration: int
    image_url: str
    category: str = ""
    ru_category: str = ""


@dataclass(frozen=True)
class Config:
    bot_token: str
    timezone: str
    business_name: str
    welcome_text: str
    logo_url: str
    contacts_phone: str
    contacts_email: str
    contacts_address: str
    contacts_instagram: str
    services: list[Service]
    working_hours: dict[str, Any]
    admin_password: str
    admin_chat_ids: list[int]


def load_config(path: str | Path) -> Config:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    bot_token = str(raw.get("bot_token", "")).strip()
    if not bot_token:
        raise ValueError("config.json: bot_token is required")
    timezone = str(raw.get("timezone", "Europe/Minsk")).strip() or "Europe/Minsk"
    get_tz(timezone)  # validate tz name

    business = raw.get("business", {}) or {}
    contacts = raw.get("contacts", {}) or {}

    business_name = str(business.get("name", "Service Business")).strip()
    welcome_text = str(business.get("welcome_text", "Добро пожаловать!")).strip()
    logo_url = str(business.get("logo_url", "")).strip()

    phone = str(contacts.get("phone", "")).strip()
    email = str(contacts.get("email", "")).strip()
    address = str(contacts.get("address", "")).strip()
    instagram = str(contacts.get("instagram", "")).strip()
    if phone and not validate_phone_by(phone):
        raise ValueError('config.json: contacts.phone must match "+375 XX XXX-XX-XX"')

    services_raw = raw.get("services", []) or []
    if not isinstance(services_raw, list) or not services_raw:
        raise ValueError("config.json: services must be a non-empty list")
    services: list[Service] = []
    seen_ids: set[str] = set()
    for s in services_raw:
        sid = str(s.get("id") or "").strip()
        if not sid:
            # fallback stable id from name
            sid = re.sub(r"[^a-z0-9]+", "-", str(s.get("name", "")).lower()).strip("-") or "service"
        if sid in seen_ids:
            raise ValueError(f"config.json: duplicate service id: {sid}")
        seen_ids.add(sid)
        price = str(s.get("price", "")).strip()
        if price and not validate_price_byn(price):
            raise ValueError('config.json: service.price must look like "10.50 BYN"')
        duration = int(s.get("duration", 30))
        if duration <= 0 or duration > 8 * 60:
            raise ValueError("config.json: service.duration must be 1..480 minutes")
        services.append(
            Service(
                id=sid,
                name=str(s.get("name", "")).strip() or sid,
                ru_name=str(s.get("ru_name", "")).strip() or str(s.get("name", "")).strip() or sid,
                price=price or "0 BYN",
                desc=str(s.get("desc", "")).strip(),
                ru_desc=str(s.get("ru_desc", "")).strip(),
                duration=duration,
                image_url=str(s.get("image_url", "")).strip(),
                category=str(s.get("category", "")).strip(),
                ru_category=str(s.get("ru_category", "")).strip(),
            )
        )

    working_hours = raw.get("working_hours", {}) or {}
    time_step = int(working_hours.get("time_step", 30))
    if time_step <= 0 or time_step > 240:
        raise ValueError("config.json: working_hours.time_step must be 1..240 minutes")
    max_days_ahead = clamp_days_ahead(int(working_hours.get("max_days_ahead", 30)))
    working_hours["time_step"] = time_step
    working_hours["max_days_ahead"] = max_days_ahead

    admin_password = str(raw.get("admin_password", "")).strip()
    if not admin_password:
        raise ValueError("config.json: admin_password is required")

    admin_chat_ids_raw = raw.get("admin_chat_ids", []) or []
    if not isinstance(admin_chat_ids_raw, list):
        raise ValueError("config.json: admin_chat_ids must be a list of integers")
    admin_chat_ids = [int(x) for x in admin_chat_ids_raw]

    return Config(
        bot_token=bot_token,
        timezone=timezone,
        business_name=business_name,
        welcome_text=welcome_text,
        logo_url=logo_url,
        contacts_phone=phone,
        contacts_email=email,
        contacts_address=address,
        contacts_instagram=instagram,
        services=services,
        working_hours=working_hours,
        admin_password=admin_password,
        admin_chat_ids=admin_chat_ids,
    )

