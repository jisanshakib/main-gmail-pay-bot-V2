"""
Asynchronous-ready Gmail IMAP recovery-email verification engine.
Uses Python stdlib `imaplib` (executed via `asyncio.to_thread` from async callers) to poll
`imap.gmail.com:993` for Google's `no-reply@accounts.google.com` recovery-added notifications.

Key guarantees:
  - Supports exact/normalized Gmail matching (dot-insensitive local part + googlemail.com alias)
    AND Google masked-address fallback (e.g., `a***z@gmail.com`, `al••••23@gmail.com`).
  - Enforces submission time-window filtering so old unrelated emails never falsely match.
  - Enforces unique RFC-822 `Message-ID` anti-reuse (with deterministic SHA-256 fallback).
  - Never exposes saved App Passwords in logs or responses.
"""

from __future__ import annotations

import email
import hashlib
import html as html_lib
import imaplib
import logging
import re
import socket
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.utils import parsedate_to_datetime
from typing import Callable, Optional

logger = logging.getLogger(__name__)

IMAP_HOST = "imap.gmail.com"
IMAP_PORT = 993
GOOGLE_RECOVERY_SENDER = "no-reply@accounts.google.com"

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_EMAIL_RE = re.compile(r"\b([A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@(?:gmail|googlemail)\.com)\b", re.IGNORECASE)
_MASKED_EMAIL_RE = re.compile(
    r"\b([A-Za-z0-9][A-Za-z0-9._-]{0,5})([*•·\.]{2,})([A-Za-z0-9._-]{0,5})@(?:gmail|googlemail)\.com\b",
    re.IGNORECASE,
)

# Keywords confirming the Google notification is about adding/setting a recovery email
_RECOVERY_KEYWORDS = (
    "recovery email",
    "recovery address",
    "added as a recovery",
    "added as the recovery",
    "added as your recovery",
    "set as a recovery",
    "new recovery",
    "security alert",
    "google account",
    "রিকভারি ইমেইল",
    "রিকভারি অ্যাড্রেস",
)


def normalize_app_password(raw: Optional[str]) -> str:
    """Strip spaces/hyphens from a 16-char Gmail App Password (returns '' if empty)."""
    if raw is None:
        return ""
    return re.sub(r"[\s\-]+", "", str(raw).strip())


def validate_app_password(raw: Optional[str]) -> str:
    """Validate and normalize a Gmail App Password. Empty string clears it; non-empty must be 16 alphanumeric chars."""
    clean = normalize_app_password(raw)
    if not clean:
        return ""
    if len(clean) != 16 or not clean.isalnum():
        raise ValueError("Gmail App Password must be exactly 16 letters/digits (spaces are ignored).")
    return clean


def mask_app_password(raw: Optional[str]) -> Optional[str]:
    """Return a masked display string like '•••• •••• •••• abcd', or None if unset."""
    clean = normalize_app_password(raw)
    if not clean:
        return None
    tail = clean[-4:] if len(clean) >= 4 else clean
    return f"•••• •••• •••• {tail}"


def verify_imap_credentials(
    recovery_email: str,
    app_password: str,
    *,
    imap_host: str = IMAP_HOST,
    imap_port: int = IMAP_PORT,
    timeout: int = 12,
    imap_factory: Optional[Callable[..., imaplib.IMAP4_SSL]] = None,
) -> tuple[bool, str]:
    """Verify live Gmail IMAP login and read-only INBOX capability for a recovery email + 16-digit App Password.
    Returns (True, 'IMAP verified') on success or (False, actionable_reason) on failure."""
    rec_email = (recovery_email or "").strip().lower()
    if not rec_email or "@" not in rec_email:
        return False, "A valid recovery Gmail address is required."

    try:
        clean_pw = validate_app_password(app_password)
    except ValueError as exc:
        return False, str(exc)

    if not clean_pw:
        return False, "A 16-digit Gmail App Password is required for automatic IMAP verification."

    factory = imap_factory or imaplib.IMAP4_SSL
    conn = None
    try:
        conn = factory(imap_host, imap_port, timeout=timeout)
        typ, _ = conn.login(rec_email, clean_pw)
        if typ != "OK":
            return False, "Gmail IMAP authentication failed. Verify 2-Step Verification and your 16-digit App Password."
        sel_status, _ = conn.select("INBOX", readonly=True)
        if sel_status != "OK":
            return False, "IMAP login succeeded, but INBOX could not be opened. Ensure IMAP access is enabled in Gmail settings."
        return True, "IMAP login and INBOX access verified."
    except imaplib.IMAP4.error as exc:
        logger.warning("[IMAP] Credential check failed for %s: %s", rec_email, exc)
        return (
            False,
            f"Gmail IMAP authentication failed ({exc}). Enable 2-Step Verification and use a valid 16-digit App Password.",
        )
    except (TimeoutError, socket.timeout):
        logger.warning("[IMAP] Credential check timed out for %s", rec_email)
        return False, f"Connection to {imap_host}:{imap_port} timed out after {timeout}s. Please check network/firewall and retry."
    except socket.gaierror as exc:
        logger.warning("[IMAP] DNS resolution failed for %s: %s", rec_email, exc)
        return False, f"Could not resolve {imap_host} ({exc}). Please check server internet access."
    except Exception as exc:
        logger.warning("[IMAP] Credential check error for %s: %s", rec_email, exc)
        return False, f"Could not connect to Gmail IMAP ({exc})."
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass


def normalize_gmail_address(addr: str) -> str:
    """Canonicalize a Gmail address (lowercase, googlemail->gmail, dot-insensitive local part)."""
    cleaned = (addr or "").strip().lower()
    if "@" not in cleaned:
        return cleaned
    local, domain = cleaned.split("@", 1)
    if domain in ("gmail.com", "googlemail.com"):
        local = local.split("+", 1)[0].replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def _has_recovery_intent(text_lower: str) -> bool:
    return any(kw in text_lower for kw in _RECOVERY_KEYWORDS)


def matches_submitted_gmail(text: str, submitted_email: str) -> tuple[bool, str]:
    """Check whether *text* (Subject + Body of a Google notification) matches *submitted_email*.
    Returns (matched, match_kind) where match_kind is 'exact', 'masked', or ''."""
    target_norm = normalize_gmail_address(submitted_email)
    if not target_norm or "@" not in target_norm:
        return False, ""

    target_raw_local = submitted_email.strip().lower().split("@", 1)[0]
    target_norm_local = target_norm.split("@", 1)[0]

    body_text = text or ""
    body_lower = body_text.lower()
    if not _has_recovery_intent(body_lower):
        return False, ""

    # 1. Exact / dot-normalized Gmail match
    for match in _EMAIL_RE.finditer(body_text):
        found = match.group(1)
        if normalize_gmail_address(found) == target_norm:
            return True, "exact"

    # 2. Masked Gmail fallback (e.g., a***z@gmail.com, al••••23@gmail.com, a...z@gmail.com)
    for match in _MASKED_EMAIL_RE.finditer(body_text):
        prefix = (match.group(1) or "").lower().replace(".", "")
        mask_chars = match.group(2) or ""
        suffix = (match.group(3) or "").lower().replace(".", "")
        # Require actual masking characters (avoid matching plain dot-separated emails)
        if not any(ch in mask_chars for ch in ("*", "•", "·")) and len(mask_chars) < 3:
            continue
        if not prefix:
            continue
        for candidate_local in (target_norm_local, target_raw_local.replace(".", "")):
            if not candidate_local:
                continue
            if len(candidate_local) < len(prefix) + len(suffix):
                continue
            if candidate_local.startswith(prefix) and (not suffix or candidate_local.endswith(suffix)):
                return True, "masked"

    return False, ""


def _decode_mime_header(raw_val: Optional[str]) -> str:
    if not raw_val:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(raw_val):
        if isinstance(chunk, bytes):
            enc = charset or "utf-8"
            try:
                parts.append(chunk.decode(enc, errors="replace"))
            except LookupError:
                parts.append(chunk.decode("utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts)


def _extract_message_text(msg: email.message.Message) -> str:
    """Extract readable text from Subject + text/plain + stripped text/html parts."""
    chunks: list[str] = []
    subj = _decode_mime_header(msg.get("Subject"))
    if subj:
        chunks.append(subj)

    if msg.is_multipart():
        for part in msg.walk():
            ctype = (part.get_content_type() or "").lower()
            disp = (part.get("Content-Disposition") or "").lower()
            if "attachment" in disp or ctype not in ("text/plain", "text/html"):
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                decoded = payload.decode(charset, errors="replace")
            except LookupError:
                decoded = payload.decode("utf-8", errors="replace")
            if ctype == "text/html":
                decoded = html_lib.unescape(_TAG_RE.sub(" ", decoded))
            chunks.append(decoded)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            try:
                decoded = payload.decode(charset, errors="replace")
            except LookupError:
                decoded = payload.decode("utf-8", errors="replace")
            if (msg.get_content_type() or "").lower() == "text/html":
                decoded = html_lib.unescape(_TAG_RE.sub(" ", decoded))
            chunks.append(decoded)

    return _WS_RE.sub(" ", " ".join(chunks)).strip()


def _extract_message_id(msg: email.message.Message, raw_bytes: bytes) -> str:
    raw_id = (msg.get("Message-ID") or msg.get("Message-Id") or "").strip()
    if raw_id:
        return raw_id.lower()
    digest = hashlib.sha256(raw_bytes).hexdigest()
    return f"<sha256:{digest}>"


def _parse_msg_datetime(msg: email.message.Message) -> Optional[datetime]:
    raw_date = msg.get("Date")
    if not raw_date:
        return None
    try:
        dt = parsedate_to_datetime(raw_date)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt
    except Exception:
        return None


def check_recovery_inbox_once(
    recovery_email: str,
    app_password: str,
    submitted_email: str,
    *,
    since_dt: Optional[datetime] = None,
    used_message_ids: Optional[set[str]] = None,
    imap_host: str = IMAP_HOST,
    imap_port: int = IMAP_PORT,
    timeout: int = 12,
    max_messages: int = 25,
    imap_factory: Optional[Callable[..., imaplib.IMAP4_SSL]] = None,
) -> dict:
    """Run one read-only IMAP check on *recovery_email* for a Google recovery-added notification
    matching *submitted_email* within the submission window.

    Returns dict:
      - {"status": "matched", "message_id": "...", "match_kind": "exact"|"masked"}
      - {"status": "not_found"}
      - {"status": "imap_error", "detail": "..."}
    """
    rec_email = (recovery_email or "").strip().lower()
    clean_pw = normalize_app_password(app_password)
    if not rec_email or not clean_pw:
        return {"status": "no_app_password"}

    now_utc = datetime.now(timezone.utc)
    # Allow 3 minutes of clock skew before task assignment; default lookback 15 minutes
    window_start = (since_dt.astimezone(timezone.utc) - timedelta(minutes=3)) if since_dt else (now_utc - timedelta(minutes=15))
    seen_ids = {m.strip().lower() for m in (used_message_ids or set()) if m}

    factory = imap_factory or imaplib.IMAP4_SSL
    conn = None
    try:
        conn = factory(imap_host, imap_port, timeout=timeout)
        conn.login(rec_email, clean_pw)
        sel_status, _ = conn.select("INBOX", readonly=True)
        if sel_status != "OK":
            return {"status": "imap_error", "detail": "Could not open recovery INBOX"}

        # Search by Google sender + SINCE date (day granularity in IMAP; exact timestamp verified below)
        since_imap_date = (window_start - timedelta(days=1)).strftime("%d-%b-%Y")
        typ, data = conn.search(None, "FROM", f'"{GOOGLE_RECOVERY_SENDER}"', "SINCE", since_imap_date)
        if typ != "OK" or not data or not data[0]:
            # Fallback broader search in case IMAP server ignores combined criteria
            typ, data = conn.search(None, "FROM", f'"{GOOGLE_RECOVERY_SENDER}"')
        if typ != "OK" or not data or not data[0]:
            return {"status": "not_found"}

        msg_nums = data[0].split()
        # Inspect newest messages first (bounded for speed)
        for num in reversed(msg_nums[-max_messages:]):
            ftyp, fdata = conn.fetch(num, "(RFC822)")
            if ftyp != "OK" or not fdata:
                continue
            raw_bytes = None
            for part in fdata:
                if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                    raw_bytes = bytes(part[1])
                    break
            if not raw_bytes:
                continue

            msg = email.message_from_bytes(raw_bytes)
            from_hdr = _decode_mime_header(msg.get("From")).lower()
            if GOOGLE_RECOVERY_SENDER not in from_hdr:
                continue

            msg_dt = _parse_msg_datetime(msg)
            if msg_dt is not None and msg_dt < window_start:
                continue

            msg_id = _extract_message_id(msg, raw_bytes)
            if msg_id in seen_ids:
                continue

            combined_text = _extract_message_text(msg)
            matched, match_kind = matches_submitted_gmail(combined_text, submitted_email)
            if matched:
                return {
                    "status": "matched",
                    "message_id": msg_id,
                    "match_kind": match_kind,
                }

        return {"status": "not_found"}
    except imaplib.IMAP4.error as exc:
        logger.warning("[IMAP] Auth/IMAP error for %s: %s", rec_email, exc)
        return {"status": "imap_error", "detail": f"IMAP login/fetch failed: {exc}"}
    except Exception as exc:
        logger.warning("[IMAP] Connection error for %s: %s", rec_email, exc)
        return {"status": "imap_error", "detail": f"IMAP connection error: {exc}"}
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass
