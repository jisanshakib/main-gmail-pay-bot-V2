# Gmail Bot System

A Gmail account task management system with an embedded Aiogram 3 Telegram bot, FastAPI backend deployed on **Render**, persistent **Supabase (PostgreSQL)** database, and a PyQt6 Windows desktop admin panel.

## Architecture

```
┌──────────────┐     ┌──────────────────────────┐     ┌───────────────────────┐
│  Telegram    │────▶│  Render Web Service      │────▶│  Supabase PostgreSQL  │
│  Users       │     │  FastAPI + Aiogram 3 Bot │     │  (DATABASE_URL)       │
└──────────────┘     │                          │     │                       │
                     │  /webhook (Telegram)     │     │  users, admins,       │
┌──────────────┐     │  /health                 │     │  bot_settings,        │
│  Desktop App │────▶│  /api/bot/*              │     │  withdrawals,         │
│  PyQt6       │     │  /api/admin/*            │     │  recovery_emails,     │
│  (Admin/Own) │     │  /api/owner/*            │     │  submissions          │
└──────────────┘     └──────────────────────────┘     └───────────────────────┘
```

## Components

1. **Unified Render Service (`backend/` + `bot/`)**:
   - Single FastAPI process (`python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`) hosts both the REST API and the Telegram bot `/webhook`.
   - Zero local file storage (100% safe for Render's ephemeral filesystem).
   - Automatic schema creation and migrations on startup.
2. **Supabase PostgreSQL (`DATABASE_URL`)**:
   - Stores all persistent data: users, admins/roles, bot settings (including `min_withdrawal`, `usd_to_bdt_rate`, and `strike_limit`), withdrawals, persistent recovery Gmail addresses (`recovery_emails`), and submissions.
   - Automatically enables `sslmode=require` and TCP keepalives for Supabase pooler connections.
3. **Standalone Desktop Admin Panel (`..\desktop-app\`)**:
   - Kept completely separate at the top level (`C:\New folder\New folder\desktop-app`) outside `gmail-bot-system/`.
   - PyQt6 Binance-themed admin panel (Dark & Light mode) with unified Admin & Owner permissions, persistent Recovery Emails management, Minimum Withdrawal & USD-to-BDT controls, 5-strike auto-ban visibility, one-click clipboard copy, and Render `/health` connection testing.

## Deploying on Render + Supabase

1. **Create a Supabase project** and copy the **Connection Pooler URI** (Session or Transaction pooler — IPv4 compatible with Render):
   ```
   postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres?sslmode=require
   ```
2. **Deploy `gmail-bot-system` on Render** (using `render.yaml` Blueprint or a Python Web Service):
   - **Build Command**: `pip install --upgrade pip && pip install -r requirements.txt`
   - **Start Command**: `python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path**: `/health`
3. **Set Environment Variables in Render**:
   - `DATABASE_URL` — Supabase PostgreSQL connection URI
   - `BOT_TOKEN` — Telegram Bot token from `@BotFather`
   - `SECRET_KEY` — Strong random JWT secret
   - `WEBHOOK_SECRET` — Random secret token for Telegram webhook verification (optional, recommended)
   - `WEBHOOK_URL` — Optional (`https://<your-service>.onrender.com/webhook`; auto-derived from Render's `RENDER_EXTERNAL_URL` if left blank)
   - `INITIAL_OWNER_USERNAME` & `INITIAL_OWNER_PASSWORD` — Optional; auto-creates your first owner login on first boot
4. **Connect the Desktop App**:
   - Edit `.env` next to `GmailBotAdmin.exe` (or enter the URL on the Login screen):
     ```
     SERVER_URL=https://<your-service>.onrender.com
     ```
   - Click **🔌 Test** on the Login window to verify Render API + Supabase DB health, then sign in.
