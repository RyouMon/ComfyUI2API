from __future__ import annotations

from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse

from comfyui2api.api.security import AuthService


async def _auth_password(request: Request) -> str:
    """Read JSON and OAuth-style form credentials without requiring multipart."""
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith("application/x-www-form-urlencoded"):
        try:
            raw = (await request.body()).decode("utf-8")
            return str(parse_qs(raw).get("password", [""])[0] or "")
        except (UnicodeDecodeError, ValueError):
            return ""
    try:
        payload = await request.json()
    except (TypeError, ValueError):
        payload = {}
    return str(payload.get("password") or "") if isinstance(payload, dict) else ""






async def auth_login(request: Request) -> JSONResponse:
    """Start the browser session with the single configured password."""
    auth: AuthService = request.app.state.auth
    if not auth.required:
        return JSONResponse({"authenticated": True, "required": False})
    password = await _auth_password(request)
    if not auth.verify_login_password(password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_PASSWORD", "message": "密码错误"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    response = JSONResponse({"authenticated": True, "required": True})
    auth.set_session_cookie(response)
    response.headers["Cache-Control"] = "no-store"
    return response


async def auth_change_password(request: Request) -> JSONResponse:
    """Change the browser password and invalidate existing sessions."""
    auth: AuthService = request.app.state.auth
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PASSWORD_PAYLOAD_INVALID", "message": "密码请求格式无效"},
        ) from exc
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PASSWORD_PAYLOAD_INVALID", "message": "密码请求必须是对象"},
        )

    current_password = str(payload.get("current_password") or "")
    new_password = str(payload.get("new_password") or "")
    confirm_password = str(payload.get("confirm_password") or "")
    if not new_password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PASSWORD_EMPTY", "message": "新密码不能为空"},
        )
    if new_password != confirm_password:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PASSWORD_MISMATCH", "message": "两次输入的新密码不一致"},
        )
    if auth.required and not auth.verify_login_password(current_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_PASSWORD", "message": "当前密码错误"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        auth.change_password(new_password)
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "PASSWORD_SAVE_FAILED", "message": "密码保存失败，请检查数据目录权限"},
        ) from exc

    response = JSONResponse(
        {"changed": True, "requires_login": True},
        headers={"Cache-Control": "no-store"},
    )
    auth.clear_session_cookie(response)
    return response


async def auth_api_key_settings(request: Request) -> JSONResponse:
    """Return the active API key for the authenticated security page."""
    auth: AuthService = request.app.state.auth
    auth.require(request)
    return JSONResponse(
        {
            "api_key": auth.api_key or "",
            "configured": bool(auth.api_key),
            "managed": auth.api_key_managed,
            "key_type": "long_lived" if auth.api_key else "not_configured",
        },
        headers={"Cache-Control": "no-store"},
    )


async def auth_change_api_key(request: Request) -> JSONResponse:
    """Save a new long-lived API key after password verification."""
    auth: AuthService = request.app.state.auth
    auth.require(request)
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "API_KEY_PAYLOAD_INVALID", "message": "API Key 请求格式无效"},
        ) from exc
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "API_KEY_PAYLOAD_INVALID", "message": "API Key 请求必须是对象"},
        )

    current_password = str(payload.get("current_password") or "")
    api_key = payload.get("api_key")
    if not isinstance(api_key, str):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "API_KEY_EMPTY", "message": "API Key 不能为空"},
        )
    if auth.required and not auth.verify_login_password(current_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_PASSWORD", "message": "当前密码错误"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        auth.change_api_key(api_key)
    except ValueError as exc:
        code = "API_KEY_EMPTY" if not api_key else "API_KEY_INVALID"
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": code, "message": str(exc)},
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "API_KEY_SAVE_FAILED", "message": "API Key 保存失败，请检查数据目录权限"},
        ) from exc

    return JSONResponse(
        {
            "changed": True,
            "api_key": auth.api_key,
            "key_type": "long_lived",
            "token_type": "bearer",
            "header": "Authorization: Bearer <api_key>",
        },
        headers={"Cache-Control": "no-store"},
    )


async def auth_api_key(request: Request) -> JSONResponse:
    """Return the configured long-lived API key after password verification."""
    auth: AuthService = request.app.state.auth
    password = await _auth_password(request)
    if not auth.verify_login_password(password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_PASSWORD", "message": "密码错误"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not auth.api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "API_KEY_NOT_CONFIGURED", "message": "尚未配置 AUTH_API_KEY 或 GATEWAY_TOKEN"},
        )
    return JSONResponse(
        {
            "api_key": auth.api_key,
            "key_type": "long_lived",
            "token_type": "bearer",
            "header": "Authorization: Bearer <api_key>",
        },
        headers={"Cache-Control": "no-store"},
    )


async def auth_session(request: Request) -> JSONResponse:
    auth: AuthService = request.app.state.auth
    if not auth.required:
        return JSONResponse({"authenticated": True, "required": False})
    if not auth.request_authenticated(request):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "UNAUTHORIZED", "message": "请先登录"},
        )
    return JSONResponse({"authenticated": True, "required": True})


async def auth_logout(request: Request) -> JSONResponse:
    auth: AuthService = request.app.state.auth
    response = JSONResponse({"authenticated": False})
    auth.clear_session_cookie(response)
    response.headers["Cache-Control"] = "no-store"
    return response


def register(router: APIRouter) -> None:
    router.add_api_route('/auth/login', auth_login, methods=["POST"], include_in_schema=False)
    router.add_api_route('/auth/password', auth_change_password, methods=["POST"], include_in_schema=False)
    router.add_api_route('/auth/api-key/settings', auth_api_key_settings, methods=["GET"], include_in_schema=False)
    router.add_api_route('/auth/api-key/settings', auth_change_api_key, methods=["POST"], include_in_schema=False)
    router.add_api_route('/auth/token', auth_api_key, methods=["POST"], include_in_schema=False)
    router.add_api_route('/auth/api-key', auth_api_key, methods=["POST"], include_in_schema=False)
    router.add_api_route('/auth/session', auth_session, methods=["GET"], include_in_schema=False)
    router.add_api_route('/auth/logout', auth_logout, methods=["POST"], include_in_schema=False)
