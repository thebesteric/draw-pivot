import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import UUID7, BaseModel, Field, SecretStr
from sqlalchemy import select

from backend.core.config import Settings, get_settings
from backend.core.security import passwords, token_digest
from backend.storage.database import Database
from backend.storage.schema import Session, User

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "draw_pivot_session"
# 未注册的用户名也执行一次密码校验。
DUMMY_HASH = passwords.hash(secrets.token_urlsafe(32))
SessionToken = Annotated[str | None, Cookie(alias=COOKIE)]


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(min_length=1, max_length=256)


class Profile(BaseModel):
    id: UUID7
    username: str


@router.post("/login", response_model=Profile)
async def login(
    data: Credentials,
    response: Response,
    db: Database,
    settings: Annotated[Settings, Depends(get_settings)],
):
    user = await db.scalar(select(User).where(User.username == data.username.strip()))
    valid = await run_in_threadpool(
        passwords.verify,
        data.password.get_secret_value(),
        user.password_hash if user else DUMMY_HASH,
    )
    if not user or not user.is_active or not valid:
        raise HTTPException(401, "用户名或密码错误")

    db.info["audit_actor"] = user.username
    token = secrets.token_urlsafe(32)
    ttl = timedelta(minutes=settings.session_ttl_minutes)
    db.add(
        Session(
            token_hash=token_digest(token),
            user_id=user.id,
            expires_at=datetime.now(UTC) + ttl,
        )
    )
    await db.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(ttl.total_seconds()),
        path="/api",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    return user


async def current_user(db: Database, token: SessionToken = None) -> User:
    if token:
        user = await db.scalar(
            select(User)
            .join(Session)
            .where(
                Session.token_hash == token_digest(token),
                Session.revoked_at.is_(None),
                Session.expires_at > datetime.now(UTC),
                User.is_active.is_(True),
            )
        )
        if user:
            db.info["audit_actor"] = user.username
            return user
    raise HTTPException(401, "请重新登录")


@router.get("/me", response_model=Profile)
async def me(user: Annotated[User, Depends(current_user)]):
    return user


@router.post("/logout", status_code=204)
async def logout(response: Response, db: Database, token: SessionToken = None):
    if token:
        active_session = (
            select(Session, User.username)
            .join(User)
            .where(
                Session.token_hash == token_digest(token),
                Session.revoked_at.is_(None),
            )
            .with_for_update(of=Session)
        )
        row = (await db.execute(active_session)).one_or_none()
        if row:
            session, username = row
            db.info["audit_actor"] = username
            session.revoked_at = datetime.now(UTC)
            await db.commit()
    response.delete_cookie(COOKIE, path="/api")
