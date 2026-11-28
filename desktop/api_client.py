"""
Thread-safe REST API client for the Gmail Bot Admin Panel.
Connects to the Render backend (https://main-gmail-pay-bot-v2.onrender.com) backed by Supabase PostgreSQL.
"""

import base64
import json as json_lib
import threading
import time
from typing import Any, Optional

import requests


def _decode_jwt_payload(token: str) -> dict:
    """Decode JWT payload without verifying signature (for UI display of role/id)."""
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        payload_b64 = parts[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        return json_lib.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
    except Exception:
        return {}


def _normalize_server_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    return url


class ApiClient:
    """Thread-safe synchronous HTTP client wrapping the backend REST API.
    Uses thread-local requests.Session instances so concurrent QThread workers are safe."""

    def __init__(self, server_url: str = "https://main-gmail-pay-bot-v2.onrender.com"):
        self.server_url = _normalize_server_url(server_url)
        self.token: Optional[str] = None
        self._local = threading.local()
        self.timeout = 45  # seconds (accommodates Render free-tier cold starts)

    def _get_session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update({"Content-Type": "application/json"})
            self._local.session = sess
        return sess

    # ------------------------------------------------------------------ auth
    def _auth_headers(self) -> dict:
        if self.token:
            return {"Authorization": f"Bearer {self.token}"}
        return {}

    def _url(self, path: str) -> str:
        return f"{self.server_url}{path}"

    def _request(
        self,
        method: str,
        path: str,
        json: Any = None,
        params: Optional[dict] = None,
        raw_response: bool = False,
        retries: int = 1,
    ) -> Any:
        """Central request dispatcher with transient Render wakeup retry and clear errors."""
        sess = self._get_session()
        resp: Optional[requests.Response] = None

        for attempt in range(retries + 1):
            try:
                resp = sess.request(
                    method,
                    self._url(path),
                    json=json,
                    params=params,
                    headers=self._auth_headers(),
                    timeout=self.timeout,
                )
            except requests.ConnectionError:
                if attempt < retries:
                    time.sleep(1.0)
                    continue
                raise ApiError(
                    f"Cannot connect to server at {self.server_url}.\n"
                    "Check the Render URL and your internet connection."
                )
            except requests.Timeout:
                raise ApiError(
                    "Request timed out. If the Render service is waking from sleep, "
                    "wait a few seconds and try again."
                )
            except requests.RequestException as exc:
                raise ApiError(f"Network error: {exc}")

            # Retry once on transient Render gateway errors (502/503/504) for idempotent GETs
            if method.upper() == "GET" and resp.status_code in (502, 503, 504) and attempt < retries:
                time.sleep(1.5)
                continue
            break

        assert resp is not None

        if raw_response:
            if resp.status_code >= 400:
                self._raise_for_status(resp)
            return resp

        if resp.status_code == 401:
            raise ApiError("Session expired or invalid credentials. Please log in again.")
        if resp.status_code >= 400:
            self._raise_for_status(resp)

        try:
            return resp.json()
        except ValueError:
            return resp.text

    @staticmethod
    def _raise_for_status(resp: requests.Response):
        try:
            payload = resp.json()
            detail = payload.get("detail", resp.text) if isinstance(payload, dict) else str(payload)
        except Exception:
            detail = resp.text[:240] if resp.text else "Unknown server error"
        raise ApiError(f"Error {resp.status_code}: {detail}")

    # ------------------------------------------------------------------ login
    def login(self, username: str, password: str) -> dict:
        """Authenticate and store JWT token. Returns login payload enriched with id/username/role."""
        data = self._request("POST", "/api/admin/login", json={
            "username": username,
            "password": password,
        }, retries=0)
        self.token = data.get("access_token") or data.get("token")
        if not self.token:
            raise ApiError("Login succeeded but no token was returned.")

        claims = _decode_jwt_payload(self.token)
        if not data.get("role") and claims.get("role"):
            data["role"] = claims["role"]
        if not data.get("username") and claims.get("username"):
            data["username"] = claims["username"]
        if data.get("id") is None and claims.get("sub"):
            try:
                data["id"] = int(claims["sub"])
            except (ValueError, TypeError):
                pass
        return data

    def logout(self):
        self.token = None

    def set_server_url(self, url: str):
        self.server_url = _normalize_server_url(url)

    def health_check(self) -> dict:
        """Ping Render backend /health endpoint."""
        return self._request("GET", "/health", retries=1)

    # ----------------------------------------------------------- dashboard
    def get_dashboard_stats(self) -> dict:
        return self._request("GET", "/api/admin/dashboard-stats")

    # ----------------------------------------------------------- submissions
    def get_submissions(self, sub_type: str = "normal", status: str = "all") -> list:
        params: dict = {"type": sub_type, "status": (status or "all").lower()}
        return self._request("GET", "/api/admin/submissions", params=params)

    def approve_submission(self, submission_id: int) -> dict:
        return self._request("POST", f"/api/admin/submissions/{submission_id}/approve", retries=0)

    def reject_submission(self, submission_id: int, reason: str = "") -> dict:
        payload = {"reason": reason.strip()} if reason and reason.strip() else None
        return self._request("POST", f"/api/admin/submissions/{submission_id}/reject", json=payload, retries=0)

    def export_submissions(self, sub_type: str) -> str:
        """Export approved submissions as CSV text."""
        resp = self._request(
            "POST", "/api/admin/export",
            json={"submission_type": sub_type},
            raw_response=True,
            retries=0,
        )
        return resp.text

    # ----------------------------------------------------------- withdrawals
    def get_withdrawals(self, status: str = "all") -> list:
        params = {"status": (status or "all").lower()}
        return self._request("GET", "/api/admin/withdrawals", params=params)

    def approve_withdrawal(self, withdrawal_id: int) -> dict:
        return self._request("POST", f"/api/admin/withdrawals/{withdrawal_id}/approve", retries=0)

    def reject_withdrawal(self, withdrawal_id: int, reason: str = "") -> dict:
        payload = {"reason": reason.strip()} if reason and reason.strip() else None
        return self._request("POST", f"/api/admin/withdrawals/{withdrawal_id}/reject", json=payload, retries=0)

    # ----------------------------------------------------------- users
    def get_users(self) -> list:
        return self._request("GET", "/api/admin/users")

    def ban_user(self, telegram_id: int, ban: bool = True) -> dict:
        return self._request("POST", f"/api/admin/users/{telegram_id}/ban", json={"ban": ban}, retries=0)

    def unban_user(self, telegram_id: int) -> dict:
        return self.ban_user(telegram_id, ban=False)

    # -------------------------------------------------------- persistent recovery emails
    def get_recovery_emails(self, active: Optional[bool] = None) -> list:
        params = {}
        if active is not None:
            params["active"] = str(active).lower()
        return self._request("GET", "/api/admin/recovery-emails", params=params)

    def upload_recovery_emails(self, entries: list[dict]) -> dict:
        return self._request(
            "POST",
            "/api/admin/recovery-emails/upload",
            json={"entries": entries},
            retries=0,
        )

    def toggle_recovery_email(self, email_id: int, is_active: bool) -> dict:
        return self._request(
            "PATCH",
            f"/api/admin/recovery-emails/{email_id}",
            json={"is_active": is_active},
            retries=0,
        )

    def delete_recovery_email(self, email_id: int) -> dict:
        return self._request("DELETE", f"/api/admin/recovery-emails/{email_id}", retries=0)

    # -------------------------------------------------------- settings & admin ops
    def get_settings(self) -> dict:
        return self._request("GET", "/api/bot/settings")

    def update_settings(self, key: str, value: str) -> dict:
        return self._request("POST", "/api/owner/settings", json={
            "settings": [{"key_name": key, "key_value": value}]
        }, retries=0)

    def update_settings_bulk(self, settings: list[dict]) -> dict:
        return self._request("POST", "/api/owner/settings", json={
            "settings": settings
        }, retries=0)

    def adjust_balance(self, telegram_id: int, amount: float, password: str, reason: str = "") -> dict:
        payload: dict[str, Any] = {
            "telegram_id": telegram_id,
            "amount": amount,
            "owner_password": password,
            "password": password,
        }
        if reason and reason.strip():
            payload["reason"] = reason.strip()
        return self._request("POST", "/api/owner/balance-adjust", json=payload, retries=0)

    def create_admin(self, username: str, password: str, role: str = "admin") -> dict:
        return self._request("POST", "/api/owner/create-admin", json={
            "username": username,
            "password": password,
            "role": role,
        }, retries=0)

    def delete_admin(self, admin_id: int) -> dict:
        return self._request("DELETE", f"/api/owner/delete-admin/{admin_id}", retries=0)

    def get_admins(self) -> list:
        return self._request("GET", "/api/owner/admins")


class ApiError(Exception):
    """User-friendly API error."""
    pass
