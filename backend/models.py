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


class SubmissionAction(BaseModel):
    reason: Optional[str] = None


class SubmissionResponse(BaseModel):
    id: int
    telegram_id: int
    submission_type: str = "normal"
    email: str = ""
    password: str = ""
    recovery_email: Optional[str] = None
    secret_key_2fa: Optional[str] = None
    status: str = "pending"
    exported: bool = False
    submitted_at: Optional[str] = None


class UserSubmissionHistoryItem(BaseModel):
    id: int
    submission_type: str = "normal"
    email: str = ""
    status: str = "pending"
    submitted_at: Optional[str] = None


# ── Persistent Recovery Emails ───────────────────────────────────

class RecoveryEmailEntry(BaseModel):
    email: str


class RecoveryEmailBulkUpload(BaseModel):
    entries: List[RecoveryEmailEntry]


class RecoveryEmailToggle(BaseModel):
    is_active: bool


class RecoveryEmailResponse(BaseModel):
    id: int
    email: str
    is_active: bool = True
    usage_count: int = 0
    last_used_at: Optional[str] = None
    created_at: Optional[str] = None
    # Legacy compatibility field
    is_assigned: bool = False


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
