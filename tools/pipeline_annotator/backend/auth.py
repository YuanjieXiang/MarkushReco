# -*- coding: utf-8 -*-
"""
LAN Authentication and Operator Concurrency Management.

Provides:
- Password-gated operator authentication with single-operator exclusivity for remote clients.
- Automatic zero-friction bypass for localhost connections (127.0.0.1 / ::1 / testclient).
- Guest read-only enforcement for unauthenticated remote clients on mutating HTTP methods.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import HTTPException, Request, status

log = logging.getLogger(__name__)

# Default operator password (can be overridden via ANNOTATOR_PASSWORD env var)
DEFAULT_OPERATOR_PASSWORD = os.environ.get("ANNOTATOR_PASSWORD", "markush2026")
DEFAULT_ALLOWED_SUBNETS = os.environ.get("ANNOTATOR_ALLOWED_SUBNETS", "")

def _idle_timeout_seconds() -> float:
    """Operator lease inactivity timeout in seconds (default: 480s / 8 min)."""
    try:
        val = float(os.environ.get("ANNOTATOR_IDLE_TIMEOUT_SECONDS", "480"))
        return val if val > 0 else 480.0
    except ValueError:
        return 480.0

HEARTBEAT_TIMEOUT_SECONDS = _idle_timeout_seconds()
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


class AuthManager:
    """Thread-safe state manager for single-operator leasing and IP gatekeeping."""

    def __init__(self, password: Optional[str] = None, allowed_subnets: Optional[str] = None):
        self.password = password or DEFAULT_OPERATOR_PASSWORD
        self._lock = threading.Lock()
        self._active_token: Optional[str] = None
        self._active_ip: Optional[str] = None
        self._login_time: float = 0.0
        self._last_heartbeat: float = 0.0
        self._allowed_networks: List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]] = []
        self.set_allowed_subnets(allowed_subnets if allowed_subnets is not None else DEFAULT_ALLOWED_SUBNETS)

    def _parse_network_entry(self, entry: str) -> Optional[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]]:
        """Parse CIDR, exact IP, or wildcard patterns like 10.32.20.* into an ip_network."""
        clean = entry.strip()
        if not clean:
            return None

        # Support wildcard notation such as 10.32.20.* or 10.32.*
        if "*" in clean:
            parts = [p.strip() for p in clean.split(".") if p.strip()]
            if len(parts) <= 4:
                wildcard_count = sum(1 for p in parts if p == "*")
                fixed_parts = ["0" if p == "*" else p for p in parts]
                while len(fixed_parts) < 4:
                    fixed_parts.append("0")
                    wildcard_count += 1
                if len(fixed_parts) == 4 and 1 <= wildcard_count <= 3:
                    cidr_bits = 32 - (wildcard_count * 8)
                    try:
                        return ipaddress.ip_network(f"{'.'.join(fixed_parts)}/{cidr_bits}", strict=False)
                    except ValueError:
                        pass

        # Support standard CIDR (192.168.1.0/24) or individual IP (10.32.20.55)
        try:
            return ipaddress.ip_network(clean, strict=False)
        except ValueError as err:
            log.warning("Invalid subnet or wildcard pattern in allowed list: %s (%s)", clean, err)
            return None

    def set_allowed_subnets(self, subnets_str: Optional[str]):
        """Configure allowed IP subnets (CIDR, wildcards like 10.32.20.*, or single IPs)."""
        networks: List[Union[ipaddress.IPv4Network, ipaddress.IPv6Network]] = []
        if subnets_str:
            for item in subnets_str.split(","):
                net = self._parse_network_entry(item)
                if net:
                    networks.append(net)
        with self._lock:
            self._allowed_networks = networks

    def get_allowed_subnets_summary(self) -> str:
        """Return formatted string of allowed networks or empty string if unrestricted."""
        with self._lock:
            if not self._allowed_networks:
                return ""
            return ", ".join(str(n) for n in self._allowed_networks)

    def is_ip_allowed(self, client_ip: Optional[str]) -> bool:
        """Check whether client IP is within allowed lab subnets or is localhost."""
        if not client_ip or self.is_localhost(client_ip):
            return True
        with self._lock:
            if not self._allowed_networks:
                return True
            try:
                ip_obj = ipaddress.ip_address(client_ip.strip())
                return any(ip_obj in net for net in self._allowed_networks)
            except ValueError:
                return False

    def is_localhost(self, client_ip: Optional[str]) -> bool:
        """Check if client IP represents the physical server host."""
        if not client_ip:
            return True
        return client_ip.strip().lower() in LOCAL_HOSTS

    def get_status(self, client_ip: Optional[str], token: Optional[str] = None) -> Dict[str, Any]:
        """Return authentication status and role information for client."""
        is_local = self.is_localhost(client_ip)
        with self._lock:
            self._prune_expired_lease_locked()
            is_op = is_local or (
                bool(self._active_token)
                and token == self._active_token
                and (not self._active_ip or self._active_ip == client_ip)
            )
            has_remote_operator = bool(self._active_token)
            operator_ip = self._active_ip
            idle_seconds = None
            expires_in = None
            if has_remote_operator:
                idle_seconds = max(0, int(time.time() - self._last_heartbeat))
                expires_in = max(0, int(HEARTBEAT_TIMEOUT_SECONDS - idle_seconds))

        return {
            "is_localhost": is_local,
            "role": "operator" if is_op else "guest",
            "has_active_operator": has_remote_operator,
            "active_operator_ip": operator_ip if has_remote_operator else None,
            "requires_password": not is_local and not is_op,
            "active_operator_idle_seconds": idle_seconds,
            "lease_auto_release_in_seconds": expires_in,
        }

    def login(
        self,
        password: str,
        client_ip: Optional[str],
        token: Optional[str] = None,
    ) -> Tuple[bool, str, Optional[str]]:
        """
        Attempt to authenticate as the active operator.
        Returns: (success, message, token_or_none)

        Single-operator exclusivity rules:
        * When lease is held and active, no other client can take over;
        * Exception: Current leaseholder re-authenticating with same token (e.g. page refresh),
          此时幂等返回原 token 并续期;
        * 只有当持有者超过空闲上限(默认 8 分钟无心跳 ≈ 10 分钟无操作)未活动,
          租约被自动回收后, 其他人才可以登录。
        """
        if not password or password != self.password:
            return False, "Incorrect operator password", None

        with self._lock:
            self._prune_expired_lease_locked()

            if self._active_token:
                # 持有者本人重新登录: 幂等续期, 不换 token, 也不影响其正在进行的编辑
                if token and token == self._active_token:
                    self._last_heartbeat = time.time()
                    return True, "Login successful (existing session renewed)", self._active_token

                # 同 IP 主动输入正确口令重新登录: 视为同一用户刷新/重开，允许安全接管并换发 token
                if self._active_ip and client_ip and self._active_ip == client_ip:
                    new_token = f"op_{uuid.uuid4().hex}"
                    self._active_token = new_token
                    self._last_heartbeat = time.time()
                    log.info("Client %s re-authenticated and reclaimed operator lease.", self._active_ip)
                    return True, "Login successful (session reclaimed)", new_token

                idle = max(0, int(time.time() - self._last_heartbeat))
                remaining = max(0, int(HEARTBEAT_TIMEOUT_SECONDS - idle))
                same_ip = bool(self._active_ip) and self._active_ip == client_ip
                who = "this machine (another browser/tab)" if same_ip else str(self._active_ip)
                return (
                    False,
                    "Another operator is currently active "
                    f"({who}, idle {idle}s, auto-release in {remaining}s). "
                    "Only one operator can edit at a time; "
                    "please wait for the lease to be released or ask the holder to click 'Release Control'.",
                    None,
                )

            new_token = f"op_{uuid.uuid4().hex}"
            self._active_token = new_token
            self._active_ip = client_ip or "remote"
            self._login_time = time.time()
            self._last_heartbeat = time.time()
            log.info("Client %s successfully authenticated as operator.", self._active_ip)
            return True, "Login successful", new_token

    def logout(self, token: Optional[str], client_ip: Optional[str] = None) -> bool:
        """Explicitly release operator lease."""
        with self._lock:
            if self._active_token and (token == self._active_token or self.is_localhost(client_ip)):
                log.info("Operator lease released by %s", client_ip)
                self._active_token = None
                self._active_ip = None
                self._login_time = 0.0
                self._last_heartbeat = 0.0
                return True
        return False

    def heartbeat(self, token: Optional[str], client_ip: Optional[str]) -> bool:
        """Renew active operator lease."""
        with self._lock:
            self._prune_expired_lease_locked()
            if self._active_token and token == self._active_token:
                self._last_heartbeat = time.time()
                return True
        return False

    def is_operator(self, client_ip: Optional[str], token: Optional[str]) -> bool:
        """Validate if request has operator write privileges."""
        if self.is_localhost(client_ip):
            return True
        with self._lock:
            self._prune_expired_lease_locked()
            if self._active_token and token == self._active_token:
                self._last_heartbeat = time.time()
                return True
        return False

    def _prune_expired_lease_locked(self):
        """Internal helper to automatically release expired leases."""
        if self._active_token:
            if time.time() - self._last_heartbeat > HEARTBEAT_TIMEOUT_SECONDS:
                log.info("Operator lease for %s expired due to inactivity (>%ss).", self._active_ip, HEARTBEAT_TIMEOUT_SECONDS)
                self._active_token = None
                self._active_ip = None
                self._login_time = 0.0
                self._last_heartbeat = 0.0


# Global singleton
auth_manager = AuthManager()

def _trust_forwarded_for() -> bool:
    """是否采信 X-Forwarded-For (仅在可信反向代理之后才应开启)。"""
    return os.environ.get("ANNOTATOR_TRUST_PROXY", "").strip().lower() in {"1", "true", "yes", "on"}

def extract_client_ip(request: Request) -> str:
    """Extract real client IP; only trust X-Forwarded-For if ANNOTATOR_TRUST_PROXY is enabled."""
    if _trust_forwarded_for():
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"

def extract_token(request: Request) -> Optional[str]:
    """Extract auth token from headers or cookies."""
    token = request.headers.get("X-Annotator-Token")
    if token:
        return token
    return request.cookies.get("annotator_token")


def verify_operator_permission(request: Request):
    """
    FastAPI dependency / gatekeeper hook.
    Allows read methods (GET, HEAD, OPTIONS) for everyone.
    Enforces operator permission on write methods (POST, PUT, DELETE, PATCH).
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True

    # Exclude login, status check, and demo endpoints
    path = request.url.path
    if path.startswith("/api/auth/") or path.startswith("/api/demo/"):
        return True

    client_ip = extract_client_ip(request)
    token = extract_token(request)

    if not auth_manager.is_operator(client_ip, token):
        log.warning("Blocked mutating %s %s request from guest client (%s)", request.method, path, client_ip)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Guest mode is read-only. Please log in as an operator to make modifications.",
        )
    return True
