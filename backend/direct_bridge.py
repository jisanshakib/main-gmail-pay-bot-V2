"""
Zero-HTTP in-process direct dispatch bridge for embedded Render deployments
(where FastAPI and the Aiogram 3 Telegram bot run inside the same Python process).

Eliminates loopback TCP, HTTP headers, Starlette/CORS middleware, and JSON
serialize/deserialize overhead while invoking the EXACT same `backend.routes.bot`
business logic, rate limits, expiry checks, cache invalidations, and DB pool.
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import HTTPException

from .cache import (
    _MISSING,
    get_cached_settings,
    get_cached_user_lang,
    get_cached_user_profile,
    get_cached_user_submissions,
    get_persistent_welcome_payload,
)
from .database import _open_connection
from .models import (
    PasswordVaultCreate,
    PasswordVaultUpdate,
    RecoverySessionRecordRequest,
    RecoveryVerifyCheckRequest,
    SubmissionCreate,
    UserLanguageUpdate,
    UserRegister,
    WithdrawalRequest,
)
from .routes import admin as admin_routes, bot as bot_routes


class _DummyResponse:
    def __init__(self) -> None:
        self.headers: dict[str, str] = {}


class _DummyRequest:
    def __init__(self) -> None:
        self.headers: dict[str, str] = {}


def _to_dict(model: Any) -> Any:
    if isinstance(model, list):
        return [_to_dict(x) for x in model]
    if hasattr(model, "model_dump"):
        return model.model_dump()
    if hasattr(model, "dict"):
        return model.dict()
    if hasattr(model, "__dict__"):
        return {k: v for k, v in model.__dict__.items() if not k.startswith("_")}
    return model


def _raise_api_error(exc: HTTPException) -> None:
    from bot.api_client import APIError

    raw = exc.detail
    if isinstance(raw, dict):
        msg = str(raw.get("message") or raw.get("detail") or "")
        raise APIError(exc.status_code, msg, data=raw)
    raise APIError(exc.status_code, str(raw or ""))


def _run_with_db(fn):
    db = _open_connection()
    try:
        return fn(db)
    except HTTPException as exc:
        _raise_api_error(exc)
    finally:
        db.close()


# ── Ultra-fast zero-I/O memory cache probes (callable directly on event loop) ─

def try_cached_settings() -> Optional[dict]:
    return get_cached_settings()


def try_cached_welcome_message() -> Optional[dict]:
    return get_persistent_welcome_payload()


def try_cached_user_language(telegram_id: int) -> Any:
    """Return {'telegram_id': tid, 'language': lang} on backend cache hit, else None."""
    val = get_cached_user_lang(telegram_id)
    if val is _MISSING:
        return None
    return {"telegram_id": int(telegram_id), "language": val}


def try_cached_user_info(telegram_id: int) -> Optional[dict]:
    return get_cached_user_profile(telegram_id)


def try_cached_user_submissions(telegram_id: int, days: int = 7) -> Optional[list[dict]]:
    return get_cached_user_submissions(telegram_id, int(days))


# ── Threadpool direct DB calls (invoked via asyncio.to_thread on cache miss/writes) ─

def direct_get_settings() -> dict:
    resp = _DummyResponse()
    return _run_with_db(lambda db: bot_routes.get_settings(response=resp, db=db))


def direct_get_welcome_message() -> dict:
    req = _DummyRequest()
    resp = _DummyResponse()
    return _run_with_db(lambda db: bot_routes.get_welcome_message(request=req, response=resp, db=db))


def direct_register_user(
    telegram_id: int,
    username: str,
    full_name: Optional[str] = None,
    referred_by: Optional[int] = None,
) -> dict:
    body = UserRegister(
        telegram_id=telegram_id,
        username=username,
        full_name=full_name,
        referred_by=referred_by,
    )
    return _to_dict(_run_with_db(lambda db: bot_routes.register_user(body, db=db)))


def direct_get_user_language(telegram_id: int) -> dict:
    return _run_with_db(lambda db: bot_routes.get_user_language(telegram_id, db=db))


def direct_set_user_language(telegram_id: int, language: str) -> dict:
    body = UserLanguageUpdate(language=language)
    return _to_dict(_run_with_db(lambda db: bot_routes.set_user_language(telegram_id, body, db=db)))


def direct_get_user_info(telegram_id: int) -> dict:
    return _to_dict(_run_with_db(lambda db: bot_routes.get_user_info(telegram_id, db=db)))


def direct_get_user_submissions(telegram_id: int, days: int = 7) -> list[dict]:
    return _to_dict(_run_with_db(lambda db: bot_routes.get_user_recent_submissions(telegram_id, days=days, gmail=db)))


def direct_get_user_withdrawals(telegram_id: int, days: int = 7) -> list[dict]:
    return _to_dict(_run_with_db(lambda db: bot_routes.get_user_recent_withdrawals(telegram_id, days=days, db=db)))


def direct_get_balance(telegram_id: int) -> dict:
    return _to_dict(_run_with_db(lambda db: bot_routes.get_balance(telegram_id, db=db)))


def direct_assign_task(telegram_id: int) -> dict:
    return _to_dict(_run_with_db(lambda db: bot_routes.assign_task(telegram_id, db=db)))


def direct_verify_recovery_check(
    telegram_id: int,
    email: str,
    recovery_email: str,
    assigned_at: Optional[str] = None,
) -> dict:
    body = RecoveryVerifyCheckRequest(
        telegram_id=telegram_id,
        email=email,
        recovery_email=recovery_email,
        assigned_at=assigned_at,
    )
    return _to_dict(_run_with_db(lambda db: bot_routes.verify_recovery_check(body, db=db)))


def direct_record_verification_session(
    telegram_id: int,
    email: str,
    recovery_email: str,
    attempt_count: int,
    status: str,
    message_id: Optional[str] = None,
) -> dict:
    body = RecoverySessionRecordRequest(
        telegram_id=telegram_id,
        email=email,
        recovery_email=recovery_email,
        attempt_count=attempt_count,
        status=status,
        message_id=message_id,
    )
    return _to_dict(_run_with_db(lambda db: bot_routes.record_verification_session(body, db=db)))


def direct_submit_account(
    telegram_id: int,
    submission_type: str,
    email: str,
    password: str,
    recovery_email: Optional[str] = None,
    secret_key_2fa: Optional[str] = None,
    assigned_at: Optional[str] = None,
    recovery_verified: bool = False,
    verification_message_id: Optional[str] = None,
) -> dict:
    body = SubmissionCreate(
        telegram_id=telegram_id,
        submission_type=submission_type,
        email=email,
        password=password,
        recovery_email=recovery_email,
        secret_key_2fa=secret_key_2fa,
        assigned_at=assigned_at,
        recovery_verified=recovery_verified,
        verification_message_id=verification_message_id,
    )
    return _to_dict(_run_with_db(lambda db: bot_routes.submit_account(body, db=db)))


def direct_request_withdrawal(
    telegram_id: int,
    method: str,
    wallet_or_number: str,
    amount: float,
) -> dict:
    body = WithdrawalRequest(
        telegram_id=telegram_id,
        method=method,
        wallet_or_number=wallet_or_number,
        amount=amount,
    )
    return _to_dict(_run_with_db(lambda db: bot_routes.withdraw_request(body, db=db)))


def direct_check_recovery_email_health(email_id: int, *, imap_factory=None) -> dict:
    """In-process direct health check for a stored recovery email (never exposes plaintext App Password)."""
    return _to_dict(
        _run_with_db(
            lambda db: admin_routes.check_recovery_email_health(
                email_id,
                admin={"sub": "direct", "role": "owner"},
                db=db,
                imap_factory=imap_factory,
            )
        )
    )


def direct_list_password_vault(status: Optional[str] = None, search: Optional[str] = None) -> list[dict]:
    rows = _run_with_db(
        lambda db: admin_routes.list_password_vault(
            status=status,
            search=search,
            admin={"sub": "direct", "role": "owner"},
            db=db,
        )
    )
    return [_to_dict(r) for r in (rows or [])]


def direct_save_password_vault_entry(payload: dict, *, changed_by: str = "direct") -> dict:
    body = PasswordVaultCreate(**payload)
    return _to_dict(
        _run_with_db(
            lambda db: admin_routes.save_password_vault_entry(
                body,
                admin={"sub": changed_by, "role": "owner"},
                db=db,
            )
        )
    )


def direct_update_password_vault_entry(entry_id: int, payload: dict, *, changed_by: str = "direct") -> dict:
    body = PasswordVaultUpdate(**payload)
    return _to_dict(
        _run_with_db(
            lambda db: admin_routes.update_password_vault_entry(
                entry_id,
                body,
                admin={"sub": changed_by, "role": "owner"},
                db=db,
            )
        )
    )


def direct_delete_password_vault_entry(entry_id: int) -> dict:
    return _to_dict(
        _run_with_db(
            lambda db: admin_routes.delete_password_vault_entry(
                entry_id,
                admin={"sub": "direct", "role": "owner"},
                db=db,
            )
        )
    )
