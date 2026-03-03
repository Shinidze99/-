## Telegram Booking Bot (Belarus / Minsk)

Production-ready template for a service business Telegram bot built with `python-telegram-bot` (v21+), tuned for Belarus (Minsk timezone, BYN, Russian UI with EN toggle).

### 1. Local setup

1. **Create a bot in BotFather**

   - In Telegram, talk to `@BotFather` → `/newbot` → follow steps.
   - Copy the **HTTP API token**.

2. **Clone / copy this project**

   Place the `telegram_bot` folder on your machine, then in a terminal:

   ```bash
   cd telegram_bot
   ```

3. **Create virtualenv (recommended)**

   ```bash
   python -m venv .venv
   .venv\Scripts\activate   # Windows PowerShell / CMD
   # source .venv/bin/activate  # Linux / macOS
   ```

4. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

5. **Configure the bot**

   Open `config.json` and set:

   - `bot_token`: your token from BotFather.
   - `timezone`: normally `"Europe/Minsk"`.
   - `business`: name, welcome text, logo URL.
   - `contacts`: Belarusian phone (`+375 XX XXX-XX-XX`), email, address, Instagram.
   - `services`: list of services with prices in BYN, RU/EN names and descriptions, optional images.
   - `working_hours`: working intervals by day + `time_step` and `max_days_ahead`.
   - `admin_password`: password for `/admin` command.
   - `admin_chat_ids`: array of Telegram chat IDs that receive booking notifications.

6. **Run the bot (polling mode)**

   ```bash
   python -m telegram_bot.bot
   ```

   Or, if you prefer direct file execution:

   ```bash
   python bot.py
   ```

   Then open Telegram, find your bot, and send `/start`.

### 2. User flow (summary)

- `/start`:
  - Russian welcome text from `config.json`.
  - Reply keyboard: `Услуги & Цены`, `Запись`, `Контакты`, `Помощь`, `EN / RU`.
- **Services & Prices**:
  - Inline keyboard with services (`<name>: <price>`).
  - Selecting a service shows details (RU/EN name, price, description, optional image) and a **"Выбрать дату"** button for booking.
- **Booking**:
  1. Choose service.
  2. Choose date from inline calendar (next `max_days_ahead` days, Minsk TZ).
  3. Choose time slot (generated from `working_hours`, 30 min default, 24h format; existing bookings are marked and blocked).
  4. Confirm by sending `OK` (or `ОК` / `да` / `yes`) → user gets a confirmation; admins get a notification.
- **Contacts**:
  - Shows phone, email, address, Instagram from config.
- **Admin**:
  - `/admin <password>` → returns recent bookings in text format.

### 3. Data storage

- SQLite database file (`bot.db` by default, configurable via `--db`).
- Table `bookings` keeps:
  - `user_id`, `telegram_name`, `service_id`, `service_name`,
  - `date_iso` (`YYYY-MM-DD`), `time_hm` (`HH:MM`),
  - `price`, `status`, `created_at_iso`.
- Unique index prevents double-booking the same date/time for confirmed/pending bookings.

### 4. Webhook deployment (Render / Heroku-like)

1. **Set environment variables** on the platform:

   - `BOT_TOKEN` – your BotFather token (optional if you keep it in `config.json`, but recommended).
   - `WEBHOOK_URL` – your public HTTPS URL, e.g. `https://your-app.onrender.com/`.
   - `PORT` – port assigned by the platform (Render/Heroku set this automatically).

2. **Use the Procfile**

   Platform will run:

   ```bash
   web: python -m telegram_bot.bot --webhook
   ```

   `bot.py` will:

   - Read `config.json`.
   - Create SQLite DB.
   - Register handlers.
   - Set webhook to `WEBHOOK_URL`.

3. **Deploy**

   - Push code to the platform.
   - Create a web service using this repo.
   - Set environment variables and deploy.

### 5. Customization notes

- All business-specific values are in `config.json`.
- To add new services, just extend the `services` array.
- To block a day (e.g., closed Sunday), set that weekday’s array to `[]` in `working_hours`.
- To test admin notifications, add your own chat ID to `admin_chat_ids` and make a test booking.

