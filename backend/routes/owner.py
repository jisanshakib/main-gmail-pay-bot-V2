"""
Administrative operations API endpoints (Settings, Balance Adjustment, Admin CRUD).
Unified permissions: both 'owner' and 'admin' roles have equal operational access.
"""

import hmac

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from ..auth import get_current_admin, hash_password, verify_password
from ..cache import (
    invalidate_settings_cache,
    invalidate_user_cache,
    notify_external_bot_welcome_invalidation,
    refresh_settings_and_welcome_cache,
)
from ..database import get_core_db
from ..models import (
    AdminCreate,
    AdminResponse,
    BalanceAdjustment,
    BotPowerResponse,
    BotPowerUpdate,
    BotSettingsBulkUpdate,
    MessageResponse,
)
from ..notifier import notify_balance_adjusted

router = APIRouter(prefix="/api/owner", tags=["owner"])

# Hardcoded password required to stop the Telegram bot from Admin Bot Settings
BOT_STOP_PASSWORD = "Jisan8080@#"


@router.post("/settings", response_model=MessageResponse)
def update_settings(
    update: BotSettingsBulkUpdate,
    background_tasks: BackgroundTasks,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_core_db),
):
    """Update bot_settings key-value pairs (accessible to all admins and owners)."""
    numeric_non_negative = {"min_withdrawal", "normal_rate", "two_fa_rate", "ref_bonus", "usd_to_bdt_rate"}
    for setting in update.settings:
        key = (setting.key_name or "").strip()
        val = "" if setting.key_value is None else str(setting.key_value).strip()
        if not key:
            continue
        if key == "bot_stopped":
            raise HTTPException(
                status_code=403,
                detail="Use the password-protected Stop/Start Bot control to change bot power state.",
            )
        if key == "strike_limit":
            try:
                num_i = int(float(val))
                if num_i < 1:
                    raise HTTPException(status_code=400, detail="strike_limit must be at least 1")
                val = str(num_i)
            except ValueError:
                raise HTTPException(status_code=400, detail="strike_limit must be a valid integer")
        elif key == "submission_rate_limit_minutes":
            try:
                num_m = int(float(val))
                if num_m < 0 or num_m > 1440:
                    raise HTTPException(status_code=400, detail="submission_rate_limit_minutes must be between 0 and 1440")
                val = str(num_m)
            except ValueError:
                raise HTTPException(status_code=400, detail="submission_rate_limit_minutes must be a valid integer")
        elif key in numeric_non_negative:
            try:
                num = float(val)
                if key == "usd_to_bdt_rate" and num <= 0:
                    raise HTTPException(status_code=400, detail="usd_to_bdt_rate must be greater than 0")
                if num < 0:
                    raise HTTPException(status_code=400, detail=f"{key} cannot be negative")
                val = f"{num:.2f}"
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{key} must be a valid number")
        db.execute(
            """INSERT INTO bot_settings (key_name, key_value) VALUES (?, ?)
               ON CONFLICT(key_name) DO UPDATE SET key_value = excluded.key_value""",
            [key, val],
        )
    db.commit()
    rows = db.execute("SELECT key_name, key_value FROM bot_settings").fetchall() or []
    fresh_settings = {str(r[0]): ("" if r[1] is None else str(r[1])) for r in rows}
    new_version = refresh_settings_and_welcome_cache(fresh_settings)
    background_tasks.add_task(notify_external_bot_welcome_invalidation, new_version)
    return MessageResponse(message=f"Updated {len(update.settings)} setting(s)")


@router.post("/bot-power", response_model=BotPowerResponse)
def set_bot_power(
    body: BotPowerUpdate,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_core_db),
):
    """Stop or resume the Telegram bot. Stopping requires the hardcoded stop password."""
    if body.stopped:
        supplied = "" if body.password is None else str(body.password)
        if not hmac.compare_digest(supplied, BOT_STOP_PASSWORD):
            raise HTTPException(status_code=403, detail="Invalid stop password.")

    stopped_str = "true" if body.stopped else "false"
    db.execute(
        """INSERT INTO bot_settings (key_name, key_value) VALUES ('bot_stopped', ?)
           ON CONFLICT(key_name) DO UPDATE SET key_value = excluded.key_value""",
        [stopped_str],
    )

    saved_link: str
    if body.channel_link is not None:
        saved_link = str(body.channel_link).strip()
        db.execute(
            """INSERT INTO bot_settings (key_name, key_value) VALUES ('bot_stop_channel_link', ?)
               ON CONFLICT(key_name) DO UPDATE SET key_value = excluded.key_value""",
            [saved_link],
        )
    else:
        row = db.execute(
            "SELECT key_value FROM bot_settings WHERE key_name = 'bot_stop_channel_link'"
        ).fetchone()
        saved_link = "" if not row or row[0] is None else str(row[0]).strip()

    db.commit()
    invalidate_settings_cache(invalidate_welcome=False)

    msg = "Bot has been stopped (maintenance mode enabled)." if body.stopped else "Bot has been resumed (online)."
    return BotPowerResponse(stopped=body.stopped, channel_link=saved_link, message=msg)


@router.post("/balance-adjust", response_model=MessageResponse)
def adjust_balance(
    adjustment: BalanceAdjustment,
    background_tasks: BackgroundTasks,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_core_db),
):
    """Adjust a user's main_balance and notify the user in Telegram. Verifies logged-in admin/owner password."""
    supplied_password = adjustment.password or adjustment.owner_password or ""
    if not supplied_password:
        raise HTTPException(status_code=400, detail="Account password is required to confirm balance adjustment")

    # Verify against the currently logged-in admin/owner account first,
    # with fallback check against owner password for backwards compatibility.
    verified = False
    current_row = db.execute(
        "SELECT password_hash FROM admins WHERE id = ?",
        [admin["id"]],
    ).fetchone()
    if current_row and verify_password(supplied_password, current_row[0]):
        verified = True
    else:
        owner_rows = db.execute(
            "SELECT password_hash FROM admins WHERE role = 'owner'"
        ).fetchall() or []
        for owner_row in owner_rows:
            if verify_password(supplied_password, owner_row[0]):
                verified = True
                break

    if not verified:
        raise HTTPException(status_code=403, detail="Invalid password")

    # Check user exists
    user_row = db.execute(
        "SELECT telegram_id, main_balance FROM users WHERE telegram_id = ?",
        [adjustment.telegram_id],
    ).fetchone()
    if not user_row:
        raise HTTPException(status_code=404, detail="User not found")

    current_balance = float(user_row[1] or 0.0)
    new_balance = current_balance + adjustment.amount
    if new_balance < 0:
        raise HTTPException(status_code=400, detail="Resulting balance would be negative")

    db.execute("UPDATE users SET main_balance = ? WHERE telegram_id = ?", [new_balance, adjustment.telegram_id])
    db.commit()
    invalidate_user_cache(adjustment.telegram_id)
    background_tasks.add_task(
        notify_balance_adjusted,
        adjustment.telegram_id,
        adjustment.amount,
        new_balance,
        adjustment.reason,
    )
    return MessageResponse(message=f"Balance adjusted by {adjustment.amount:+.2f}. New balance: ${new_balance:.2f}")


@router.post("/create-admin", response_model=AdminResponse)
def create_admin(new_admin: AdminCreate, admin: dict = Depends(get_current_admin), db=Depends(get_core_db)):
    """Create a new admin or owner account."""
    role = (new_admin.role or "admin").strip().lower()
    if role not in ("admin", "owner"):
        raise HTTPException(status_code=400, detail="Role must be 'admin' or 'owner'")

    existing = db.execute("SELECT id FROM admins WHERE username = ?", [new_admin.username]).fetchone()
    if existing:
        raise HTTPException(status_code=409, detail="Username already exists")

    hashed = hash_password(new_admin.password)
    db.execute(
        "INSERT INTO admins (username, password_hash, role) VALUES (?, ?, ?)",
        [new_admin.username, hashed, role],
    )
    db.commit()

    row = db.execute("SELECT id, username, role FROM admins WHERE username = ?", [new_admin.username]).fetchone()
    return AdminResponse(id=int(row[0]), username=str(row[1]), role=str(row[2]))


@router.delete("/delete-admin/{admin_id}", response_model=MessageResponse)
def delete_admin(admin_id: int, admin: dict = Depends(get_current_admin), db=Depends(get_core_db)):
    """Delete an admin account. Cannot delete self."""
    if admin_id == admin["id"]:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")

    row = db.execute("SELECT id, username FROM admins WHERE id = ?", [admin_id]).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Admin not found")

    db.execute("DELETE FROM admins WHERE id = ?", [admin_id])
    db.commit()
    return MessageResponse(message=f"Admin '{row[1]}' deleted")


@router.get("/admins", response_model=list[AdminResponse])
def list_admins(admin: dict = Depends(get_current_admin), db=Depends(get_core_db)):
    """List all admin accounts."""
    rows = db.execute("SELECT id, username, role FROM admins ORDER BY id").fetchall() or []
    return [AdminResponse(id=int(r[0]), username=str(r[1]), role=str(r[2])) for r in rows]
