# -*- coding: utf-8 -*-
"""
Authentication and Operator Concurrency Router.

Provides endpoints for querying LAN access status, operator login with exclusivity checks,
heartbeat renewals, and session release.
"""

from __future__ import annotations

import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from tools.pipeline_annotator.backend.auth import (
    auth_manager,
    extract_client_ip,
    extract_token,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    password: str = Field(..., description="Operator passcode")


class AuthResponse(BaseModel):
    # Standardized status field convention {"status": "ok"},
    # preventing empty role payloads upon successful response.
    status: str = "ok"
    success: bool
    role: str = "guest"
    detail: str = ""
    token: Optional[str] = None
    is_localhost: bool = False
    has_active_operator: bool = False
    active_operator_ip: Optional[str] = None
    requires_password: bool = False
    # Lease idle time and auto-release countdown (seconds) for active operator badge
    active_operator_idle_seconds: Optional[int] = None
    lease_auto_release_in_seconds: Optional[int] = None


@router.get("/status", response_model=AuthResponse)
def get_auth_status(request: Request):
    """Query current client role, active operator status, and permission state."""
    client_ip = extract_client_ip(request)
    token = extract_token(request)
    stat = auth_manager.get_status(client_ip, token)
    return AuthResponse(
        success=True,
        role=stat["role"],
        is_localhost=stat["is_localhost"],
        has_active_operator=stat["has_active_operator"],
        active_operator_ip=stat["active_operator_ip"],
        requires_password=stat["requires_password"],
        active_operator_idle_seconds=stat.get("active_operator_idle_seconds"),
        lease_auto_release_in_seconds=stat.get("lease_auto_release_in_seconds"),
        detail="Authenticated" if stat["role"] == "operator" else "Guest read-only mode",
    )


@router.post("/login", response_model=AuthResponse)
def login_operator(payload: LoginRequest, request: Request, response: Response):
    """Authenticate client as the exclusive operator."""
    client_ip = extract_client_ip(request)
    ok, msg, token = auth_manager.login(payload.password, client_ip, extract_token(request))
    if not ok:
        status_code = status.HTTP_409_CONFLICT if "Another operator" in msg else status.HTTP_401_UNAUTHORIZED
        raise HTTPException(status_code=status_code, detail=msg)

    # Set cookie for easy browser sessions
    response.set_cookie(
        key="annotator_token",
        value=token,
        httponly=False,
        samesite="lax",
        max_age=86400,
    )
    return AuthResponse(
        success=True,
        role="operator",
        token=token,
        detail=msg,
        is_localhost=auth_manager.is_localhost(client_ip),
        has_active_operator=True,
        active_operator_ip=client_ip,
        requires_password=False,
    )


@router.post("/logout")
def logout_operator(request: Request, response: Response):
    """Release active operator privileges."""
    client_ip = extract_client_ip(request)
    token = extract_token(request)
    released = auth_manager.logout(token, client_ip)
    response.delete_cookie("annotator_token")
    return {"status": "ok", "success": True, "released": released, "role": "guest"}


@router.post("/heartbeat")
def heartbeat_operator(request: Request):
    """Renew active operator lease timer."""
    client_ip = extract_client_ip(request)
    token = extract_token(request)
    if auth_manager.is_localhost(client_ip):
        return {"status": "ok", "success": True, "role": "operator", "renewed": True}
    renewed = auth_manager.heartbeat(token, client_ip)
    if not renewed:
        return {"status": "ok", "success": False, "role": "guest", "renewed": False, "detail": "Lease expired or not an operator"}
    return {"status": "ok", "success": True, "role": "operator", "renewed": True}
