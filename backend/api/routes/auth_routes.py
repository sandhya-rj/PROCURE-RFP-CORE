"""
Authentication routes for persistent user identity.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.dependencies.auth import get_current_user
from backend.database.session import get_db_session
from backend.models.product_state import User
from backend.schemas.phase5_schemas import (
    AuthLoginRequest,
    AuthSignupRequest,
    AuthTokenResponse,
)
from backend.services.auth_service import AuthService

router = APIRouter()
auth_service = AuthService()


def _token_response(user: User, token: str) -> AuthTokenResponse:
    return AuthTokenResponse(
        access_token=token,
        user_id=str(user.id),
        email=user.email,
        name=user.name,
    )


@router.post("/signup", response_model=AuthTokenResponse)
async def signup(payload: AuthSignupRequest, db: AsyncSession = Depends(get_db_session)) -> AuthTokenResponse:
    try:
        user = await auth_service.create_user(db, payload.email, payload.name, payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    token = auth_service.create_access_token(str(user.id))
    return _token_response(user, token)


@router.post("/login", response_model=AuthTokenResponse)
async def login(payload: AuthLoginRequest, db: AsyncSession = Depends(get_db_session)) -> AuthTokenResponse:
    user = await auth_service.authenticate(db, payload.email, payload.password)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    token = auth_service.create_access_token(str(user.id))
    return _token_response(user, token)


@router.get("/me", response_model=AuthTokenResponse)
async def me(current_user: User = Depends(get_current_user)) -> AuthTokenResponse:
    token = auth_service.create_access_token(str(current_user.id))
    return _token_response(current_user, token)
