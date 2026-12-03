"""
Admin panel API endpoints.
Protected by JWT authentication. Admins and Owners have unified operational rights.
"""

import csv
import io
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from ..auth import create_access_token, get_current_admin, verify_password
from ..cache import (
    get_cached_settings,
    invalidate_settings_cache,
    invalidate_user_cache,
    notify_external_bot_welcome_invalidation,
    refresh_settings_and_welcome_cache,
    set_cached_settings,
)
from ..database import ensure_gmail_schema, get_core_db, get_gmail_db
from ..imap_verifier import mask_app_password, validate_app_password, verify_imap_credentials
from ..models import (
    AdminLogin,
    BotSettingsBulkUpdate,
    DashboardStats,
    ExportRequest,
    GmailPoolBulkUpload,
    GmailPoolResponse,
    MessageResponse,
    PasswordVaultCreate,
    PasswordVaultResponse,
    PasswordVaultUpdate,
    RecoveryEmailAppPasswordUpdate,
    RecoveryEmailBulkUpload,
    RecoveryEmailHealthResponse,
    RecoveryEmailResponse,
    RecoveryEmailToggle,
    SubmissionAction,
    SubmissionResponse,
    TokenResponse,
    UserBanAction,
    UserResponse,
    WithdrawalAction,
    WithdrawalResponse,
)
from ..notifier import (
    notify_ban_status,
    notify_referral_bonus,
    notify_submission_approved,
    notify_submission_rejected,
    notify_withdrawal_approved,
    notify_withdrawal_rejected,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])

DEFAULT_STRIKE_LIMIT = 5
DEFAULT_REF_BONUS = 0.10


def _get_ref_bonus(conn) -> float:
    """Read active referral bonus (USD) from short-TTL settings cache or DB (default $0.10)."""
    try:
        cached = get_cached_settings()
        if cached and cached.get("ref_bonus") not in (None, ""):
            val = float(str(cached["ref_bonus"]).strip())
            if val >= 0:
                return val
    except Exception:
        pass
    try:
        row = conn.execute("SELECT key_value FROM bot_settings WHERE key_name = 'ref_bonus'").fetchone()
        if row and row[0] is not None and str(row[0]).strip() != "":
            val = float(str(row[0]).strip())
            if val >= 0:
                return val
    except Exception:
        pass
    return DEFAULT_REF_BONUS


def _get_strike_limit(conn) -> int:
    """Read configurable consecutive-strike auto-ban limit from short-TTL settings cache or DB (default 5)."""
    try:
        cached = get_cached_settings()
        if cached and cached.get("strike_limit") not in (None, ""):
            val = int(float(str(cached["strike_limit"]).strip()))
            if val >= 1:
                return val
    except Exception:
        pass
    try:
        row = conn.execute("SELECT key_value FROM bot_settings WHERE key_name = 'strike_limit'").fetchone()
        if row and row[0] is not None and str(row[0]).strip() != "":
            val = int(float(str(row[0]).strip()))
            if val >= 1:
                return val
    except Exception:
        pass
    return DEFAULT_STRIKE_LIMIT


def _invalidate_bot_ban_cache(telegram_id: int) -> None:
    """Clear embedded Telegram bot's cached ban status immediately when ban state changes."""
    try:
        from bot.middleware import invalidate_ban_cache
        invalidate_ban_cache(telegram_id)
    except Exception:
        pass


def _safe_int(val, default: int = 0) -> int:
    try:
        return default if val is None else int(val)
    except (ValueError, TypeError):
        return default


def _safe_float(val, default: float = 0.0) -> float:
    try:
        if val is None or str(val).strip() == "":
            return default
        return float(val)
    except (ValueError, TypeError):
        return default


def _safe_str(val, default: str = "") -> str:
    return default if val is None else str(val)


def _safe_opt_str(val) -> Optional[str]:
    return None if val is None else str(val)


def _exec(conn, query: str, params: list | None = None):
    if params:
        return conn.execute(query, params)
    return conn.execute(query)


def _count(conn, query: str, params: list | None = None) -> int:
    row = _exec(conn, query, params).fetchone()
    return _safe_int(row[0], 0) if row else 0


@router.post("/login", response_model=TokenResponse)
def admin_login(creds: AdminLogin, db=Depends(get_core_db)):
    """Authenticate admin/owner and return JWT along with account identity."""
    row = db.execute(
        "SELECT id, username, password_hash, role FROM admins WHERE username = ?",
        [creds.username],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    admin_id, username, password_hash, role = row
    if not verify_password(creds.password, password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_access_token(data={"sub": str(admin_id), "username": username, "role": role})
    return TokenResponse(
        access_token=token,
        id=int(admin_id),
        username=str(username),
        role=str(role),
    )


# ── Submissions ──────────────────────────────────────────────────────────────

@router.get("/submissions", response_model=list[SubmissionResponse])
def list_submissions(
    type: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    admin: dict = Depends(get_current_admin),
    gmail=Depends(get_gmail_db),
):
    """List submissions with optional type and status filters. Defensive against schema/null issues."""
    ensure_gmail_schema(gmail)

    sub_type = (type or "").strip().lower()
    sub_status = (status or "").strip().lower()

    where_clauses = ["(LOWER(COALESCE(s.status, 'pending')) != 'pending' OR COALESCE(s.recovery_verified, 0) = 1)"]
    params: list = []
    if sub_type and sub_type != "all":
        where_clauses.append("LOWER(COALESCE(s.submission_type, 'normal')) = ?")
        params.append(sub_type)
    if sub_status and sub_status != "all":
        where_clauses.append("LOWER(COALESCE(s.status, 'pending')) = ?")
        params.append(sub_status)

    where_sql = " AND ".join(where_clauses)
    query = (
        "SELECT s.id, s.telegram_id, u.username, s.submission_type, s.email, s.password, "
        "s.recovery_email, s.secret_key_2fa, s.status, s.exported, s.submitted_at, "
        "COALESCE(s.recovery_verified, 0), s.recovery_verified_at, COALESCE(s.verification_status, 'unverified') "
        "FROM submissions s "
        "LEFT JOIN users u ON u.telegram_id = s.telegram_id "
        f"WHERE {where_sql} "
        "ORDER BY COALESCE(s.submitted_at, '') DESC, s.id DESC"
    )

    try:
        rows = _exec(gmail, query, params).fetchall() or []
        results: list[SubmissionResponse] = []
        for r in rows:
            results.append(
                SubmissionResponse(
                    id=_safe_int(r[0]),
                    telegram_id=_safe_int(r[1]),
                    username=_safe_opt_str(r[2]),
                    submission_type=_safe_str(r[3], "normal"),
                    email=_safe_str(r[4], ""),
                    password=_safe_str(r[5], ""),
                    recovery_email=_safe_opt_str(r[6]),
                    secret_key_2fa=_safe_opt_str(r[7]),
                    status=_safe_str(r[8], "pending"),
                    exported=bool(r[9]) if r[9] is not None else False,
                    submitted_at=_safe_opt_str(r[10]),
                    recovery_verified=bool(r[11]) if r[11] is not None else False,
                    recovery_verified_at=_safe_opt_str(r[12]),
                    verification_status=_safe_str(r[13], "unverified"),
                )
            )
        return results
    except Exception:
        gmail.rollback()
        # Fallback query in case a legacy table somehow lacks optional columns
        fallback_where = where_sql.replace("s.", "")
        fallback_query = (
            "SELECT id, telegram_id, submission_type, email, password, "
            "secret_key_2fa, status, submitted_at "
            f"FROM submissions WHERE {fallback_where} "
            "ORDER BY COALESCE(submitted_at, '') DESC, id DESC"
        )
        rows = _exec(gmail, fallback_query, params).fetchall() or []
        return [
            SubmissionResponse(
                id=_safe_int(r[0]),
                telegram_id=_safe_int(r[1]),
                username=None,
                submission_type=_safe_str(r[2], "normal"),
                email=_safe_str(r[3], ""),
                password=_safe_str(r[4], ""),
                recovery_email=None,
                secret_key_2fa=_safe_opt_str(r[5]),
                status=_safe_str(r[6], "pending"),
                exported=False,
                submitted_at=_safe_opt_str(r[7]),
            )
            for r in rows
        ]


@router.post("/submissions/{submission_id}/approve", response_model=MessageResponse)
def approve_submission(
    submission_id: int,
    background_tasks: BackgroundTasks,
    admin: dict = Depends(get_current_admin),
    core=Depends(get_core_db),
    gmail=Depends(get_gmail_db),
):
    """Approve a submission: credit balance, increment completed count, and notify user in Telegram."""
    row = gmail.execute(
        "SELECT id, telegram_id, submission_type, email, status FROM submissions WHERE id = ?",
        [submission_id],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Submission not found")
    _sub_id, telegram_id, submission_type, sub_email, sub_status = row
    if _safe_str(sub_status, "pending") != "pending":
        raise HTTPException(status_code=400, detail=f"Submission is already {sub_status}")

    sub_type_str = _safe_str(submission_type, "normal")
    rate_key = "normal_rate" if sub_type_str == "normal" else "two_fa_rate"
    rate_row = core.execute("SELECT key_value FROM bot_settings WHERE key_name = ?", [rate_key]).fetchone()
    rate = _safe_float(rate_row[0] if rate_row else None, 0.0)

    gmail.execute("UPDATE submissions SET status = 'approved' WHERE id = ?", [submission_id])
    gmail.commit()

    tg_id = _safe_int(telegram_id)
    bal_row = core.execute(
        """UPDATE users SET
            main_balance = COALESCE(main_balance, 0) + ?,
            pending_balance = CASE WHEN COALESCE(pending_balance, 0) >= ? THEN COALESCE(pending_balance, 0) - ? ELSE 0 END,
            total_completed_gmails = COALESCE(total_completed_gmails, 0) + 1,
            total_strikes = 0
        WHERE telegram_id = ?
        RETURNING main_balance""",
        [rate, rate, rate, tg_id],
    ).fetchone()
    core.commit()
    invalidate_user_cache(tg_id)

    new_balance = _safe_float(bal_row[0], 0.0) if bal_row else None

    # Atomic, idempotent one-time referral reward on the referred user's FIRST approved submission
    try:
        ref_claim = core.execute(
            """UPDATE users
               SET referral_rewarded = 1
               WHERE telegram_id = ?
                 AND referred_by IS NOT NULL
                 AND referred_by != telegram_id
                 AND COALESCE(referral_rewarded, 0) = 0
               RETURNING referred_by""",
            [tg_id],
        ).fetchone()
        if ref_claim and ref_claim[0] is not None:
            referrer_id = _safe_int(ref_claim[0])
            ref_bonus = _get_ref_bonus(core)
            if referrer_id > 0 and referrer_id != tg_id:
                ref_upd = core.execute(
                    """UPDATE users
                       SET main_balance = COALESCE(main_balance, 0) + ?,
                           qualified_referrals = COALESCE(qualified_referrals, 0) + 1,
                           referral_earnings = COALESCE(referral_earnings, 0) + ?
                       WHERE telegram_id = ? AND COALESCE(is_banned, 0) = 0
                       RETURNING main_balance""",
                    [ref_bonus, ref_bonus, referrer_id],
                ).fetchone()
                core.commit()
                invalidate_user_cache(referrer_id)
                if ref_upd is not None and ref_bonus > 0:
                    ref_new_balance = _safe_float(ref_upd[0], 0.0)
                    background_tasks.add_task(
                        notify_referral_bonus,
                        referrer_id,
                        tg_id,
                        ref_bonus,
                        ref_new_balance,
                    )
            else:
                core.commit()
    except Exception:
        try:
            core.rollback()
        except Exception:
            pass

    background_tasks.add_task(
        notify_submission_approved,
        tg_id,
        submission_id,
        sub_type_str,
        _safe_str(sub_email),
        rate,
        new_balance,
    )
    return MessageResponse(message=f"Submission {submission_id} approved")


@router.post("/submissions/{submission_id}/reject", response_model=MessageResponse)
def reject_submission(
    submission_id: int,
    background_tasks: BackgroundTasks,
    action: Optional[SubmissionAction] = Body(default=None),
    admin: dict = Depends(get_current_admin),
    core=Depends(get_core_db),
    gmail=Depends(get_gmail_db),
):
    """Reject a submission: deduct pending, increment consecutive strikes, auto-ban at strike_limit (default 5), and notify user."""
    row = gmail.execute(
        "SELECT id, telegram_id, submission_type, email, status FROM submissions WHERE id = ?",
        [submission_id],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Submission not found")
    _sub_id, telegram_id, submission_type, sub_email, sub_status = row
    if _safe_str(sub_status, "pending") != "pending":
        raise HTTPException(status_code=400, detail=f"Submission is already {sub_status}")

    sub_type_str = _safe_str(submission_type, "normal")
    rate_key = "normal_rate" if sub_type_str == "normal" else "two_fa_rate"
    rate_row = core.execute("SELECT key_value FROM bot_settings WHERE key_name = ?", [rate_key]).fetchone()
    rate = _safe_float(rate_row[0] if rate_row else None, 0.0)
    strike_limit = _get_strike_limit(core)

    gmail.execute("UPDATE submissions SET status = 'rejected' WHERE id = ?", [submission_id])
    gmail.commit()

    tg_id = _safe_int(telegram_id)
    core.execute(
        """UPDATE users SET
            total_strikes = COALESCE(total_strikes, 0) + 1,
            pending_balance = CASE WHEN COALESCE(pending_balance, 0) >= ? THEN COALESCE(pending_balance, 0) - ? ELSE 0 END
        WHERE telegram_id = ?""",
        [rate, rate, tg_id],
    )
    core.commit()

    strikes_row = core.execute("SELECT total_strikes FROM users WHERE telegram_id = ?", [tg_id]).fetchone()
    new_strikes = _safe_int(strikes_row[0], 0) if strikes_row else 0
    auto_banned = new_strikes >= strike_limit
    if auto_banned:
        core.execute(
            "UPDATE users SET is_banned = 1, block_until = NULL WHERE telegram_id = ?",
            [tg_id],
        )
        core.commit()
        _invalidate_bot_ban_cache(tg_id)
    invalidate_user_cache(tg_id)

    reason = action.reason if action else None
    background_tasks.add_task(
        notify_submission_rejected,
        tg_id,
        submission_id,
        sub_type_str,
        _safe_str(sub_email),
        new_strikes,
        auto_banned,
        reason,
        strike_limit,
    )
    if auto_banned:
        return MessageResponse(
            message=(
                f"Submission {submission_id} rejected. "
                f"User reached {new_strikes}/{strike_limit} consecutive strikes and has been auto-banned."
            )
        )
    return MessageResponse(
        message=f"Submission {submission_id} rejected. User strikes: {new_strikes}/{strike_limit}"
    )


# ── Withdrawals ──────────────────────────────────────────────────────────────

@router.get("/withdrawals", response_model=list[WithdrawalResponse])
def list_withdrawals(
    status: Optional[str] = Query(None),
    admin: dict = Depends(get_current_admin),
    db=Depends(get_core_db),
):
    """List withdrawals with optional status filter."""
    w_status = (status or "").strip().lower()
    query = "SELECT id, telegram_id, method, wallet_or_number, amount, status, requested_at FROM withdrawals"
    params: list = []
    if w_status and w_status != "all":
        query += " WHERE LOWER(COALESCE(status, 'pending')) = ?"
        params.append(w_status)
    query += " ORDER BY COALESCE(requested_at, '') DESC, id DESC"

    rows = _exec(db, query, params).fetchall() or []
    return [
        WithdrawalResponse(
            id=_safe_int(r[0]),
            telegram_id=_safe_int(r[1]),
            method=_safe_str(r[2]),
            wallet_or_number=_safe_str(r[3]),
            amount=_safe_float(r[4]),
            status=_safe_str(r[5], "pending"),
            requested_at=_safe_opt_str(r[6]),
        )
        for r in rows
    ]


@router.post("/withdrawals/{withdrawal_id}/approve", response_model=MessageResponse)
def approve_withdrawal(
    withdrawal_id: int,
    background_tasks: BackgroundTasks,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_core_db),
):
    """Approve a withdrawal and notify the user in Telegram."""
    row = db.execute(
        "SELECT id, telegram_id, method, wallet_or_number, amount, status FROM withdrawals WHERE id = ?",
        [withdrawal_id],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Withdrawal not found")
    _w_id, telegram_id, method, wallet, amount, w_status = row
    if _safe_str(w_status) != "pending":
        raise HTTPException(status_code=400, detail=f"Withdrawal is already {w_status}")

    db.execute("UPDATE withdrawals SET status = 'approved' WHERE id = ?", [withdrawal_id])
    db.commit()
    invalidate_user_cache(_safe_int(telegram_id))

    background_tasks.add_task(
        notify_withdrawal_approved,
        _safe_int(telegram_id),
        withdrawal_id,
        _safe_str(method),
        _safe_str(wallet),
        _safe_float(amount),
    )
    return MessageResponse(message=f"Withdrawal {withdrawal_id} approved")


@router.post("/withdrawals/{withdrawal_id}/reject", response_model=MessageResponse)
def reject_withdrawal(
    withdrawal_id: int,
    background_tasks: BackgroundTasks,
    action: Optional[WithdrawalAction] = Body(default=None),
    admin: dict = Depends(get_current_admin),
    db=Depends(get_core_db),
):
    """Reject a withdrawal, refund amount to user's main_balance, and notify user in Telegram."""
    row = db.execute(
        "SELECT id, telegram_id, amount, status FROM withdrawals WHERE id = ?", [withdrawal_id],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Withdrawal not found")
    _w_id, telegram_id, amount, w_status = row
    if _safe_str(w_status) != "pending":
        raise HTTPException(status_code=400, detail=f"Withdrawal is already {w_status}")

    tg_id = _safe_int(telegram_id)
    refund = _safe_float(amount)
    db.execute("UPDATE withdrawals SET status = 'rejected' WHERE id = ?", [withdrawal_id])
    db.execute(
        "UPDATE users SET main_balance = COALESCE(main_balance, 0) + ? WHERE telegram_id = ?",
        [refund, tg_id],
    )
    db.commit()
    invalidate_user_cache(tg_id)

    bal_row = db.execute("SELECT main_balance FROM users WHERE telegram_id = ?", [tg_id]).fetchone()
    new_balance = _safe_float(bal_row[0], 0.0) if bal_row else None

    reason = action.reason if action else None
    background_tasks.add_task(
        notify_withdrawal_rejected,
        tg_id,
        withdrawal_id,
        refund,
        new_balance,
        reason,
    )
    return MessageResponse(message=f"Withdrawal {withdrawal_id} rejected. ${refund:.2f} refunded to user.")


# ── Users ────────────────────────────────────────────────────────────────────

@router.get("/users", response_model=list[UserResponse])
def list_users(admin: dict = Depends(get_current_admin), db=Depends(get_core_db)):
    """List all users with stats."""
    ensure_gmail_schema(db)
    rows = db.execute(
        "SELECT telegram_id, username, full_name, main_balance, pending_balance, "
        "total_completed_gmails, total_strikes, is_banned, block_until, created_at, "
        "referred_by, referral_count, qualified_referrals, referral_earnings "
        "FROM users ORDER BY COALESCE(created_at, '') DESC"
    ).fetchall() or []
    return [
        UserResponse(
            telegram_id=_safe_int(r[0]),
            username=_safe_opt_str(r[1]),
            full_name=_safe_opt_str(r[2]),
            main_balance=_safe_float(r[3]),
            pending_balance=_safe_float(r[4]),
            total_completed_gmails=_safe_int(r[5]),
            total_strikes=_safe_int(r[6]),
            is_banned=bool(r[7]),
            block_until=_safe_opt_str(r[8]),
            created_at=_safe_opt_str(r[9]),
            referred_by=_safe_int(r[10]) if r[10] is not None else None,
            referral_count=_safe_int(r[11]),
            qualified_referrals=_safe_int(r[12]),
            referral_earnings=_safe_float(r[13]),
        )
        for r in rows
    ]


@router.post("/users/{telegram_id}/ban", response_model=MessageResponse)
def ban_user(
    telegram_id: int,
    action: UserBanAction,
    background_tasks: BackgroundTasks,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_core_db),
):
    """Ban or unban a user and notify them in Telegram."""
    row = db.execute("SELECT telegram_id FROM users WHERE telegram_id = ?", [telegram_id]).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="User not found")
    if action.ban:
        db.execute("UPDATE users SET is_banned = 1 WHERE telegram_id = ?", [telegram_id])
    else:
        db.execute(
            "UPDATE users SET is_banned = 0, total_strikes = 0, block_until = NULL WHERE telegram_id = ?",
            [telegram_id],
        )
    db.commit()
    _invalidate_bot_ban_cache(telegram_id)
    invalidate_user_cache(telegram_id)
    background_tasks.add_task(notify_ban_status, telegram_id, action.ban, action.reason)
    return MessageResponse(message=f"User {telegram_id} {'banned' if action.ban else 'unbanned (strikes reset)'}")


# ── Persistent Recovery Emails ───────────────────────────────────────────────

def _recovery_row_to_response(r) -> RecoveryEmailResponse:
    raw_pw = _safe_opt_str(r[6]) if len(r) > 6 else None
    masked = mask_app_password(raw_pw)
    return RecoveryEmailResponse(
        id=_safe_int(r[0]),
        email=_safe_str(r[1]),
        is_active=bool(1 if r[2] is None else r[2]),
        usage_count=_safe_int(r[3]),
        last_used_at=_safe_opt_str(r[4]),
        created_at=_safe_opt_str(r[5]),
        has_app_password=bool(masked),
        app_password_masked=masked,
        is_assigned=_safe_int(r[3]) > 0,
    )


@router.get("/recovery-emails", response_model=list[RecoveryEmailResponse])
def list_recovery_emails(
    active: Optional[bool] = Query(None),
    assigned: Optional[bool] = Query(None),
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
):
    """List persistently stored recovery Gmail addresses (App Passwords are always masked)."""
    ensure_gmail_schema(db)

    query = "SELECT id, email, is_active, usage_count, last_used_at, created_at, app_password FROM recovery_emails WHERE 1=1"
    params: list = []

    if active is not None:
        query += " AND COALESCE(is_active, 1) = ?"
        params.append(1 if active else 0)
    elif assigned is not None:
        # Backward compatibility for older desktop builds passing assigned=true/false
        if assigned:
            query += " AND COALESCE(usage_count, 0) > 0"
        else:
            query += " AND COALESCE(is_active, 1) = 1"

    query += " ORDER BY id DESC"
    rows = _exec(db, query, params).fetchall() or []
    return [_recovery_row_to_response(r) for r in rows]


@router.post("/recovery-emails/upload", response_model=MessageResponse)
def upload_recovery_emails(
    bulk: RecoveryEmailBulkUpload,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
    *,
    imap_factory=None,
):
    """Add or bulk-upload persistent recovery Gmail addresses.
    Strictly requires a valid 16-digit Gmail App Password AND live IMAP capability check
    before any recovery email can be saved into active verification rotation."""
    ensure_gmail_schema(db)
    if not bulk.entries:
        raise HTTPException(
            status_code=400,
            detail="At least one recovery Gmail address with its 16-digit App Password is required.",
        )

    # Validate format for EVERY entry first, then live-verify IMAP (concurrently for bulk uploads)
    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()
    for entry in bulk.entries:
        email = (entry.email or "").strip().lower()
        if not email or "@" not in email:
            raise HTTPException(status_code=400, detail=f"Invalid recovery email address: '{entry.email}'")
        if email in seen:
            continue
        seen.add(email)

        raw_pw = (entry.app_password or "").strip() if entry.app_password is not None else ""
        if not raw_pw:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{email}: 16-digit Gmail App Password is required. "
                    "Enable 2-Step Verification on this Gmail and generate an App Password before adding it."
                ),
            )
        try:
            clean_pw = validate_app_password(raw_pw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"{email}: {exc}")
        candidates.append((email, clean_pw))

    def _check_one(pair: tuple[str, str]) -> tuple[str, str, bool, str]:
        em, pw = pair
        ok, reason = verify_imap_credentials(em, pw, imap_factory=imap_factory)
        return em, pw, ok, reason

    if len(candidates) == 1:
        checked = [_check_one(candidates[0])]
    else:
        with ThreadPoolExecutor(max_workers=min(4, len(candidates))) as pool:
            checked = list(pool.map(_check_one, candidates))

    verified_entries: list[tuple[str, str]] = []
    for email, clean_pw, ok, reason in checked:
        if not ok:
            raise HTTPException(
                status_code=400,
                detail=f"{email}: IMAP verification failed — {reason}",
            )
        verified_entries.append((email, clean_pw))

    now = datetime.now(timezone.utc).isoformat()
    added = 0
    updated_count = 0
    for email, clean_pw in verified_entries:
        cur = db.execute(
            "INSERT INTO recovery_emails (email, app_password, is_active, usage_count, created_at) "
            "VALUES (?, ?, 1, 0, ?) ON CONFLICT (email) DO NOTHING",
            [email, clean_pw, now],
        )
        if getattr(cur, "rowcount", 0) and cur.rowcount > 0:
            added += 1
        else:
            db.execute(
                "UPDATE recovery_emails SET is_active = 1, app_password = ? WHERE LOWER(email) = ?",
                [clean_pw, email],
            )
            updated_count += 1
    db.commit()
    return MessageResponse(
        message=f"Verified & saved {added} new recovery email(s) ({updated_count} existing updated)"
    )


@router.patch("/recovery-emails/{email_id}", response_model=RecoveryEmailResponse)
def toggle_recovery_email(
    email_id: int,
    body: RecoveryEmailToggle,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
):
    """Enable or pause a persistent recovery email without deleting it.
    Blocks activating any recovery email that lacks a configured 16-digit Gmail App Password."""
    ensure_gmail_schema(db)
    row = db.execute(
        "SELECT id, email, app_password FROM recovery_emails WHERE id = ?",
        [email_id],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Recovery email not found")

    if body.is_active:
        existing_pw = _safe_str(row[2]).strip()
        if not existing_pw:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"{row[1]}: Cannot activate without a verified 16-digit Gmail App Password. "
                    "Set and verify the App Password first."
                ),
            )

    db.execute("UPDATE recovery_emails SET is_active = ? WHERE id = ?", [1 if body.is_active else 0, email_id])
    db.commit()

    updated = db.execute(
        "SELECT id, email, is_active, usage_count, last_used_at, created_at, app_password FROM recovery_emails WHERE id = ?",
        [email_id],
    ).fetchone()
    return _recovery_row_to_response(updated)


@router.patch("/recovery-emails/{email_id}/app-password", response_model=RecoveryEmailResponse)
def update_recovery_app_password(
    email_id: int,
    body: RecoveryEmailAppPasswordUpdate,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
    *,
    imap_factory=None,
):
    """Verify via live IMAP and save a recovery email's 16-digit Gmail App Password (returns masked value only).
    Clearing the App Password automatically pauses the recovery email so unready accounts never rotate."""
    ensure_gmail_schema(db)
    row = db.execute("SELECT id, email FROM recovery_emails WHERE id = ?", [email_id]).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Recovery email not found")

    rec_email = _safe_str(row[1]).strip().lower()
    try:
        clean_pw = validate_app_password(body.app_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if clean_pw:
        ok, reason = verify_imap_credentials(rec_email, clean_pw, imap_factory=imap_factory)
        if not ok:
            raise HTTPException(
                status_code=400,
                detail=f"{rec_email}: IMAP verification failed — {reason}",
            )
        db.execute(
            "UPDATE recovery_emails SET app_password = ? WHERE id = ?",
            [clean_pw, email_id],
        )
    else:
        # Clearing the App Password removes verification capability -> auto-pause immediately
        db.execute(
            "UPDATE recovery_emails SET app_password = NULL, is_active = 0 WHERE id = ?",
            [email_id],
        )
    db.commit()

    updated = db.execute(
        "SELECT id, email, is_active, usage_count, last_used_at, created_at, app_password FROM recovery_emails WHERE id = ?",
        [email_id],
    ).fetchone()
    return _recovery_row_to_response(updated)


@router.post("/recovery-emails/{email_id}/health-check", response_model=RecoveryEmailHealthResponse)
def check_recovery_email_health(
    email_id: int,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
    *,
    imap_factory=None,
):
    """Test live IMAP connectivity (imap.gmail.com:993) for an existing recovery email using its stored App Password.
    Never exposes plaintext App Password in responses."""
    ensure_gmail_schema(db)
    row = db.execute(
        "SELECT id, email, app_password FROM recovery_emails WHERE id = ?",
        [email_id],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Recovery email not found")

    rec_id = _safe_int(row[0])
    rec_email = _safe_str(row[1]).strip().lower()
    raw_pw = _safe_opt_str(row[2])
    masked = mask_app_password(raw_pw)
    now_iso = datetime.now(timezone.utc).isoformat()

    if not masked:
        return RecoveryEmailHealthResponse(
            id=rec_id,
            email=rec_email,
            healthy=False,
            status="issue",
            detail="No 16-digit Gmail App Password is saved for this recovery email. Click '🔑 Key' to configure and verify it.",
            has_app_password=False,
            app_password_masked=None,
            latency_ms=0,
            checked_at=now_iso,
        )

    t0 = time.perf_counter()
    ok, reason = verify_imap_credentials(rec_email, raw_pw or "", imap_factory=imap_factory)
    elapsed_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))

    return RecoveryEmailHealthResponse(
        id=rec_id,
        email=rec_email,
        healthy=bool(ok),
        status="healthy" if ok else "issue",
        detail=reason,
        has_app_password=True,
        app_password_masked=masked,
        latency_ms=elapsed_ms,
        checked_at=now_iso,
    )


@router.delete("/recovery-emails/{email_id}", response_model=MessageResponse)
def delete_recovery_email(
    email_id: int,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
):
    """Permanently delete a recovery email."""
    ensure_gmail_schema(db)
    row = db.execute("SELECT id, email FROM recovery_emails WHERE id = ?", [email_id]).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Recovery email not found")
    db.execute("DELETE FROM recovery_emails WHERE id = ?", [email_id])
    db.commit()
    return MessageResponse(message=f"Recovery email '{row[1]}' deleted")


# ── Legacy Gmail Pool Endpoints (preserved for compatibility) ────────────────

@router.get("/gmail-pool", response_model=list[GmailPoolResponse])
def list_gmail_pool(assigned: Optional[bool] = Query(None), admin: dict = Depends(get_current_admin), db=Depends(get_gmail_db)):
    """View legacy gmail pool with optional assigned filter."""
    ensure_gmail_schema(db)
    query = "SELECT id, email, password, recovery_email, is_assigned FROM gmail_pool"
    params: list = []
    if assigned is not None:
        query += " WHERE is_assigned = ?"
        params.append(1 if assigned else 0)
    query += " ORDER BY id DESC"

    rows = _exec(db, query, params).fetchall() or []
    return [
        GmailPoolResponse(
            id=_safe_int(r[0]),
            email=_safe_str(r[1]),
            password=_safe_str(r[2]),
            recovery_email=_safe_opt_str(r[3]),
            is_assigned=bool(r[4]),
        )
        for r in rows
    ]


@router.post("/gmail-pool/upload", response_model=MessageResponse)
def upload_gmail_pool(bulk: GmailPoolBulkUpload, admin: dict = Depends(get_current_admin), db=Depends(get_gmail_db)):
    """Bulk upload legacy gmail credentials to the pool (PostgreSQL-safe ON CONFLICT)."""
    ensure_gmail_schema(db)
    added = 0
    skipped = 0
    for entry in bulk.entries:
        cur = db.execute(
            "INSERT INTO gmail_pool (email, password, recovery_email) VALUES (?, ?, ?) "
            "ON CONFLICT (email) DO NOTHING",
            [entry.email, entry.password, entry.recovery_email],
        )
        if getattr(cur, "rowcount", 0) and cur.rowcount > 0:
            added += 1
        else:
            skipped += 1
    db.commit()
    return MessageResponse(message=f"Added {added} gmail(s), skipped {skipped} duplicate(s)")


# ── Settings (also accessible via /api/admin/settings for all admins) ────────

@router.get("/settings")
def get_admin_settings(admin: dict = Depends(get_current_admin), db=Depends(get_core_db)):
    """Fetch all bot settings (short-TTL cached, invalidated immediately on update)."""
    cached = get_cached_settings()
    if cached is not None:
        return cached
    rows = db.execute("SELECT key_name, key_value FROM bot_settings").fetchall() or []
    result = {str(r[0]): ("" if r[1] is None else str(r[1])) for r in rows}
    set_cached_settings(result)
    return result


@router.post("/settings", response_model=MessageResponse)
def update_admin_settings(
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


# ── Export ───────────────────────────────────────────────────────────────────

@router.post("/export")
def export_submissions(req: ExportRequest, admin: dict = Depends(get_current_admin), gmail=Depends(get_gmail_db)):
    """Export approved submissions as CSV by type."""
    ensure_gmail_schema(gmail)
    sub_type = (req.submission_type or req.type or "normal").strip().lower()

    rows = gmail.execute(
        "SELECT id, telegram_id, submission_type, email, password, recovery_email, secret_key_2fa, submitted_at "
        "FROM submissions WHERE status = 'approved' AND LOWER(submission_type) = ? ORDER BY COALESCE(submitted_at, '') ASC",
        [sub_type],
    ).fetchall() or []

    if not rows:
        raise HTTPException(status_code=404, detail="No approved submissions found for export")

    output = io.StringIO()
    writer = csv.writer(output)
    if sub_type == "2fa":
        writer.writerow(["id", "telegram_id", "email", "password", "recovery_email", "secret_key_2fa", "submitted_at"])
        for r in rows:
            writer.writerow([r[0], r[1], r[3] or "", r[4] or "", r[5] or "", r[6] or "", r[7] or ""])
    else:
        writer.writerow(["id", "telegram_id", "email", "password", "recovery_email", "submitted_at"])
        for r in rows:
            writer.writerow([r[0], r[1], r[3] or "", r[4] or "", r[5] or "", r[7] or ""])

    try:
        gmail.execute(
            "UPDATE submissions SET exported = 1 WHERE status = 'approved' AND LOWER(submission_type) = ?",
            [sub_type],
        )
        gmail.commit()
    except Exception:
        pass

    output.seek(0)
    filename = f"submissions_{sub_type}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ── Reset / Password-Changed Vault ───────────────────────────────────────────

_VALID_VAULT_STATUSES = {"password_changed", "reset_completed", "verified"}


def _vault_row_to_response(r) -> PasswordVaultResponse:
    return PasswordVaultResponse(
        id=_safe_int(r[0]),
        submission_id=_safe_int(r[1]) if r[1] is not None else None,
        submission_type=_safe_str(r[2], "normal").lower() or "normal",
        telegram_id=_safe_int(r[3]) if r[3] is not None else None,
        username=_safe_opt_str(r[4]),
        email=_safe_str(r[5]),
        old_password=_safe_opt_str(r[6]),
        new_password=_safe_str(r[7]),
        recovery_email=_safe_opt_str(r[8]),
        secret_key_2fa=_safe_opt_str(r[9]),
        status=_safe_str(r[10], "password_changed"),
        notes=_safe_opt_str(r[11]),
        changed_by=_safe_opt_str(r[12]),
        created_at=_safe_opt_str(r[13]),
        updated_at=_safe_opt_str(r[14]),
    )


def _fetch_vault_entry(db, entry_id: int):
    return db.execute(
        """
        SELECT pv.id, pv.submission_id, pv.submission_type, pv.telegram_id,
               COALESCE(NULLIF(TRIM(pv.username), ''), u.username) AS resolved_username,
               pv.email, pv.old_password, pv.new_password, pv.recovery_email,
               pv.secret_key_2fa, pv.status, pv.notes, pv.changed_by,
               pv.created_at, pv.updated_at
        FROM password_vault pv
        LEFT JOIN users u ON u.telegram_id = pv.telegram_id
        WHERE pv.id = ?
        """,
        [entry_id],
    ).fetchone()


@router.get("/password-vault", response_model=list[PasswordVaultResponse])
def list_password_vault(
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
):
    """List recorded reset / password-changed emails ordered by most recently updated."""
    ensure_gmail_schema(db)
    rows = db.execute(
        """
        SELECT pv.id, pv.submission_id, pv.submission_type, pv.telegram_id,
               COALESCE(NULLIF(TRIM(pv.username), ''), u.username) AS resolved_username,
               pv.email, pv.old_password, pv.new_password, pv.recovery_email,
               pv.secret_key_2fa, pv.status, pv.notes, pv.changed_by,
               pv.created_at, pv.updated_at
        FROM password_vault pv
        LEFT JOIN users u ON u.telegram_id = pv.telegram_id
        ORDER BY COALESCE(pv.updated_at, pv.created_at, '') DESC, pv.id DESC
        """
    ).fetchall() or []

    items = [_vault_row_to_response(r) for r in rows]
    st_filter = (status or "").strip().lower()
    if st_filter and st_filter != "all":
        items = [it for it in items if (it.status or "").strip().lower() == st_filter]
    q = (search or "").strip().lower()
    if q:
        items = [
            it for it in items
            if q in " ".join([
                str(it.id),
                str(it.submission_id or ""),
                str(it.telegram_id or ""),
                str(it.username or ""),
                str(it.email or ""),
                str(it.recovery_email or ""),
                str(it.notes or ""),
            ]).lower()
        ]
    return items


@router.post("/password-vault", response_model=PasswordVaultResponse)
def save_password_vault_entry(
    body: PasswordVaultCreate,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
):
    """Record or update a reset / password-changed email in the vault.
    Strictly vault-only: NEVER modifies submission approval status or user balances."""
    ensure_gmail_schema(db)

    email = (body.email or "").strip().lower()
    new_password = (body.new_password or "").strip()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="A valid Gmail address is required.")
    if not new_password or len(new_password) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters.")

    sub_id = body.submission_id
    sub_type = (body.submission_type or "normal").strip().lower()
    if sub_type not in ("normal", "2fa"):
        sub_type = "normal"
    telegram_id = body.telegram_id
    username = (body.username or "").strip().lstrip("@") or None
    old_password = (body.old_password or "").strip() or None
    recovery_email = (body.recovery_email or "").strip().lower() or None
    secret_key_2fa = (body.secret_key_2fa or "").strip() or None

    # Enrich metadata from submissions table (read-only) when submission_id is provided
    if sub_id is not None:
        sub_row = db.execute(
            "SELECT telegram_id, submission_type, password, recovery_email, secret_key_2fa FROM submissions WHERE id = ?",
            [sub_id],
        ).fetchone()
        if sub_row:
            if telegram_id is None and sub_row[0] is not None:
                telegram_id = _safe_int(sub_row[0])
            if sub_row[1]:
                sub_type = _safe_str(sub_row[1], sub_type).lower()
            if not old_password and sub_row[2]:
                old_password = _safe_opt_str(sub_row[2])
            if not recovery_email and sub_row[3]:
                recovery_email = _safe_opt_str(sub_row[3])
            if not secret_key_2fa and sub_row[4]:
                secret_key_2fa = _safe_opt_str(sub_row[4])

    if not username and telegram_id is not None:
        u_row = db.execute("SELECT username FROM users WHERE telegram_id = ?", [telegram_id]).fetchone()
        if u_row and u_row[0]:
            username = _safe_str(u_row[0]).strip().lstrip("@") or None

    status_val = (body.status or "password_changed").strip().lower().replace(" ", "_")
    if status_val not in _VALID_VAULT_STATUSES:
        status_val = "password_changed"
    notes = (body.notes or "").strip() or None
    changed_by = str(admin.get("sub") or admin.get("username") or "admin").strip()
    now_iso = datetime.now(timezone.utc).isoformat()

    # Upsert by submission_id (if provided) or LOWER(email) so re-saving updates cleanly
    existing = None
    if sub_id is not None:
        existing = db.execute(
            "SELECT id FROM password_vault WHERE submission_id = ? ORDER BY id DESC LIMIT 1",
            [sub_id],
        ).fetchone()
    if not existing:
        existing = db.execute(
            "SELECT id FROM password_vault WHERE LOWER(email) = LOWER(?) ORDER BY id DESC LIMIT 1",
            [email],
        ).fetchone()

    if existing:
        entry_id = _safe_int(existing[0])
        db.execute(
            """
            UPDATE password_vault
            SET submission_id = COALESCE(?, submission_id),
                submission_type = COALESCE(?, submission_type),
                telegram_id = COALESCE(?, telegram_id),
                username = COALESCE(?, username),
                email = ?,
                old_password = COALESCE(?, old_password),
                new_password = ?,
                recovery_email = COALESCE(?, recovery_email),
                secret_key_2fa = COALESCE(?, secret_key_2fa),
                status = ?,
                notes = ?,
                changed_by = ?,
                updated_at = ?
            WHERE id = ?
            """,
            [
                sub_id,
                sub_type,
                telegram_id,
                username,
                email,
                old_password,
                new_password,
                recovery_email,
                secret_key_2fa,
                status_val,
                notes,
                changed_by,
                now_iso,
                entry_id,
            ],
        )
        db.commit()
    else:
        db.execute(
            """
            INSERT INTO password_vault (
                submission_id, submission_type, telegram_id, username, email,
                old_password, new_password, recovery_email, secret_key_2fa,
                status, notes, changed_by, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                sub_id,
                sub_type,
                telegram_id,
                username,
                email,
                old_password,
                new_password,
                recovery_email,
                secret_key_2fa,
                status_val,
                notes,
                changed_by,
                now_iso,
                now_iso,
            ],
        )
        db.commit()
        created = db.execute(
            "SELECT id FROM password_vault WHERE LOWER(email) = LOWER(?) ORDER BY id DESC LIMIT 1",
            [email],
        ).fetchone()
        entry_id = _safe_int(created[0]) if created else 0

    saved_row = _fetch_vault_entry(db, entry_id)
    if not saved_row:
        raise HTTPException(status_code=500, detail="Failed to save password vault entry.")
    return _vault_row_to_response(saved_row)


@router.patch("/password-vault/{entry_id}", response_model=PasswordVaultResponse)
def update_password_vault_entry(
    entry_id: int,
    body: PasswordVaultUpdate,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
):
    """Update a recorded password vault entry's new password, status, or notes."""
    ensure_gmail_schema(db)
    existing = db.execute(
        "SELECT id, new_password, status, notes FROM password_vault WHERE id = ?",
        [entry_id],
    ).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Password vault entry not found")

    new_pw = _safe_str(existing[1])
    if body.new_password is not None:
        cleaned_pw = body.new_password.strip()
        if len(cleaned_pw) < 6:
            raise HTTPException(status_code=400, detail="New password must be at least 6 characters.")
        new_pw = cleaned_pw

    status_val = _safe_str(existing[2], "password_changed")
    if body.status is not None:
        cand = body.status.strip().lower().replace(" ", "_")
        if cand in _VALID_VAULT_STATUSES:
            status_val = cand

    notes_val = existing[3] if body.notes is None else (body.notes.strip() or None)
    changed_by = str(admin.get("sub") or admin.get("username") or "admin").strip()
    now_iso = datetime.now(timezone.utc).isoformat()

    db.execute(
        "UPDATE password_vault SET new_password = ?, status = ?, notes = ?, changed_by = ?, updated_at = ? WHERE id = ?",
        [new_pw, status_val, notes_val, changed_by, now_iso, entry_id],
    )
    db.commit()
    updated = _fetch_vault_entry(db, entry_id)
    return _vault_row_to_response(updated)


@router.delete("/password-vault/{entry_id}", response_model=MessageResponse)
def delete_password_vault_entry(
    entry_id: int,
    admin: dict = Depends(get_current_admin),
    db=Depends(get_gmail_db),
):
    """Delete a recorded reset / password-changed entry from the vault."""
    ensure_gmail_schema(db)
    row = db.execute("SELECT id, email FROM password_vault WHERE id = ?", [entry_id]).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Password vault entry not found")
    db.execute("DELETE FROM password_vault WHERE id = ?", [entry_id])
    db.commit()
    return MessageResponse(message=f"Removed '{row[1]}' from Reset / Password Vault")


# ── Dashboard Stats ──────────────────────────────────────────────────────────

@router.get("/dashboard-stats", response_model=DashboardStats)
def dashboard_stats(admin: dict = Depends(get_current_admin), core=Depends(get_core_db), gmail=Depends(get_gmail_db)):
    """Get dashboard statistics."""
    ensure_gmail_schema(gmail)

    total_users = _count(core, "SELECT COUNT(*) FROM users")
    pending_subs = _count(gmail, "SELECT COUNT(*) FROM submissions WHERE status = 'pending'")
    pending_normal = _count(
        gmail, "SELECT COUNT(*) FROM submissions WHERE status = 'pending' AND LOWER(submission_type) = 'normal'"
    )
    pending_2fa = _count(
        gmail, "SELECT COUNT(*) FROM submissions WHERE status = 'pending' AND LOWER(submission_type) = '2fa'"
    )
    pending_withdrawals = _count(core, "SELECT COUNT(*) FROM withdrawals WHERE status = 'pending'")
    recovery_total = _count(gmail, "SELECT COUNT(*) FROM recovery_emails")
    recovery_available = _count(gmail, "SELECT COUNT(*) FROM recovery_emails WHERE COALESCE(is_active, 1) = 1")

    return DashboardStats(
        total_users=total_users,
        pending_submissions=pending_subs,
        pending_normal=pending_normal,
        pending_2fa=pending_2fa,
        pending_withdrawals=pending_withdrawals,
        recovery_total=recovery_total,
        recovery_available=recovery_available,
        pool_size=recovery_total,
        pool_available=recovery_available,
    )
