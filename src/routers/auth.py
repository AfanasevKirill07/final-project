"""Роутер аутентификации."""

from fastapi import APIRouter, Depends

from src.api.deps import get_auth_service
from src.schemas.auth import TokenRequest, TokenResponse
from src.services.auth_service import AuthService

router = APIRouter(tags=["auth"])


@router.post("/auth/token", response_model=TokenResponse)
async def issue_token(
    payload: TokenRequest,
    service: AuthService = Depends(get_auth_service),
) -> TokenResponse:
    access_token = await service.issue_token(payload.username, payload.password)
    return TokenResponse(access_token=access_token, token_type="bearer")
