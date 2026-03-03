from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict

from telegram import (
    Message,
    ReplyKeyboardRemove,
    Update,
)
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CallbackContext,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

from .database import BookingConflictError, Database
from .keyboards import (
    calendar_keyboard,
    main_menu_keyboard,
    service_details_keyboard,
    services_inline_keyboard,
    timeslots_keyboard,
)
from .utils import Config, Service, date_to_iso, format_date_ddmmyyyy, iso_to_date, now_in_tz

logger = logging.getLogger(__name__)

(
    STATE_MENU,
    STATE_BOOK_SERVICE,
    STATE_BOOK_DATE,
    STATE_BOOK_TIME,
    STATE_BOOK_NAME,
    STATE_BOOK_PHONE,
) = range(6)


USER_LANG_KEY = "lang"  # "ru" or "en"


@dataclass
class BotDeps:
    cfg: Config
    db: Database


def get_lang(user_data: Dict[str, Any]) -> str:
    lang = user_data.get(USER_LANG_KEY, "ru")
    return "en" if lang == "en" else "ru"


def toggle_lang(user_data: Dict[str, Any]) -> str:
    lang = get_lang(user_data)
    new_lang = "en" if lang == "ru" else "ru"
    user_data[USER_LANG_KEY] = new_lang
    return new_lang


async def send_typing(message: Message) -> None:
    try:
        await message.chat.send_action(ChatAction.TYPING)
    except Exception:
        logger.exception("Failed to send typing action")


def build_handlers(deps: BotDeps) -> list[Any]:
    cfg = deps.cfg
    db = deps.db

    async def start(update: Update, context: CallbackContext) -> int:
        assert update.effective_message
        user_data = context.user_data
        lang = get_lang(user_data)
        await send_typing(update.effective_message)
        text = cfg.welcome_text
        await update.effective_message.reply_text(
            text,
            reply_markup=main_menu_keyboard(lang),
        )
        return STATE_MENU

    async def help_cmd(update: Update, context: CallbackContext) -> int:
        assert update.effective_message
        user_data = context.user_data
        lang = get_lang(user_data)
        await send_typing(update.effective_message)
        if lang == "ru":
            text = "Вы можете посмотреть услуги, записаться на удобное время или получить контакты."
        else:
            text = "You can view services, make a booking, or get contact info."
        await update.effective_message.reply_text(text, reply_markup=main_menu_keyboard(lang))
        return STATE_MENU

    async def menu_message(update: Update, context: CallbackContext) -> int:
        message = update.effective_message
        if not message:
            return STATE_MENU
        user_data = context.user_data
        lang = get_lang(user_data)
        text = (message.text or "").strip()

        if text in ("EN / RU",):
            new_lang = toggle_lang(user_data)
            label = "Русский интерфейс включен." if new_lang == "ru" else "English interface enabled."
            await message.reply_text(label, reply_markup=main_menu_keyboard(new_lang))
            return STATE_MENU

        if text in ("Услуги & Цены", "Services & Prices"):
            await send_typing(message)
            await message.reply_text(
                "Выберите услугу:" if lang == "ru" else "Choose a service:",
                reply_markup=services_inline_keyboard(cfg.services, lang),
            )
            return STATE_MENU

        if text in ("Запись", "Book"):
            await send_typing(message)
            await message.reply_text(
                "Сначала выберите услугу:" if lang == "ru" else "First choose a service:",
                reply_markup=services_inline_keyboard(cfg.services, lang),
            )
            return STATE_BOOK_SERVICE

        if text in ("Контакты", "Contacts"):
            await send_typing(message)
            contact_lines = [
                cfg.business_name,
            ]
            if cfg.contacts_phone:
                contact_lines.append(f"📞 {cfg.contacts_phone}")
            if cfg.contacts_email:
                contact_lines.append(f"✉️ {cfg.contacts_email}")
            if cfg.contacts_address:
                contact_lines.append(f"📍 {cfg.contacts_address}")
            if cfg.contacts_instagram:
                contact_lines.append(f"📸 {cfg.contacts_instagram}")
            await message.reply_text("\n".join(contact_lines), reply_markup=main_menu_keyboard(lang))
            return STATE_MENU

        if text in ("Помощь", "Help"):
            return await help_cmd(update, context)

        await message.reply_text(
            "Пожалуйста, используйте кнопки меню." if lang == "ru" else "Please use the menu buttons.",
            reply_markup=main_menu_keyboard(lang),
        )
        return STATE_MENU

    async def services_callback(update: Update, context: CallbackContext) -> int:
        query = update.callback_query
        if not query:
            return STATE_MENU
        await query.answer()
        user_data = context.user_data
        lang = get_lang(user_data)
        data = query.data or ""

        if data == "back:main":
            await query.edit_message_reply_markup(reply_markup=None)
            await query.message.reply_text(
                cfg.welcome_text,
                reply_markup=main_menu_keyboard(lang),
            )
            return STATE_MENU

        if data == "back:services":
            await query.edit_message_text(
                "Выберите услугу:" if lang == "ru" else "Choose a service:",
                reply_markup=services_inline_keyboard(cfg.services, lang),
            )
            return STATE_BOOK_SERVICE

        if data.startswith("svc:"):
            svc_id = data.split(":", 1)[1]
            service = _find_service(cfg, svc_id)
            if not service:
                await query.edit_message_text("Услуга не найдена." if lang == "ru" else "Service not found.")
                return STATE_MENU
            desc = service.ru_desc or service.desc or ""
            title = service.ru_name if lang == "ru" else service.name
            text = f"{title}\n{service.price}\n\n{desc}"
            await query.edit_message_text(
                text,
                reply_markup=service_details_keyboard(service.id, lang, for_booking=True),
            )
            return STATE_BOOK_SERVICE

        if data.startswith("book_date:"):
            svc_id = data.split(":", 1)[1]
            service = _find_service(cfg, svc_id)
            if not service:
                await query.answer("Услуга не найдена.", show_alert=True)
                return STATE_MENU
            user_data["booking_service_id"] = service.id
            user_data["booking_service_name"] = service.ru_name
            user_data["booking_price"] = service.price
            today = now_in_tz(cfg.timezone).date()
            kb = calendar_keyboard(cfg=cfg, db=db, service_id=service.id, start_date=today, days=cfg.working_hours["max_days_ahead"], lang=lang)
            await query.edit_message_text(
                "Выберите дату:" if lang == "ru" else "Choose a date:",
                reply_markup=kb,
            )
            return STATE_BOOK_DATE

        if data.startswith("dates_next:") or data.startswith("dates_prev:"):
            _, svc_id, start_iso = data.split(":", 2)
            service = _find_service(cfg, svc_id)
            if not service:
                await query.answer("Услуга не найдена.", show_alert=True)
                return STATE_MENU
            start_d = iso_to_date(start_iso)
            kb = calendar_keyboard(
                cfg=cfg,
                db=db,
                service_id=service.id,
                start_date=start_d,
                days=cfg.working_hours["max_days_ahead"],
                lang=lang,
            )
            await query.edit_message_text(
                "Выберите дату:" if lang == "ru" else "Choose a date:",
                reply_markup=kb,
            )
            return STATE_BOOK_DATE

        if data.startswith("date:"):
            _, svc_id, date_iso = data.split(":", 2)
            service = _find_service(cfg, svc_id)
            if not service:
                await query.answer("Услуга не найдена.", show_alert=True)
                return STATE_MENU
            d = iso_to_date(date_iso)
            user_data["booking_date_iso"] = date_iso
            kb = timeslots_keyboard(cfg=cfg, db=db, service_id=service.id, target_date=d, lang=lang)
            await query.edit_message_text(
                f"Дата: {format_date_ddmmyyyy(d)}\n"
                + ("Выберите время:" if lang == "ru" else "Choose a time:"),
                reply_markup=kb,
            )
            return STATE_BOOK_TIME

        if data.startswith("time:"):
            _, svc_id, date_iso, hhmm = data.split(":", 3)
            service = _find_service(cfg, svc_id)
            if not service:
                await query.answer("Услуга не найдена.", show_alert=True)
                return STATE_MENU
            d = iso_to_date(date_iso)
            user_data["booking_time_hm"] = hhmm
            user_data["booking_date_iso"] = date_iso
            summary = _build_summary_text(cfg, service, d, hhmm, lang)
            await query.edit_message_text(
                summary,
                reply_markup=service_details_keyboard(service.id, lang=False, for_booking=False),
            )
            # ask for client's name instead of generic OK
            await query.message.reply_text(
                "Пожалуйста, введите ваше имя для записи." if lang == "ru" else "Please enter your name for the booking.",
                reply_markup=ReplyKeyboardRemove(),
            )
            return STATE_BOOK_NAME

        if data.startswith("back:dates:"):
            svc_id = data.split(":", 2)[1]
            service = _find_service(cfg, svc_id)
            if not service:
                await query.answer("Услуга не найдена.", show_alert=True)
                return STATE_MENU
            # reopen calendar starting from chosen or today
            date_iso = user_data.get("booking_date_iso") or date_to_iso(now_in_tz(cfg.timezone).date())
            d = iso_to_date(date_iso)
            kb = calendar_keyboard(
                cfg=cfg,
                db=db,
                service_id=service.id,
                start_date=d,
                days=cfg.working_hours["max_days_ahead"],
                lang=lang,
            )
            await query.edit_message_text(
                "Выберите дату:" if lang == "ru" else "Choose a date:",
                reply_markup=kb,
            )
            return STATE_BOOK_DATE

        if data == "noop":
            # пользователь нажал на недоступную/занятую позицию
            msg = "Это время недоступно, выберите другое." if lang == "ru" else "This option is not available, please choose another."
            await query.answer(text=msg, show_alert=True)
            return STATE_BOOK_NAME

        return STATE_MENU

    async def confirm_booking(update: Update, context: CallbackContext) -> int:
        message = update.effective_message
        if not message:
            return STATE_MENU
        user_data = context.user_data
        lang = get_lang(user_data)
        client_name = (message.text or "").strip()
        if not client_name:
            await message.reply_text(
                "Пожалуйста, введите корректное имя." if lang == "ru" else "Please enter a valid name."
            )
            return STATE_BOOK_NAME

        service_id = user_data.get("booking_service_id")
        service_name = user_data.get("booking_service_name")
        price = user_data.get("booking_price", "")
        date_iso = user_data.get("booking_date_iso")
        time_hm = user_data.get("booking_time_hm")
        if not (service_id and service_name and date_iso and time_hm):
            await message.reply_text("Данные записи неполные." if lang == "ru" else "Booking data incomplete.")
            return STATE_MENU

        # Save client name and ask for phone
        user_data["booking_client_name"] = client_name
        await message.reply_text(
            "Пожалуйста, введите ваш номер телефона." if lang == "ru" else "Please enter your phone number.",
            reply_markup=ReplyKeyboardRemove(),
        )
        return STATE_BOOK_PHONE

    async def confirm_phone(update: Update, context: CallbackContext) -> int:
        message = update.effective_message
        if not message:
            return STATE_MENU
        user_data = context.user_data
        lang = get_lang(user_data)
        
        phone = (message.text or "").strip()
        if not phone:
            await message.reply_text(
                "Пожалуйста, введите корректный номер телефона." if lang == "ru" else "Please enter a valid phone number."
            )
            return STATE_BOOK_PHONE

        user_data["booking_phone"] = phone
        
        # Now get all booking data
        service_id = user_data.get("booking_service_id")
        service_name = user_data.get("booking_service_name")
        price = user_data.get("booking_price", "")
        date_iso = user_data.get("booking_date_iso")
        time_hm = user_data.get("booking_time_hm")
        client_name = user_data.get("booking_client_name", "")
        
        if not (service_id and service_name and date_iso and time_hm and client_name and phone):
            await message.reply_text("Данные записи неполные." if lang == "ru" else "Booking data incomplete.")
            return STATE_MENU

        try:
            db.create_booking(
                user_id=message.from_user.id,
                telegram_name=message.from_user.username or message.from_user.full_name,
                client_name=client_name,
                phone=phone,
                service_id=service_id,
                service_name=service_name,
                date_iso=date_iso,
                time_hm=time_hm,
                price=price,
                status="confirmed",
            )
        except BookingConflictError:
            # слот только что заняли другим пользователем
            await message.reply_text(
                "К сожалению, это время только что было занято. Пожалуйста, выберите другое."
                if lang == "ru"
                else "Sorry, this time slot has just been taken. Please choose another one.",
                reply_markup=main_menu_keyboard(lang),
            )
            return STATE_MENU

        d = iso_to_date(date_iso)
        summary = _build_summary_text_simple(service_name, d, time_hm, price, client_name, phone, lang)
        await message.reply_text(summary, reply_markup=main_menu_keyboard(lang))

        # schedule reminder for a day before
        try:
            await _schedule_reminder(context, deps.cfg, service_name, d, time_hm, price, message.chat_id, lang)
        except Exception:
            logger.exception("Failed to schedule reminder")

        # notify admins
        await _notify_admins(context.application, deps.cfg, summary)

        # clear booking-related state
        for k in list(user_data.keys()):
            if k.startswith("booking_"):
                user_data.pop(k, None)
        return STATE_MENU

    async def admin_cmd(update: Update, context: CallbackContext) -> int:
        message = update.effective_message
        if not message:
            return STATE_MENU
        args = context.args or []
        lang = get_lang(context.user_data)
        if not args:
            await message.reply_text(
                "Укажите пароль: /admin <пароль> [csv]"
                if lang == "ru"
                else "Usage: /admin <password> [csv]"
            )
            return STATE_MENU
        password = args[0]
        if password != cfg.admin_password:
            await message.reply_text("Неверный пароль." if lang == "ru" else "Wrong password.")
            return STATE_MENU

        # optional CSV export for Excel
        if len(args) > 1 and args[1].lower() == "csv":
            tmp_path = Path("bookings_export.csv")
            db.export_csv(out_path=tmp_path, limit=5000)
            caption = (
                "Экспорт записей в формате CSV (открывается в Excel)."
                if lang == "ru"
                else "Bookings export in CSV format (open in Excel)."
            )
            await message.reply_document(document=tmp_path.read_bytes(), filename=tmp_path.name, caption=caption)
            return STATE_MENU

        # simple text export
        text_lines = [
            "Последние записи:" if lang == "ru" else "Recent bookings:",
        ]
        for b in db.list_bookings(limit=50):
            text_lines.append(
                f"#{b.id} {b.date_iso} {b.time_hm} | {b.service_name} | {b.price} | {b.telegram_name} ({b.user_id}) | {b.status}"
            )
        await message.reply_text(
            "\n".join(text_lines) if len(text_lines) > 1 else "Нет записей." if lang == "ru" else "No bookings."
        )
        return STATE_MENU

    conv = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            CommandHandler("help", help_cmd),
        ],
        states={
            STATE_MENU: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, menu_message),
                CallbackQueryHandler(services_callback),
                CommandHandler("help", help_cmd),
            ],
            STATE_BOOK_SERVICE: [
                CallbackQueryHandler(services_callback),
                MessageHandler(filters.TEXT & ~filters.COMMAND, menu_message),
            ],
            STATE_BOOK_DATE: [
                CallbackQueryHandler(services_callback),
            ],
            STATE_BOOK_TIME: [
                CallbackQueryHandler(services_callback),
            ],
            STATE_BOOK_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, confirm_booking),
            ],
            STATE_BOOK_PHONE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, confirm_phone),
            ],
        },
        fallbacks=[
            CommandHandler("start", start),
            CommandHandler("help", help_cmd),
        ],
        name="booking_conversation",
        persistent=False,
    )

    return [
        conv,
        CommandHandler("admin", admin_cmd),
    ]


def _find_service(cfg: Config, service_id: str) -> Service | None:
    for s in cfg.services:
        if s.id == service_id:
            return s
    return None


def _build_summary_text(cfg: Config, service: Service, d: date, hhmm: str, lang: str) -> str:
    title = service.ru_name if lang == "ru" else service.name
    date_str = format_date_ddmmyyyy(d)
    if lang == "ru":
        return f"Проверьте данные:\n\nУслуга: {title}\nДата: {date_str}\nВремя: {hhmm}\nЦена: {service.price}\n\nКонтакты:\n{cfg.contacts_phone}\n{cfg.contacts_address}"
    return (
        f"Please confirm:\n\nService: {title}\nDate: {date_str}\nTime: {hhmm}\nPrice: {service.price}\n\nContacts:\n"
        f"{cfg.contacts_phone}\n{cfg.contacts_address}"
    )


def _build_summary_text_simple(service_name: str, d: date, hhmm: str, price: str, client_name: str, phone: str, lang: str) -> str:
    date_str = format_date_ddmmyyyy(d)
    if lang == "ru":
        return (
            "Ваша запись подтверждена:\n\n"
            f"Имя: {client_name}\n"
            f"Телефон: {phone}\n"
            f"Услуга: {service_name}\nДата: {date_str}\nВремя: {hhmm}\nЦена: {price}"
        )
    return (
        "Your booking is confirmed:\n\n"
        f"Name: {client_name}\n"
        f"Phone: {phone}\n"
        f"Service: {service_name}\nDate: {date_str}\nTime: {hhmm}\nPrice: {price}"
    )


async def _notify_admins(app: Application, cfg: Config, text: str) -> None:
    if not cfg.admin_chat_ids:
        return
    for chat_id in cfg.admin_chat_ids:
        try:
            await app.bot.send_message(chat_id=chat_id, text=f"[NEW BOOKING]\n{text}")
        except Exception:
            logger.exception("Failed to notify admin %s", chat_id)


async def _reminder_job(context: CallbackContext) -> None:
    data = context.job.data or {}
    chat_id = data.get("chat_id")
    if not chat_id:
        return
    service_name = data.get("service_name", "")
    date_iso = data.get("date_iso", "")
    time_hm = data.get("time_hm", "")
    price = data.get("price", "")
    lang = data.get("lang", "ru")
    try:
        d = iso_to_date(date_iso)
    except Exception:
        return
    text = _build_reminder_text(service_name, d, time_hm, price, lang)
    try:
        await context.bot.send_message(chat_id=chat_id, text=text)
    except Exception:
        logger.exception("Failed to send reminder to %s", chat_id)


async def _schedule_reminder(
    context: CallbackContext,
    cfg: Config,
    service_name: str,
    d: date,
    time_hm: str,
    price: str,
    chat_id: int,
    lang: str,
) -> None:
    tz_now = now_in_tz(cfg.timezone)
    hh, mm = map(int, time_hm.split(":"))
    appt_dt = cfg_timezone_local(dt=datetime(d.year, d.month, d.day, hh, mm), tz_name=cfg.timezone)
    remind_dt = appt_dt - timedelta(days=1)
    if remind_dt <= tz_now:
        # слишком поздно ставить напоминание
        return
    context.application.job_queue.run_once(
        _reminder_job,
        when=remind_dt,
        data={
            "chat_id": chat_id,
            "service_name": service_name,
            "date_iso": d.isoformat(),
            "time_hm": time_hm,
            "price": price,
            "lang": lang,
        },
    )


def cfg_timezone_local(dt: datetime, tz_name: str) -> datetime:
    """Return timezone-aware datetime in given TZ (naive dt is treated as that TZ)."""
    # we already know tz_name is valid from config load
    from pytz import timezone

    tz = timezone(tz_name)
    return tz.localize(dt)


def _build_reminder_text(service_name: str, d: date, hhmm: str, price: str, lang: str) -> str:
    date_str = format_date_ddmmyyyy(d)
    if lang == "ru":
        return (
            f"Напоминание: вы записаны на завтра.\n\n"
            f"Услуга: {service_name}\nДата: {date_str}\nВремя: {hhmm}\nЦена: {price}"
        )
    return (
        f"Reminder: you have an appointment tomorrow.\n\n"
        f"Service: {service_name}\nDate: {date_str}\nTime: {hhmm}\nPrice: {price}"
    )

