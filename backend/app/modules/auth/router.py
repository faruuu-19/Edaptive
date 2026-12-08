import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, FastAPI, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import DbSession
from app.core.household import get_household
from app.core.identity import Actor, ParentActor, install_actor_resolver, install_pin_confirmer
from app.modules.auth import service
from app.modules.auth.pin import PIN_PATTERN
from app.session_log import append

COOKIE = "edaptive_session"

router = APIRouter()


def _resolve(request: Request, db: Session) -> Actor | None:
    return service.resolve_token(db, request.cookies.get(COOKIE))


def _confirm_pin(db: Session, household_id: uuid.UUID, pin: str) -> None:
    try:
        service.confirm_pin(db, household_id, pin)
    except service.AuthError as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(exc.status, exc.detail, headers=headers) from None


def on_mount(api: FastAPI) -> None:
    install_actor_resolver(api, _resolve)
    install_pin_confirmer(api, _confirm_pin)


Pin = Annotated[str, Field(pattern=PIN_PATTERN.pattern, description="4-6 digits")]


class PinBody(BaseModel):
    pin: Pin


class ParentBody(BaseModel):
    pin: str = ""


class ChangePinBody(BaseModel):
    current_pin: Pin
    new_pin: Pin


class StudentBody(BaseModel):
    student_id: uuid.UUID


class ActorOut(BaseModel):
    household_id: uuid.UUID
    role: str
    student_id: uuid.UUID | None


class StatusOut(BaseModel):
    setup_complete: bool
    actor: ActorOut | None
    parent_pin_required: bool = True


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/")


def _run(action):
    try:
        return action()
    except service.AuthError as exc:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        raise HTTPException(exc.status, exc.detail, headers=headers) from None


@router.get("/status")
def auth_status(request: Request, db: DbSession) -> StatusOut:
    """Public: lets the UI decide between first-run setup, the profile picker and the app."""
    actor = _resolve(request, db)
    return StatusOut(
        setup_complete=get_household(db) is not None,
        actor=ActorOut(**actor.__dict__) if actor else None,
        parent_pin_required=service.parent_pin_required(),
    )


@router.post("/setup", status_code=status.HTTP_201_CREATED)
def setup(body: PinBody, response: Response, db: DbSession) -> None:
    _set_cookie(response, _run(lambda: service.setup_household(db, body.pin)))


@router.post("/parent", status_code=status.HTTP_204_NO_CONTENT)
def unlock_parent(body: ParentBody, response: Response, db: DbSession) -> None:
    if service.parent_pin_required() and not PIN_PATTERN.fullmatch(body.pin):
        raise HTTPException(422, "Use 4 to 6 digits.")
    _set_cookie(response, _run(lambda: service.sign_in_parent(db, body.pin)))


@router.post("/pin", status_code=status.HTTP_204_NO_CONTENT)
def change_pin(body: ChangePinBody, actor: ParentActor, response: Response, db: DbSession) -> None:
    """Parent only. Changes the PIN, signs out every other device and keeps this one signed in."""
    token = _run(lambda: service.change_pin(db, actor.household_id, body.current_pin, body.new_pin))
    _set_cookie(response, token)


@router.post("/student", status_code=status.HTTP_204_NO_CONTENT)
def pick_profile(body: StudentBody, response: Response, db: DbSession) -> None:
    _set_cookie(response, _run(lambda: service.sign_in_student(db, body.student_id)))
    append(
        db,
        {
            "event_id": str(uuid.uuid4()),
            "event_type": "profile.selected",
            "event_version": 1,
            "occurred_at": datetime.now(UTC).isoformat(),
            "source": "auth",
            "session_id": None,
            "student_id": str(body.student_id),
            "payload": {},
        },
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: DbSession) -> None:
    if token := request.cookies.get(COOKIE):
        service.sign_out(db, token)
    response.delete_cookie(COOKIE, path="/")
