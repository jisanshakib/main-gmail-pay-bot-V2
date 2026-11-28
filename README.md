# Gmail Bot System

A production-ready Gmail account management system with a Telegram bot interface, FastAPI backend, dual Turso SQLite databases, and a PyQt6 Windows desktop admin panel.

## Architecture

```
┌──────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  Telegram    │     │   FastAPI         │     │  Turso SQLite   │
│  Bot (User)  │────▶│   Backend API     │────▶│  (Edge DBs)     │
│  Aiogram 3   │     │   Render/Railway  │     │  core_db        │
└──────────────┘     │                   │     │  gmail_db       │
                     │   /api/bot/*      │     └─────────────────┘
┌──────────────┐     │   /api/admin/*    │
│  Desktop App │────▶│   /api/owner/*    │
│  PyQt6       │     │                   │
│  (Admin/Own) │     └──────────────────┘
└──────────────┘
```

## Components

### 1. Backend API (`backend/`)
- **FastAPI** REST API with JWT authentication
- Dual Turso SQLite database connections (core_db + gmail_db)
- Routes: bot-facing, admin, owner-only
- Business logic: 3-strike rule, anti-duplicate, withdrawal refunds

### 2. Telegram Bot (`bot/`)
- **Aiogram 3.x** with FSM for multi-step flows
- Dynamic landing page from bot_settings
- Task assignment, submission, withdrawal workflows
- Ban/strike middleware

### 3. Desktop Admin Panel (`desktop/`)
- **PyQt6** Windows application with dark theme
- Role-based UI (admin vs owner)
- Submissions review (Normal & 2FA tabs)
- User management, Gmail pool, withdrawals, settings

## Setup

### Prerequisites
- Python 3.11+
- Turso account with two databases created
- Telegram Bot Token from @BotFather

### Environment Variables
Copy `.env.example` to `.env` and fill in your values.

### Backend
```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload
```

### Telegram Bot
```bash
cd bot
pip install -r requirements.txt
python main.py
```

### Desktop App
```bash
cd desktop
pip install -r requirements.txt
python main.py
```

## Deployment (Render)

1. Push to GitHub
2. Connect repo to Render
3. Use `render.yaml` for auto-configuration
4. Set environment variables in Render dashboard
5. Set webhook URL to `https://your-app.onrender.com/webhook`

## Database Schema

### core_db
- `users` — Telegram users with balances and stats
- `admins` — Admin/owner accounts with bcrypt passwords
- `bot_settings` — Key-value configuration
- `withdrawals` — Withdrawal requests and status

### gmail_db
- `gmail_pool` — Unassigned generated credentials
- `submissions` — User-submitted accounts with review status

## Business Rules

1. **3-Strike Rule**: Every 3rd rejected submission triggers a 24-hour block
2. **Anti-Duplicate**: Unique email constraints prevent re-submission
3. **Withdrawal Refund**: Rejected withdrawals auto-refund to main_balance
4. **Owner Password Guard**: Balance adjustments require owner password verification
5. **Separated Queues**: Normal and 2FA submissions managed in separate tabs
