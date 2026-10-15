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
HEARTBEAT_TIMEOUT_SECONDS = 30.0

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
            parts = clean.split(".")
            if len(parts) <= 4:
                fixed_parts = []
                wildcard_count = 0
                for p in parts:
                    item = p.strip()
                    if item == "*":
                        wildcard_count += 1
                        fixed_parts.append("0")
                    else:
                        fixed_parts.append(item)
                while len(fixed_parts) < 4:
                    fixed_parts.append("0")
                    wildcard_count += 1
                if len(fixed_parts) == 4 and 1 <= wildcard_count <= 3:
                    cidr_bits = 32 - (wildcard_count * 8)
                    cidr_str = f"{'.'.join(fixed_parts)}/{cidr_bits}"
                    try:
                        return ipaddress.ip_network(cidr_str, strict=False)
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

        return {
            "is_localhost": is_local,
            "role": "operator" if is_op else "guest",
            "has_active_operator": has_remote_operator,
            "active_operator_ip": operator_ip if has_remote_operator else None,
            "requires_password": not is_local and not is_op,
        }

    def login(self, password: str, client_ip: Optional[str]) -> Tuple[bool, str, Optional[str]]:
        """
        Attempt to authenticate as the active operator.
        Returns: (success, message, token_or_none)
        """
        if not password or password != self.password:
            return False, "Incorrect operator password", None

        with self._lock:
            self._prune_expired_lease_locked()

            # If there is already an active operator from another IP, reject login
            if self._active_token and self._active_ip and self._active_ip != client_ip:
                elapsed = time.time() - self._last_heartbeat
                return False, f"Another operator is currently active ({self._active_ip}, active {int(elapsed)}s ago). Only one operator can edit at a time.", None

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
    """取真实客户端 IP。

    默认只使用 TCP 对端地址 (``request.client.host``)。``X-Forwarded-For`` 是客户端
    可任意伪造的请求头: 在 ``--host 0.0.0.0`` 直连场景下若采信它, 任何人加一行
    ``X-Forwarded-For: 127.0.0.1`` 就会被判定为 localhost, 从而**绕过实验室网段白名单
    并直接获得 operator 写权限**。

    只有部署在可信反向代理 (nginx 等会重写该头) 之后时, 才通过环境变量
    ``ANNOTATOR_TRUST_PROXY=1`` 显式开启采信。
    """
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

    # Exclude login and status check endpoints
    path = request.url.path
    if path.startswith("/api/auth/"):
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
