from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional


class BookingConflictError(Exception):
    """Raised when trying to create a booking for an already taken slot."""


@dataclass(frozen=True)
class Booking:
    id: int
    user_id: int
    telegram_name: str
    client_name: str
    phone: str
    service_id: str
    service_name: str
    date_iso: str  # YYYY-MM-DD
    time_hm: str  # HH:MM (24h)
    price: str  # e.g. "25 BYN"
    status: str  # e.g. "confirmed"
    created_at_iso: str  # ISO8601 UTC/local, depends on caller


class Database:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_schema(self) -> None:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bookings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    telegram_name TEXT NOT NULL,
                    client_name TEXT NOT NULL DEFAULT '',
                    phone TEXT NOT NULL DEFAULT '',
                    service_id TEXT NOT NULL,
                    service_name TEXT NOT NULL,
                    date_iso TEXT NOT NULL,
                    time_hm TEXT NOT NULL,
                    price TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at_iso TEXT NOT NULL
                );
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_slot
                ON bookings(date_iso, time_hm)
                WHERE status IN ('confirmed', 'pending');
                """
            )

            # simple migration: ensure client_name column exists
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(bookings)").fetchall()}
            if "client_name" not in cols:
                conn.execute("ALTER TABLE bookings ADD COLUMN client_name TEXT NOT NULL DEFAULT '';")
            if "phone" not in cols:
                conn.execute("ALTER TABLE bookings ADD COLUMN phone TEXT NOT NULL DEFAULT '';")

    def create_booking(
        self,
        *,
        user_id: int,
        telegram_name: str,
        service_id: str,
        service_name: str,
        client_name: str,
        phone: str,
        date_iso: str,
        time_hm: str,
        price: str,
        status: str = "confirmed",
        created_at: Optional[datetime] = None,
    ) -> int:
        created_at_iso = (created_at or datetime.utcnow()).isoformat(timespec="seconds") + "Z"
        with self._connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO bookings (
                        user_id, telegram_name, client_name, phone, service_id, service_name,
                        date_iso, time_hm, price, status, created_at_iso
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        telegram_name,
                        client_name,
                        phone,
                        service_id,
                        service_name,
                        date_iso,
                        time_hm,
                        price,
                        status,
                        created_at_iso,
                    ),
                )
            except sqlite3.IntegrityError as exc:
                # likely hit unique index on (date_iso, time_hm)
                raise BookingConflictError(
                    f"Slot already booked for {date_iso} {time_hm}"
                ) from exc
            return int(cur.lastrowid)

    def list_bookings(self, *, limit: int = 200) -> list[Booking]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, user_id, telegram_name, client_name, service_id, service_name,
                       date_iso, time_hm, price, status, created_at_iso
                FROM bookings
                ORDER BY date_iso DESC, time_hm DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._row_to_booking(r) for r in rows]

    def list_bookings_for_date(self, *, date_iso: str) -> list[Booking]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, user_id, telegram_name, client_name, service_id, service_name,
                       date_iso, time_hm, price, status, created_at_iso
                FROM bookings
                WHERE date_iso = ? AND status IN ('confirmed', 'pending')
                ORDER BY time_hm ASC, id ASC
                """,
                (date_iso,),
            ).fetchall()
        return [self._row_to_booking(r) for r in rows]

    def get_booked_times_for_date(self, *, date_iso: str) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT time_hm
                FROM bookings
                WHERE date_iso = ? AND status IN ('confirmed', 'pending')
                """,
                (date_iso,),
            ).fetchall()
        return {str(r["time_hm"]) for r in rows}

    def export_txt(self, *, out_path: str | Path, limit: int = 1000) -> str:
        bookings = self.list_bookings(limit=limit)
        out_path = str(out_path)
        lines: list[str] = []
        for b in bookings:
            lines.append(
                f"#{b.id} | {b.date_iso} {b.time_hm} | {b.service_name} | {b.price} | "
                f"{b.telegram_name} ({b.user_id}) | {b.status} | {b.created_at_iso}"
            )
        Path(out_path).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return out_path

    def export_csv(self, *, out_path: str | Path, limit: int = 5000) -> str:
        bookings = self.list_bookings(limit=limit)
        out_path = str(out_path)
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(
                [
                    "id",
                    "user_id",
                    "telegram_name",
                    "client_name",
                    "phone",
                    "service_id",
                    "service_name",
                    "date_iso",
                    "time_hm",
                    "price",
                    "status",
                    "created_at_iso",
                ]
            )
            for b in bookings:
                w.writerow(
                    [
                        b.id,
                        b.user_id,
                        b.telegram_name,
                        b.client_name,
                        b.phone,
                        b.service_id,
                        b.service_name,
                        b.date_iso,
                        b.time_hm,
                        b.price,
                        b.status,
                        b.created_at_iso,
                    ]
                )
        return out_path

    @staticmethod
    def _row_to_booking(r: sqlite3.Row) -> Booking:
        return Booking(
            id=int(r["id"]),
            user_id=int(r["user_id"]),
            telegram_name=str(r["telegram_name"]),
            client_name=str(r["client_name"]),
            phone=str(r["phone"]) if "phone" in r.keys() else "",
            service_id=str(r["service_id"]),
            service_name=str(r["service_name"]),
            date_iso=str(r["date_iso"]),
            time_hm=str(r["time_hm"]),
            price=str(r["price"]),
            status=str(r["status"]),
            created_at_iso=str(r["created_at_iso"]),
        )

