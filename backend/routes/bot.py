"""
Bot-facing API endpoints.
Called by the Telegram bot to register users, assign persistent recovery-email tasks, submit work, etc.
"""

import math
import random
import re
import secrets
import string
import threading
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from ..cache import (
    _MISSING,
    compute_welcome_version,
    get_cached_settings,
    get_cached_user_lang,
    get_cached_user_profile,
    get_cached_user_submissions,
    get_persistent_welcome_payload,
    invalidate_user_cache,
    invalidate_user_lang_cache,
    set_cached_settings,
    set_cached_user_lang,
    set_cached_user_profile,
    set_cached_user_submissions,
    set_persistent_welcome_payload,
)
from ..database import ensure_gmail_schema, get_core_db, get_db, get_gmail_db
from ..imap_verifier import check_recovery_inbox_once, normalize_app_password
from ..notifier import notify_referral_joined
from ..models import (
    AssignTaskResponse,
    BalanceResponse,
    MessageResponse,
    RecoverySessionRecordRequest,
    RecoveryVerifyCheckRequest,
    RecoveryVerifyCheckResponse,
    SubmissionCreate,
    UserLanguageUpdate,
    UserRegister,
    UserResponse,
    UserSubmissionHistoryItem,
    WithdrawalRequest,
)

router = APIRouter(prefix="/api/bot", tags=["bot"])

TASK_EXPIRY_SECONDS = 600  # 10 minutes
MAX_SUBMISSIONS_PER_WINDOW = 2
DEFAULT_RATE_LIMIT_MINUTES = 7


def _get_submission_rate_limit_minutes(core_db) -> int:
    """Read admin-configured submission rate-limit window (minutes) from short-TTL cache or DB (default 7)."""
    cached = get_cached_settings()
    if cached is not None and cached.get("submission_rate_limit_minutes") not in (None, ""):
        try:
            val = int(float(str(cached["submission_rate_limit_minutes"]).strip()))
            return max(0, val)
        except (ValueError, TypeError):
            pass
    try:
        row = core_db.execute(
            "SELECT key_value FROM bot_settings WHERE key_name = 'submission_rate_limit_minutes'"
        ).fetchone()
        if row and row[0] is not None and str(row[0]).strip() != "":
            val = int(float(str(row[0]).strip()))
            return max(0, val)
    except Exception:
        pass
    return DEFAULT_RATE_LIMIT_MINUTES


def _enforce_rate_limit_from_timestamps(raw_timestamps: list, window_minutes: int) -> None:
    """Enforce max 2 Gmail submissions within the rolling N-minute window using pre-fetched timestamps.
    Raises HTTP 429 with exact remaining_seconds until the oldest of the 2 recent submissions exits the window."""
    if window_minutes <= 0:
        return

    window_seconds = window_minutes * 60
    now_utc = datetime.now(timezone.utc)
    active_dts: list[datetime] = []
    for raw_ts in raw_timestamps:
        dt = _parse_utc_timestamp(raw_ts)
        if dt is None:
            continue
        if (now_utc - dt).total_seconds() < window_seconds:
            active_dts.append(dt)

    if len(active_dts) >= MAX_SUBMISSIONS_PER_WINDOW:
        active_dts.sort(reverse=True)
        oldest_of_recent = active_dts[MAX_SUBMISSIONS_PER_WINDOW - 1]
        unlock_at = oldest_of_recent + timedelta(seconds=window_seconds)
        remaining_seconds = max(1, int(math.ceil((unlock_at - now_utc).total_seconds())))
        mins, secs = divmod(remaining_seconds, 60)
        raise HTTPException(
            status_code=429,
            detail={
                "code": "submission_rate_limit",
                "remaining_seconds": remaining_seconds,
                "window_minutes": window_minutes,
                "max_submissions": MAX_SUBMISSIONS_PER_WINDOW,
                "message": (
                    f"Submission limit reached: max {MAX_SUBMISSIONS_PER_WINDOW} Gmails per "
                    f"{window_minutes} minute(s). Please wait {mins}m {secs}s."
                ),
            },
        )


def _check_submission_rate_limit(telegram_id: int, core_db, gmail_db) -> None:
    """Enforce max 2 Gmail submissions per user within the rolling N-minute window."""
    window_minutes = _get_submission_rate_limit_minutes(core_db)
    if window_minutes <= 0:
        return

    rows = gmail_db.execute(
        "SELECT submitted_at FROM submissions "
        "WHERE telegram_id = ? "
        "ORDER BY COALESCE(submitted_at, '') DESC, id DESC LIMIT ?",
        [telegram_id, MAX_SUBMISSIONS_PER_WINDOW],
    ).fetchall() or []
    _enforce_rate_limit_from_timestamps([r[0] for r in rows], window_minutes)

_FIRST_NAMES = [
    "alex", "emma", "liam", "olivia", "noah", "ava", "ethan", "sophia",
    "lucas", "mia", "mason", "amelia", "logan", "harper", "james", "ella",
    "daniel", "grace", "henry", "chloe", "owen", "lily", "caleb", "zoe",
    "ryan", "nora", "nathan", "hannah", "dylan", "claire", "aiden", "ruby",
]

_LAST_NAMES = [
    "carter", "miller", "wilson", "brooks", "parker", "hayes", "morgan", "reed",
    "cooper", "foster", "turner", "bailey", "bennett", "sanders", "price", "ward",
    "hughes", "collins", "stewart", "morris", "rogers", "cook", "bell", "murphy",
    "rivera", "kelly", "howard", "cox", "richardson", "wood", "watson", "gray",
]


def _safe_float(value, default: float = 0.0) -> float:
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(value)
    except (ValueError, TypeError):
        return default


def _generate_password(length: int = 12) -> str:
    """Generate a strong Gmail-compatible password."""
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    symbols = "@#$%&*!"
    chars = [
        secrets.choice(upper),
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(digits),
        secrets.choice(symbols),
    ]
    alphabet = upper + lower + digits
    chars.extend(secrets.choice(alphabet) for _ in range(max(0, length - len(chars))))
    random.SystemRandom().shuffle(chars)
    return "".join(chars)


def _sanitize_gmail_local_part(raw: str) -> str:
    """Keep only lowercase ASCII letters and digits — never allow dots ('.') in generated Gmail usernames."""
    return re.sub(r"[^a-z0-9]", "", (raw or "").lower())


def _generate_gmail_credentials(gmail_db) -> tuple[str, str, str, str]:
    """Generate a unique suggested (first_name, last_name, email, password) for a new Gmail account.
    Generated Gmail usernames NEVER contain dots ('.') before '@gmail.com'."""
    for _ in range(20):
        first = secrets.choice(_FIRST_NAMES)
        last = secrets.choice(_LAST_NAMES)
        num = secrets.randbelow(9000) + 1000
        local_part = _sanitize_gmail_local_part(f"{first}{last}{num}")
        email = f"{local_part}@gmail.com"
        exists = gmail_db.execute(
            "SELECT 1 FROM submissions WHERE LOWER(email) = LOWER(?)",
            [email],
        ).fetchone()
        if not exists:
            return first.capitalize(), last.capitalize(), email, _generate_password()

    # Fallback with random hex suffix (also strictly dot-free)
    suffix = secrets.token_hex(4)
    first = secrets.choice(_FIRST_NAMES)
    last = secrets.choice(_LAST_NAMES)
    local_part = _sanitize_gmail_local_part(f"{first}{last}{suffix}")
    return first.capitalize(), last.capitalize(), f"{local_part}@gmail.com", _generate_password()


def _user_row_to_response(row) -> UserResponse:
    return UserResponse(
        telegram_id=int(row[0]),
        username=row[1],
        full_name=row[2],
        language=row[3],
        main_balance=_safe_float(row[4]),
        pending_balance=_safe_float(row[5]),
        total_completed_gmails=int(row[6] or 0),
        total_strikes=int(row[7] or 0),
        is_banned=bool(row[8]),
        block_until=row[9],
        created_at=row[10],
        referred_by=int(row[11]) if row[11] is not None else None,
        referral_count=int(row[12] or 0),
        qualified_referrals=int(row[13] or 0),
        referral_earnings=_safe_float(row[14]),
    )


DEFAULT_REF_BONUS_USD = 0.10
DEFAULT_USD_TO_BDT_RATE = 125.00


def _get_referral_reward_config(db) -> tuple[float, float]:
    """Read (ref_bonus_usd, usd_to_bdt_rate) from short-TTL cache or bot_settings table."""
    ref_bonus = DEFAULT_REF_BONUS_USD
    bdt_rate = DEFAULT_USD_TO_BDT_RATE
    cached = get_cached_settings()
    if isinstance(cached, dict) and cached:
        raw_bonus = cached.get("ref_bonus")
        raw_rate = cached.get("usd_to_bdt_rate")
        if raw_bonus not in (None, ""):
            val = _safe_float(raw_bonus, DEFAULT_REF_BONUS_USD)
            ref_bonus = max(0.0, val)
        if raw_rate not in (None, ""):
            val_r = _safe_float(raw_rate, DEFAULT_USD_TO_BDT_RATE)
            if val_r > 0:
                bdt_rate = val_r
        return ref_bonus, bdt_rate

    try:
        rows = db.execute(
            "SELECT key_name, key_value FROM bot_settings WHERE key_name IN ('ref_bonus', 'usd_to_bdt_rate')"
        ).fetchall() or []
        for k, v in rows:
            if k == "ref_bonus" and v not in (None, ""):
                ref_bonus = max(0.0, _safe_float(v, DEFAULT_REF_BONUS_USD))
            elif k == "usd_to_bdt_rate" and v not in (None, ""):
                val_r = _safe_float(v, DEFAULT_USD_TO_BDT_RATE)
                if val_r > 0:
                    bdt_rate = val_r
    except Exception:
        pass
    return ref_bonus, bdt_rate


def _dispatch_referral_join_notification(
    *,
    referrer_id: int,
    referred_telegram_id: int,
    referred_username: str | None,
    referred_full_name: str | None,
    bonus_usd: float,
    usd_to_bdt_rate: float,
    total_referrals: int,
    total_referral_earnings_usd: float,
    new_balance_usd: float,
) -> None:
    """Fire the Bengali referrer Telegram notification asynchronously so /start never blocks or fails."""
    def _send():
        try:
            notify_referral_joined(
                referrer_id=referrer_id,
                referred_telegram_id=referred_telegram_id,
                referred_username=referred_username,
                referred_full_name=referred_full_name,
                bonus_usd=bonus_usd,
                usd_to_bdt_rate=usd_to_bdt_rate,
                total_referrals=total_referrals,
                total_referral_earnings_usd=total_referral_earnings_usd,
                new_balance_usd=new_balance_usd,
            )
        except Exception:
            pass

    try:
        t = threading.Thread(target=_send, name=f"ref-notify-{referrer_id}", daemon=True)
        t.start()
    except Exception:
        pass


@router.post("/register-user", response_model=UserResponse)
def register_user(user: UserRegister, db=Depends(get_core_db)):
    """Register a new user or update username/full_name atomically.
    For brand-new users joining via a valid referral link (/start ref_<id> or /start <id>):
      - Prevents self-referral and duplicate referral credits on repeat /start.
      - Immediately links referred_by, marks referral_rewarded=1 (no double-credit on later approval),
        increments referrer's referral_count & qualified_referrals, credits ref_bonus to referrer's
        main_balance and cumulative referral_earnings, invalidates both users' caches, and sends
        an instant non-blocking Bengali Telegram notification to the referrer."""
    ensure_gmail_schema(db)
    now = datetime.now(timezone.utc).isoformat()
    full_name = (user.full_name or "").strip() or None

    # Fast, atomic, brand-new-user-only referral attribution + instant bonus credit
    if user.referred_by is not None:
        try:
            candidate_ref = int(user.referred_by)
        except (ValueError, TypeError):
            candidate_ref = 0
        if candidate_ref > 0 and candidate_ref != user.telegram_id:
            try:
                inserted = db.execute(
                    """
                    INSERT INTO users (telegram_id, username, full_name, referred_by, referral_rewarded, created_at)
                    SELECT ?, ?, ?, r.telegram_id, 1, ?
                    FROM users r
                    WHERE r.telegram_id = ? AND COALESCE(r.is_banned, 0) = 0
                    ON CONFLICT(telegram_id) DO NOTHING
                    RETURNING telegram_id, username, full_name, language, main_balance, pending_balance,
                              total_completed_gmails, total_strikes, is_banned, block_until, created_at,
                              referred_by, referral_count, qualified_referrals, referral_earnings
                    """,
                    [user.telegram_id, user.username, full_name, now, candidate_ref],
                ).fetchone()
                if inserted is not None:
                    ref_bonus, bdt_rate = _get_referral_reward_config(db)
                    ref_upd = db.execute(
                        """
                        UPDATE users
                        SET referral_count = COALESCE(referral_count, 0) + 1,
                            qualified_referrals = COALESCE(qualified_referrals, 0) + 1,
                            main_balance = COALESCE(main_balance, 0) + ?,
                            referral_earnings = COALESCE(referral_earnings, 0) + ?
                        WHERE telegram_id = ? AND COALESCE(is_banned, 0) = 0
                        RETURNING main_balance, referral_count, referral_earnings
                        """,
                        [ref_bonus, ref_bonus, candidate_ref],
                    ).fetchone()
                    db.commit()
                    invalidate_user_cache(user.telegram_id)
                    invalidate_user_cache(candidate_ref)

                    if ref_upd is not None:
                        ref_new_bal = _safe_float(ref_upd[0], 0.0)
                        ref_total_count = int(ref_upd[1] or 1)
                        ref_total_earn = _safe_float(ref_upd[2], ref_bonus)
                        _dispatch_referral_join_notification(
                            referrer_id=candidate_ref,
                            referred_telegram_id=user.telegram_id,
                            referred_username=user.username,
                            referred_full_name=full_name,
                            bonus_usd=ref_bonus,
                            usd_to_bdt_rate=bdt_rate,
                            total_referrals=ref_total_count,
                            total_referral_earnings_usd=ref_total_earn,
                            new_balance_usd=ref_new_bal,
                        )
                    return _user_row_to_response(inserted)
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass

    row = db.execute(
        """
        INSERT INTO users (telegram_id, username, full_name, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(telegram_id) DO UPDATE SET
            username = excluded.username,
            full_name = COALESCE(NULLIF(excluded.full_name, ''), users.full_name)
        RETURNING telegram_id, username, full_name, language, main_balance, pending_balance,
                  total_completed_gmails, total_strikes, is_banned, block_until, created_at,
                  referred_by, referral_count, qualified_referrals, referral_earnings
        """,
        [user.telegram_id, user.username, full_name, now],
    ).fetchone()
    db.commit()
    invalidate_user_cache(user.telegram_id)
    return _user_row_to_response(row)


@router.get("/user-language/{telegram_id}")
def get_user_language(telegram_id: int, db=Depends(get_core_db)):
    """Fetch a specific user's preferred language ('en', 'bn', or None) with short-TTL caching."""
    cached = get_cached_user_lang(telegram_id)
    if cached is not _MISSING:
        return {"telegram_id": telegram_id, "language": cached}

    ensure_gmail_schema(db)
    row = db.execute("SELECT language FROM users WHERE telegram_id = ?", [telegram_id]).fetchone()
    lang = row[0] if row else None
    set_cached_user_lang(telegram_id, lang)
    return {"telegram_id": telegram_id, "language": lang}


@router.post("/user-language/{telegram_id}", response_model=UserResponse)
def set_user_language(telegram_id: int, body: UserLanguageUpdate, db=Depends(get_core_db)):
    """Persist language ('en' or 'bn') strictly for this single user and refresh TTL cache immediately."""
    ensure_gmail_schema(db)
    lang = (body.language or "").strip().lower()
    if lang not in ("en", "bn"):
        raise HTTPException(status_code=400, detail="language must be 'en' or 'bn'")

    now = datetime.now(timezone.utc).isoformat()
    row = db.execute(
        """
        INSERT INTO users (telegram_id, language, created_at)
        VALUES (?, ?, ?)
        ON CONFLICT(telegram_id) DO UPDATE SET language = excluded.language
        RETURNING telegram_id, username, full_name, language, main_balance, pending_balance,
                  total_completed_gmails, total_strikes, is_banned, block_until, created_at,
                  referred_by, referral_count, qualified_referrals, referral_earnings
        """,
        [telegram_id, lang, now],
    ).fetchone()
    db.commit()
    invalidate_user_lang_cache(telegram_id)
    invalidate_user_cache(telegram_id)
    set_cached_user_lang(telegram_id, lang)

    return _user_row_to_response(row)


@router.get("/settings")
def get_settings(response: Response, db=Depends(get_core_db)):
    """Fetch all bot_settings with short-TTL caching (invalidated immediately on admin settings update)."""
    cached = get_cached_settings()
    if cached is not None:
        welcome_payload = get_persistent_welcome_payload()
        ver = welcome_payload["version"] if welcome_payload is not None else compute_welcome_version(cached)
        response.headers["X-Welcome-Version"] = ver
        return cached
    rows = db.execute("SELECT key_name, key_value FROM bot_settings").fetchall() or []
    result = {str(r[0]): ("" if r[1] is None else str(r[1])) for r in rows}
    result.setdefault("bot_stopped", "false")
    result.setdefault("bot_stop_channel_link", "")
    set_cached_settings(result)
    welcome_payload = set_persistent_welcome_payload(result)
    response.headers["X-Welcome-Version"] = welcome_payload["version"]
    return result


@router.get("/welcome-message")
def get_welcome_message(request: Request, response: Response, db=Depends(get_core_db)):
    """
    Serve `/start` welcome message settings + version/ETag from the persistent zero-expiry
    in-memory cache. Only hits the database on cold start or after an admin settings update.
    Supports `If-None-Match` for zero-payload version checks by standalone bots.
    """
    payload = get_persistent_welcome_payload()
    if payload is None:
        rows = db.execute("SELECT key_name, key_value FROM bot_settings").fetchall() or []
        result = {str(r[0]): ("" if r[1] is None else str(r[1])) for r in rows}
        result.setdefault("bot_stopped", "false")
        result.setdefault("bot_stop_channel_link", "")
        set_cached_settings(result)
        payload = set_persistent_welcome_payload(result)

    version = payload["version"]
    etag = f'"{version}"'
    if_none_match = (request.headers.get("if-none-match") or "").strip()
    if if_none_match in (etag, version):
        return Response(
            status_code=304,
            headers={"ETag": etag, "X-Welcome-Version": version},
        )

    response.headers["ETag"] = etag
    response.headers["X-Welcome-Version"] = version
    return payload


def _get_cached_setting_float(db, key_name: str, default: float = 0.0) -> float:
    """Read a numeric setting from short-TTL backend cache, falling back to DB only on cache miss."""
    cached = get_cached_settings()
    if cached is not None and cached.get(key_name) not in (None, ""):
        return _safe_float(cached.get(key_name), default)
    row = db.execute("SELECT key_value FROM bot_settings WHERE key_name = ?", [key_name]).fetchone()
    return _safe_float(row[0] if row else None, default)


@router.get("/assign-task/{telegram_id}", response_model=AssignTaskResponse)
def assign_task(telegram_id: int, db=Depends(get_db)):
    """Assign a persistent recovery Gmail + generated credentials with minimal DB round-trips."""
    ensure_gmail_schema(db)

    # Single round-trip: fetch user ban/block status + 2 most recent submission timestamps for rate-limit
    row = db.execute(
        """
        SELECT
            u.is_banned,
            u.block_until,
            (SELECT submitted_at FROM submissions WHERE telegram_id = u.telegram_id
             ORDER BY COALESCE(submitted_at, '') DESC, id DESC LIMIT 1 OFFSET 0),
            (SELECT submitted_at FROM submissions WHERE telegram_id = u.telegram_id
             ORDER BY COALESCE(submitted_at, '') DESC, id DESC LIMIT 1 OFFSET 1)
        FROM users u
        WHERE u.telegram_id = ?
        """,
        [telegram_id],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="User not found. Please send /start first.")

    is_banned, block_until, sub1_at, sub2_at = row

    if is_banned:
        raise HTTPException(status_code=403, detail="Your account has been banned.")

    # Check explicit admin temporary restriction if set
    if block_until:
        try:
            block_dt = datetime.fromisoformat(str(block_until).replace("Z", "+00:00"))
            if block_dt.tzinfo is None:
                block_dt = block_dt.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            if now < block_dt:
                remaining = block_dt - now
                hours = int(remaining.total_seconds() // 3600)
                mins = int((remaining.total_seconds() % 3600) // 60)
                raise HTTPException(
                    status_code=403,
                    detail=f"Your account is temporarily restricted. Unblocks in {hours}h {mins}m.",
                )
        except HTTPException:
            raise
        except Exception:
            pass
        db.execute("UPDATE users SET block_until = NULL WHERE telegram_id = ?", [telegram_id])

    # Enforce per-user rolling submission rate limit using pre-fetched timestamps (0 extra DB queries)
    window_minutes = _get_submission_rate_limit_minutes(db)
    _enforce_rate_limit_from_timestamps([sub1_at, sub2_at], window_minutes)

    # Single atomic UPDATE ... RETURNING picks least-used active recovery email and increments usage_count
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    expires_iso = (now_dt + timedelta(seconds=TASK_EXPIRY_SECONDS)).isoformat()
    rec_row = db.execute(
        """
        UPDATE recovery_emails
        SET usage_count = COALESCE(usage_count, 0) + 1, last_used_at = ?
        WHERE id = (
            SELECT id FROM recovery_emails
            WHERE COALESCE(is_active, 1) = 1
              AND app_password IS NOT NULL
              AND TRIM(app_password) != ''
            ORDER BY COALESCE(usage_count, 0) ASC, id ASC
            LIMIT 1
        )
        RETURNING id, email
        """,
        [now_iso],
    ).fetchone()
    if not rec_row:
        raise HTTPException(
            status_code=404,
            detail="No verified active recovery emails are configured right now. Please try again later.",
        )

    recovery_email = str(rec_row[1]).strip()
    db.commit()

    first_name, last_name, email, password = _generate_gmail_credentials(db)

    return AssignTaskResponse(
        email=email,
        password=password,
        recovery_email=recovery_email,
        first_name=first_name,
        last_name=last_name,
        assigned_at=now_iso,
        expires_at=expires_iso,
    )


@router.post("/verify-recovery-check", response_model=RecoveryVerifyCheckResponse)
def verify_recovery_check(
    req: RecoveryVerifyCheckRequest,
    db=Depends(get_db),
    *,
    imap_factory=None,
):
    """Run one non-blocking IMAP check on the assigned recovery email inbox (App Password never leaves backend).
    Atomically claims the matched Message-ID in verified_recovery_messages for anti-reuse protection."""
    ensure_gmail_schema(db)
    rec_email = (req.recovery_email or "").strip().lower()
    sub_email = (req.email or "").strip().lower()
    if not rec_email or not sub_email:
        return RecoveryVerifyCheckResponse(status="not_found", detail="Missing email or recovery_email")

    rec_row = db.execute(
        "SELECT app_password FROM recovery_emails WHERE LOWER(email) = ?",
        [rec_email],
    ).fetchone()
    app_pw = normalize_app_password(rec_row[0] if rec_row else None)
    if not app_pw:
        return RecoveryVerifyCheckResponse(status="no_app_password")

    # Fetch already-claimed Message-IDs for this recovery inbox so we skip reused notifications
    used_rows = db.execute(
        "SELECT message_id FROM verified_recovery_messages WHERE LOWER(recovery_email) = ?",
        [rec_email],
    ).fetchall() or []
    used_ids = {str(r[0]).strip().lower() for r in used_rows if r and r[0]}

    since_dt = _parse_utc_timestamp(req.assigned_at) if req.assigned_at else None
    result = check_recovery_inbox_once(
        rec_email,
        app_pw,
        sub_email,
        since_dt=since_dt,
        used_message_ids=used_ids,
        imap_factory=imap_factory,
    )

    if result.get("status") != "matched":
        return RecoveryVerifyCheckResponse(
            status=str(result.get("status") or "not_found"),
            detail=result.get("detail"),
        )

    msg_id = str(result.get("message_id") or "").strip().lower()
    now_iso = datetime.now(timezone.utc).isoformat()
    claimed = db.execute(
        """
        INSERT INTO verified_recovery_messages (message_id, recovery_email, submitted_email, telegram_id, verified_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(message_id) DO NOTHING
        RETURNING message_id
        """,
        [msg_id, rec_email, sub_email, int(req.telegram_id), now_iso],
    ).fetchone()
    db.commit()

    if not claimed:
        # Another concurrent submission claimed this exact Message-ID first — never allow reuse!
        return RecoveryVerifyCheckResponse(status="not_found", detail="Notification Message-ID already used")

    return RecoveryVerifyCheckResponse(
        status="matched",
        message_id=msg_id,
        match_kind=result.get("match_kind"),
    )


@router.post("/record-verification-session", response_model=MessageResponse)
def record_verification_session(req: RecoverySessionRecordRequest, db=Depends(get_db)):
    """Record 1st-attempt warning or 2nd-attempt session cancellation cleanly for audit without touching submissions/balances."""
    ensure_gmail_schema(db)
    now_iso = datetime.now(timezone.utc).isoformat()
    db.execute(
        """
        INSERT INTO recovery_verification_sessions (
            telegram_id, email, recovery_email, attempt_count, status, message_id, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            int(req.telegram_id),
            (req.email or "").strip().lower(),
            (req.recovery_email or "").strip().lower(),
            max(0, int(req.attempt_count or 0)),
            (req.status or "unknown").strip().lower(),
            (req.message_id or "").strip().lower() or None,
            now_iso,
        ],
    )
    db.commit()
    return MessageResponse(message="Verification session recorded")


@router.post("/submit", response_model=MessageResponse)
def submit_account(submission: SubmissionCreate, db=Depends(get_db)):
    """Submit a completed gmail account (normal or 2fa) with minimal DB round-trips in one atomic transaction."""
    ensure_gmail_schema(db)
    now = datetime.now(timezone.utc).isoformat()

    sub_type = (submission.submission_type or "").strip().lower()
    email = (submission.email or "").strip().lower()
    password = (submission.password or "").strip()
    recovery_email = (submission.recovery_email or "").strip() or None
    secret_key_2fa = (submission.secret_key_2fa or "").strip() or None

    if sub_type not in ("normal", "2fa"):
        raise HTTPException(status_code=400, detail="submission_type must be 'normal' or '2fa'")
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="A valid email address is required")
    if not password:
        raise HTTPException(status_code=400, detail="Password is required")
    if sub_type == "2fa" and not secret_key_2fa:
        raise HTTPException(status_code=400, detail="secret_key_2fa is required for 2fa submissions")

    # Enforce 10-minute task expiry server-side when assigned_at is supplied
    if submission.assigned_at:
        assigned_dt = _parse_utc_timestamp(submission.assigned_at)
        if assigned_dt is not None:
            elapsed = (datetime.now(timezone.utc) - assigned_dt).total_seconds()
            if elapsed > TASK_EXPIRY_SECONDS:
                raise HTTPException(
                    status_code=410,
                    detail="This task has expired. Please get a new task to continue.",
                )

    # Single round-trip: fetch user ban/block status + 2 most recent submission timestamps for rate-limit
    user = db.execute(
        """
        SELECT
            u.is_banned,
            u.block_until,
            (SELECT submitted_at FROM submissions WHERE telegram_id = u.telegram_id
             ORDER BY COALESCE(submitted_at, '') DESC, id DESC LIMIT 1 OFFSET 0),
            (SELECT submitted_at FROM submissions WHERE telegram_id = u.telegram_id
             ORDER BY COALESCE(submitted_at, '') DESC, id DESC LIMIT 1 OFFSET 1)
        FROM users u
        WHERE u.telegram_id = ?
        """,
        [submission.telegram_id],
    ).fetchone()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    is_banned, block_until, sub1_at, sub2_at = user
    if bool(is_banned):
        raise HTTPException(status_code=403, detail="Your account has been banned.")
    if block_until:
        try:
            block_dt = datetime.fromisoformat(str(block_until).replace("Z", "+00:00"))
            if block_dt.tzinfo is None:
                block_dt = block_dt.replace(tzinfo=timezone.utc)
            now_dt = datetime.now(timezone.utc)
            if now_dt < block_dt:
                remaining = block_dt - now_dt
                hours = int(remaining.total_seconds() // 3600)
                mins = int((remaining.total_seconds() % 3600) // 60)
                raise HTTPException(
                    status_code=403,
                    detail=f"Your account is temporarily restricted. Unblocks in {hours}h {mins}m.",
                )
        except HTTPException:
            raise
        except Exception:
            pass
        db.execute("UPDATE users SET block_until = NULL WHERE telegram_id = ?", [submission.telegram_id])

    # Enforce per-user rolling submission rate limit using pre-fetched timestamps (0 extra DB queries)
    window_minutes = _get_submission_rate_limit_minutes(db)
    _enforce_rate_limit_from_timestamps([sub1_at, sub2_at], window_minutes)

    # Read reward rate from short-TTL settings cache (falls back to DB on miss)
    rate_key = "normal_rate" if sub_type == "normal" else "two_fa_rate"
    rate = _get_cached_setting_float(db, rate_key, 0.0)

    # STRICT RECOVERY-VERIFICATION GATE:
    # NEVER create/persist a submission unless a real IMAP-verified Message-ID was atomically claimed
    # in verified_recovery_messages for this exact (email, recovery_email, telegram_id) and has not
    # already been attached to any prior submission. (NEVER auto-approves — ALWAYS saves as 'pending'.)
    candidate_msg_id = (submission.verification_message_id or "").strip().lower()
    if not (submission.recovery_verified and candidate_msg_id and recovery_email):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "recovery_not_verified",
                "message": "Recovery email IMAP verification is required before submitting to admin.",
            },
        )

    vrow = db.execute(
        "SELECT message_id, verified_at, LOWER(recovery_email) FROM verified_recovery_messages "
        "WHERE message_id = ? AND LOWER(submitted_email) = ? AND telegram_id = ?",
        [candidate_msg_id, email, int(submission.telegram_id)],
    ).fetchone()
    if not vrow or str(vrow[2] or "").strip().lower() != recovery_email.lower():
        raise HTTPException(
            status_code=400,
            detail={
                "code": "recovery_not_verified",
                "message": "No valid IMAP recovery verification record matched this submission.",
            },
        )

    already_attached = db.execute(
        "SELECT 1 FROM submissions WHERE LOWER(COALESCE(verification_message_id, '')) = ?",
        [candidate_msg_id],
    ).fetchone()
    if already_attached:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "verification_message_reused",
                "message": "This recovery verification notification has already been used for another submission.",
            },
        )

    verified_flag = 1
    verified_msg_id = str(vrow[0])
    verified_at = str(vrow[1] or now)
    verification_status = "verified"

    # Insert verified submission (ALWAYS 'pending' for manual admin approval) + credit pending_balance atomically
    try:
        db.execute(
            """
            INSERT INTO submissions (
                telegram_id, submission_type, email, password,
                recovery_email, secret_key_2fa, status, exported,
                recovery_verified, recovery_verified_at, verification_message_id, verification_status,
                submitted_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 'pending', 0, ?, ?, ?, ?, ?)
            """,
            [
                submission.telegram_id,
                sub_type,
                email,
                password,
                recovery_email,
                secret_key_2fa,
                verified_flag,
                verified_at,
                verified_msg_id,
                verification_status,
                now,
            ],
        )
        db.execute(
            "UPDATE users SET pending_balance = COALESCE(pending_balance, 0) + ? WHERE telegram_id = ?",
            [rate, submission.telegram_id],
        )
        db.commit()
    except Exception as e:
        db.rollback()
        err_up = str(e).upper()
        if getattr(e, "pgcode", None) == "23505" or "UNIQUE" in err_up or "DUPLICATE KEY" in err_up:
            raise HTTPException(status_code=409, detail="This email has already been submitted")
        raise

    invalidate_user_cache(submission.telegram_id)

    return MessageResponse(message="Submission received successfully")


@router.post("/withdraw-request", response_model=MessageResponse)
def withdraw_request(req: WithdrawalRequest, db=Depends(get_core_db)):
    """Create a withdrawal request with optimistic single-query atomic deduction & cached min_withdrawal."""
    now = datetime.now(timezone.utc).isoformat()

    if not math.isfinite(req.amount) or req.amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")
    req_amount = round(float(req.amount), 2)

    min_wd = _get_cached_setting_float(db, "min_withdrawal", 0.0)
    if req_amount < min_wd:
        raise HTTPException(status_code=400, detail=f"Minimum withdrawal is ${min_wd:.2f}")

    # Optimistic single-query atomic balance deduction (eliminates pre-SELECT on the happy path)
    deducted = db.execute(
        "UPDATE users SET main_balance = COALESCE(main_balance, 0) - ? "
        "WHERE telegram_id = ? AND COALESCE(main_balance, 0) >= ? "
        "RETURNING main_balance",
        [req_amount, req.telegram_id, req_amount],
    ).fetchone()
    if not deducted:
        db.rollback()
        row = db.execute("SELECT main_balance FROM users WHERE telegram_id = ?", [req.telegram_id]).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="User not found")
        main_balance = _safe_float(row[0], 0.0)
        raise HTTPException(status_code=400, detail=f"Insufficient balance. Available: ${main_balance:.2f}")

    db.execute(
        "INSERT INTO withdrawals (telegram_id, method, wallet_or_number, amount, status, requested_at) "
        "VALUES (?, ?, ?, ?, 'pending', ?)",
        [req.telegram_id, req.method, req.wallet_or_number, req_amount, now],
    )
    db.commit()
    invalidate_user_cache(req.telegram_id)
    return MessageResponse(message="Withdrawal request submitted successfully")


@router.get("/balance/{telegram_id}", response_model=BalanceResponse)
def get_balance(telegram_id: int, db=Depends(get_core_db)):
    """Get user balances."""
    row = db.execute("SELECT main_balance, pending_balance FROM users WHERE telegram_id = ?", [telegram_id]).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="User not found")
    return BalanceResponse(
        main_balance=_safe_float(row[0], 0.0),
        pending_balance=_safe_float(row[1], 0.0),
    )


@router.get("/user-info/{telegram_id}", response_model=UserResponse)
def get_user_info(telegram_id: int, db=Depends(get_core_db)):
    """Get full user profile + stats + preferred language (15s per-user TTL cache, invalidated on mutations)."""
    cached = get_cached_user_profile(telegram_id)
    if cached is not None:
        return UserResponse(**cached)

    ensure_gmail_schema(db)
    row = db.execute(
        "SELECT telegram_id, username, full_name, language, main_balance, pending_balance, "
        "total_completed_gmails, total_strikes, is_banned, block_until, created_at, "
        "referred_by, referral_count, qualified_referrals, referral_earnings "
        "FROM users WHERE telegram_id = ?",
        [telegram_id],
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="User not found")
    payload = {
        "telegram_id": int(row[0]),
        "username": row[1],
        "full_name": row[2],
        "language": row[3],
        "main_balance": _safe_float(row[4], 0.0),
        "pending_balance": _safe_float(row[5], 0.0),
        "total_completed_gmails": int(row[6] or 0),
        "total_strikes": int(row[7] or 0),
        "is_banned": bool(row[8]),
        "block_until": row[9],
        "created_at": row[10],
        "referred_by": int(row[11]) if row[11] is not None else None,
        "referral_count": int(row[12] or 0),
        "qualified_referrals": int(row[13] or 0),
        "referral_earnings": _safe_float(row[14], 0.0),
    }
    set_cached_user_profile(telegram_id, payload)
    return UserResponse(**payload)


def _parse_utc_timestamp(raw) -> datetime | None:
    """Parse ISO-8601 or SQLite 'YYYY-MM-DD HH:MM:SS' timestamps into timezone-aware UTC datetimes."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt
    except Exception:
        return None


@router.get("/user-submissions/{telegram_id}", response_model=list[UserSubmissionHistoryItem])
def get_user_recent_submissions(
    telegram_id: int,
    days: int = Query(default=7, ge=1, le=90),
    gmail=Depends(get_gmail_db),
):
    """Return a user's Gmail submissions from the last *days* (15s per-user TTL cache, invalidated on mutations)."""
    cached = get_cached_user_submissions(telegram_id, int(days))
    if cached is not None:
        return [UserSubmissionHistoryItem(**item) for item in cached]

    ensure_gmail_schema(gmail)
    rows = gmail.execute(
        "SELECT id, submission_type, email, status, submitted_at "
        "FROM submissions "
        "WHERE telegram_id = ? "
        "ORDER BY COALESCE(submitted_at, '') DESC, id DESC",
        [telegram_id],
    ).fetchall() or []

    cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))
    recent: list[tuple[datetime, int, dict]] = []
    for r in rows:
        dt = _parse_utc_timestamp(r[4])
        if dt is None or dt < cutoff:
            continue
        sub_id = int(r[0] or 0)
        recent.append((
            dt,
            sub_id,
            {
                "id": sub_id,
                "submission_type": str(r[1] or "normal").strip().lower(),
                "email": str(r[2] or "").strip(),
                "status": str(r[3] or "pending").strip().lower(),
                "submitted_at": None if r[4] is None else str(r[4]),
            },
        ))

    recent.sort(key=lambda item: (item[0], item[1]), reverse=True)
    items = [item[2] for item in recent]
    set_cached_user_submissions(telegram_id, int(days), items)
    return [UserSubmissionHistoryItem(**item) for item in items]


@router.get("/user-withdrawals/{telegram_id}")
def get_user_recent_withdrawals(
    telegram_id: int,
    days: int = Query(default=7, ge=1, le=90),
    db=Depends(get_core_db),
):
    """Return a user's withdrawal requests from the last *days* (>= now - days)."""
    ensure_gmail_schema(db)
    rows = db.execute(
        "SELECT id, method, wallet_or_number, amount, status, requested_at "
        "FROM withdrawals "
        "WHERE telegram_id = ? "
        "ORDER BY COALESCE(requested_at, '') DESC, id DESC",
        [telegram_id],
    ).fetchall() or []

    cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))
    recent: list[tuple[datetime, int, dict]] = []
    for r in rows:
        dt = _parse_utc_timestamp(r[5])
        if dt is None or dt < cutoff:
            continue
        wid = int(r[0] or 0)
        recent.append((
            dt,
            wid,
            {
                "id": wid,
                "method": str(r[1] or "").strip(),
                "wallet_or_number": str(r[2] or "").strip(),
                "amount": _safe_float(r[3], 0.0),
                "status": str(r[4] or "pending").strip().lower(),
                "requested_at": None if r[5] is None else str(r[5]),
            },
        ))

    recent.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [item[2] for item in recent]
