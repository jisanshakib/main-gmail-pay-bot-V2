"""
Pydantic request/response models for all API routes.
"""

from typing import List, Optional

from pydantic import BaseModel


# ── User ──────────────────────────────────────────────────────────

class UserRegister(BaseModel):
    telegram_id: int
    username: Optional[str] = None
    full_name: Optional[str] = None
    referred_by: Optional[int] = None


class UserResponse(BaseModel):
    telegram_id: int
    username: Optional[str] = None
    full_name: Optional[str] = None
    language: Optional[str] = None
    main_balance: float = 0.0
    pending_balance: float = 0.0
    total_completed_gmails: int = 0
    total_strikes: int = 0
    is_banned: bool = False
    block_until: Optional[str] = None
    referred_by: Optional[int] = None
    referral_count: int = 0
    qualified_referrals: int = 0
    referral_earnings: float = 0.0
    created_at: Optional[str] = None


class UserLanguageUpdate(BaseModel):
    language: str  # "en" or "bn"


class UserBanAction(BaseModel):
    ban: bool
    reason: Optional[str] = None


# ── Admin Auth ────────────────────────────────────────────────────

class AdminLogin(BaseModel):
    username: str
    password: str


class AdminCreate(BaseModel):
    username: str
    password: str
    role: str = "admin"


class AdminResponse(BaseModel):
    id: int
    username: str
    role: str


# ── Bot Settings ──────────────────────────────────────────────────

class BotSettingUpdate(BaseModel):
    key_name: str
    key_value: str


class BotSettingsBulkUpdate(BaseModel):
    settings: List[BotSettingUpdate]


class BotPowerUpdate(BaseModel):
    stopped: bool
    password: Optional[str] = None
    channel_link: Optional[str] = None


class BotPowerResponse(BaseModel):
    stopped: bool
    channel_link: str = ""
    message: str


# ── Withdrawals ──────────────────────────────────────────────────

class WithdrawalRequest(BaseModel):
    telegram_id: int
    method: str
    wallet_or_number: str
    amount: float


class WithdrawalAction(BaseModel):
    reason: Optional[str] = None


class WithdrawalResponse(BaseModel):
    id: int
    telegram_id: int
    method: str = ""
    wallet_or_number: str = ""
    amount: float = 0.0
    status: str = "pending"
    requested_at: Optional[str] = None


# ── Submissions ──────────────────────────────────────────────────

class SubmissionCreate(BaseModel):
    telegram_id: int
    submission_type: str  # "normal" or "2fa"
    email: str
    password: str
    recovery_email: Optional[str] = None
    secret_key_2fa: Optional[str] = None
    assigned_at: Optional[str] = None
    recovery_verified: bool = False
    verification_message_id: Optional[str] = None


class SubmissionAction(BaseModel):
    reason: Optional[str] = None


class SubmissionResponse(BaseModel):
    id: int
    telegram_id: int
    username: Optional[str] = None
    submission_type: str = "normal"
    email: str = ""
    password: str = ""
    recovery_email: Optional[str] = None
    secret_key_2fa: Optional[str] = None
    status: str = "pending"
    exported: bool = False
    recovery_verified: bool = False
    recovery_verified_at: Optional[str] = None
    verification_status: str = "unverified"
    submitted_at: Optional[str] = None


class RecoveryVerifyCheckRequest(BaseModel):
    telegram_id: int
    email: str
    recovery_email: str
    assigned_at: Optional[str] = None


class RecoveryVerifyCheckResponse(BaseModel):
    status: str  # "matched" | "not_found" | "no_app_password" | "imap_error"
    message_id: Optional[str] = None
    match_kind: Optional[str] = None
    detail: Optional[str] = None


class RecoverySessionRecordRequest(BaseModel):
    telegram_id: int
    email: str
    recovery_email: str
    attempt_count: int = 1
    status: str  # "warning_sent" | "cancelled" | "verified"
    message_id: Optional[str] = None


class UserSubmissionHistoryItem(BaseModel):
    id: int
    submission_type: str = "normal"
    email: str = ""
    status: str = "pending"
    submitted_at: Optional[str] = None


# ── Persistent Recovery Emails ───────────────────────────────────

class RecoveryEmailEntry(BaseModel):
    email: str
    app_password: Optional[str] = None


class RecoveryEmailBulkUpload(BaseModel):
    entries: List[RecoveryEmailEntry]


class RecoveryEmailToggle(BaseModel):
    is_active: bool


class RecoveryEmailAppPasswordUpdate(BaseModel):
    app_password: str = ""


class RecoveryEmailResponse(BaseModel):
    id: int
    email: str
    is_active: bool = True
    usage_count: int = 0
    last_used_at: Optional[str] = None
    created_at: Optional[str] = None
    has_app_password: bool = False
    app_password_masked: Optional[str] = None
    # Legacy compatibility field
    is_assigned: bool = False


class RecoveryEmailHealthResponse(BaseModel):
    id: int
    email: str
    healthy: bool
    status: str  # "healthy" | "issue"
    detail: str
    has_app_password: bool = False
    app_password_masked: Optional[str] = None
    latency_ms: Optional[int] = None
    checked_at: str


# ── Reset / Password-Changed Vault ───────────────────────────────

class PasswordVaultCreate(BaseModel):
    submission_id: Optional[int] = None
    submission_type: Optional[str] = "normal"
    telegram_id: Optional[int] = None
    username: Optional[str] = None
    email: str
    old_password: Optional[str] = None
    new_password: str
    recovery_email: Optional[str] = None
    secret_key_2fa: Optional[str] = None
    status: Optional[str] = "password_changed"
    notes: Optional[str] = None


class PasswordVaultUpdate(BaseModel):
    new_password: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


class PasswordVaultResponse(BaseModel):
    id: int
    submission_id: Optional[int] = None
    submission_type: str = "normal"
    telegram_id: Optional[int] = None
    username: Optional[str] = None
    email: str
    old_password: Optional[str] = None
    new_password: str
    recovery_email: Optional[str] = None
    secret_key_2fa: Optional[str] = None
    status: str = "password_changed"
    notes: Optional[str] = None
    changed_by: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


# ── Legacy Gmail Pool ────────────────────────────────────────────

class GmailPoolEntry(BaseModel):
    email: str
    password: str
    recovery_email: Optional[str] = None


class GmailPoolBulkUpload(BaseModel):
    entries: List[GmailPoolEntry]


class GmailPoolResponse(BaseModel):
    id: int
    email: str
    password: str
    recovery_email: Optional[str] = None
    is_assigned: bool = False


# ── Admin/Owner Operations ───────────────────────────────────────

class BalanceAdjustment(BaseModel):
    telegram_id: int
    amount: float
    owner_password: Optional[str] = None
    password: Optional[str] = None
    reason: Optional[str] = None


# ── Export ────────────────────────────────────────────────────────

class ExportRequest(BaseModel):
    submission_type: Optional[str] = None  # "normal" or "2fa"
    type: Optional[str] = None             # legacy alias


# ── Strike Info ──────────────────────────────────────────────────

class StrikeInfo(BaseModel):
    total_strikes: int
    is_blocked: bool
    block_until: Optional[str] = None


# ── Dashboard ────────────────────────────────────────────────────

class DashboardStats(BaseModel):
    total_users: int = 0
    pending_submissions: int = 0
    pending_normal: int = 0
    pending_2fa: int = 0
    pending_withdrawals: int = 0
    recovery_total: int = 0
    recovery_available: int = 0
    pool_size: int = 0
    pool_available: int = 0


# ── Generic ──────────────────────────────────────────────────────

class MessageResponse(BaseModel):
    message: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    id: Optional[int] = None
    username: Optional[str] = None
    role: Optional[str] = None


class AssignTaskResponse(BaseModel):
    email: str
    password: str
    recovery_email: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    assigned_at: Optional[str] = None
    expires_at: Optional[str] = None


class BalanceResponse(BaseModel):
    main_balance: float
    pending_balance: float
