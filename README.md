# ZONENOXBOT

**Intelligent Telegram Media Search, TV Series Indexing & Automated File Delivery Platform**

ZONENOXBOT is a 100% **FREE** production-ready Telegram bot built with **Python 3.12+**, **aiogram 3.x**, **MongoDB**, **Redis**, and **RapidFuzz**. It indexes authorized media from Telegram channels and groups and provides accurate, typo-tolerant, season- and episode-aware search and automated file delivery.

---

## Features

- **Intelligent Search Engine**: Understands typos (`bigg bosss`), missing/extra spaces (`biggboss`), abbreviations (`s20 ep1`, `s20 e01`, `s2`), trailing season numbers (`big boss 20`), and multi-part franchises (`kgf chaptr 2`).
- **Strict Season & Episode Isolation**: Season 20 Episode 1 is never confused with Season 19 Episode 1 or Season 2.
- **Dynamic Paginated Browsers**: Season Browser and Episode Browser paginate dynamically in pages of 20 without hardcoded upper limits.
- **9-Category Combined Filters**: Filter by Language, Year, Quality, Category, Season, Episode, File Size, Format, and Source—backed by live database distinct values.
- **Authorized Source Management & Auto-Indexing**: Connect multiple channels/groups, auto-index new `channel_post` media, or run Pyrogram bulk indexing.
- **Force Join, RBAC Admin & Super Admin Panels**: Granular backend-enforced permissions, maintenance mode, system health, trending, and rate-limited broadcasts.
- **Group Search & Inline Mode**: Supports `@ZONENOXBOT <query>` in groups and inline queries anywhere.

---

## BotFather Setup

1. Open `@BotFather` on Telegram and send `/newbot`.
2. Set the bot name to `ZONENOXBOT` and choose a username ending in `bot` (e.g., `ZONENOXBOT`).
3. Copy the HTTP API token into `.env` as `BOT_TOKEN`.
4. Enable Inline Mode in `@BotFather` (`/setinline`) so inline search works.
5. Set bot commands via `/setcommands`:
   ```
   start - Start ZONENOXBOT
   account - View your free account details
   help - Search & usage guide
   admin - Open Admin Panel
   superadmin - Open Super Admin Panel
   ```

## Super Admin Setup

1. Get your numeric Telegram User ID (e.g., via `@userinfobot`).
2. Add it to `.env`:
   ```env
   SUPER_ADMIN_IDS=123456789
   ```
3. Start the bot and send `/superadmin` to open the Super Admin dashboard.

## Connecting Source Channels

1. Add the bot as an **Administrator** (with permission to read messages) to your authorized source channel/group.
2. Open `/superadmin` → **📡 Source Management** → **➕ Add Source**.
3. Send the channel ID (e.g. `-1001234567890`) or `@username`.
4. New media posted to enabled sources is indexed automatically. For historical bulk indexing, set `API_ID`, `API_HASH`, and `PYROGRAM_SESSION_STRING` in `.env`.

---

## VPS Deployment (Docker Compose)

```bash
cp .env.example .env
# Edit .env with your BOT_TOKEN, SUPER_ADMIN_IDS, etc.
docker compose up -d --build
docker compose logs -f bot
```

## Running Tests Locally

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -v
```

---

## Troubleshooting

- **Bot does not respond in channels/groups**: Verify the bot is added as an admin in source channels, and `BOT_USERNAME` in `.env` matches your bot's actual username without `@`.
- **Redis connection failed**: The bot automatically falls back to an in-memory session/rate-limit store if Redis is unreachable, though Redis is recommended for production persistence.
- **MongoDB connection timeout**: Ensure `MONGO_URI` is reachable (`mongodb://mongo:27017` inside Docker Compose, `mongodb://localhost:27017` locally).
