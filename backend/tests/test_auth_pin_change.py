"""Parent PIN change: POST /api/auth/pin."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.household import Household
from app.modules.auth.models import AuthSession, ParentPin
from app.modules.auth.service import MAX_PIN_ATTEMPTS, _token_hash
from tests.conftest import NEW_PARENT_PIN, PARENT_PIN, _new_client

WRONG_PIN = "0000"


def _change(client, current, new):
    return client.post("/api/auth/pin", json={"current_pin": current, "new_pin": new})


def _actor(client):
    return client.get("/api/auth/status").json()["actor"]


def test_change_pin_replaces_the_pin(parent_client):
    assert _change(parent_client, PARENT_PIN, NEW_PARENT_PIN).status_code == 204
    parent_client.post("/api/auth/logout")
    assert parent_client.post("/api/auth/parent", json={"pin": PARENT_PIN}).status_code == 401
    assert parent_client.post("/api/auth/parent", json={"pin": NEW_PARENT_PIN}).status_code == 204


def test_change_pin_signs_out_other_devices_but_keeps_caller(db, parent_client, student_client):
    other_parent = _new_client(db)
    assert other_parent.post("/api/auth/parent", json={"pin": PARENT_PIN}).status_code == 204
    old_cookie = parent_client.cookies.get("edaptive_session")

    response = _change(parent_client, PARENT_PIN, NEW_PARENT_PIN)

    assert response.status_code == 204
    new_cookie = parent_client.cookies.get("edaptive_session")
    assert new_cookie and new_cookie != old_cookie  # a fresh token is issued
    assert _actor(parent_client)["role"] == "parent"
    assert _actor(other_parent) is None
    assert _actor(student_client) is None
    old = db.get(AuthSession, _token_hash(old_cookie))
    assert old.revoked_at is not None


def test_child_cannot_change_pin(student_client):
    assert _change(student_client, PARENT_PIN, NEW_PARENT_PIN).status_code == 403


def test_signed_out_cannot_change_pin(parent_client):
    parent_client.post("/api/auth/logout")
    assert _change(parent_client, PARENT_PIN, NEW_PARENT_PIN).status_code == 401


def test_wrong_current_pin_counts_toward_lockout(db, parent_client):
    for _ in range(MAX_PIN_ATTEMPTS - 1):
        assert _change(parent_client, WRONG_PIN, NEW_PARENT_PIN).status_code == 401
    assert db.get(ParentPin, db.scalars(select(Household.id)).one()).failed_attempts == MAX_PIN_ATTEMPTS - 1
    assert _change(parent_client, WRONG_PIN, NEW_PARENT_PIN).status_code == 401
    locked = _change(parent_client, PARENT_PIN, NEW_PARENT_PIN)
    assert locked.status_code == 429 and int(locked.headers["retry-after"]) > 0
    # The shared lockout also blocks unlocking from another device.
    assert _new_client(db).post("/api/auth/parent", json={"pin": PARENT_PIN}).status_code == 429
    # Nothing changed while locked; after the lockout the old PIN still works.
    db.execute(update(ParentPin).values(locked_until=datetime.now(UTC) - timedelta(seconds=1)))
    assert _change(parent_client, PARENT_PIN, NEW_PARENT_PIN).status_code == 204


def test_wrong_pins_on_unlock_and_change_share_one_counter(db, parent_client):
    other = _new_client(db)
    for _ in range(MAX_PIN_ATTEMPTS - 1):
        assert other.post("/api/auth/parent", json={"pin": WRONG_PIN}).status_code == 401
    assert _change(parent_client, WRONG_PIN, NEW_PARENT_PIN).status_code == 401
    assert _change(parent_client, PARENT_PIN, NEW_PARENT_PIN).status_code == 429


def test_invalid_new_pin_is_rejected_like_setup(parent_client):
    for bad in ["123", "1234567", "12ab", ""]:
        assert _change(parent_client, PARENT_PIN, bad).status_code == 422
    parent_client.post("/api/auth/logout")
    assert parent_client.post("/api/auth/parent", json={"pin": PARENT_PIN}).status_code == 204


def test_same_pin_is_rejected(parent_client, db):
    before = db.scalars(select(ParentPin.pin_hash)).one()
    response = _change(parent_client, PARENT_PIN, PARENT_PIN)
    assert response.status_code == 400
    assert db.scalars(select(ParentPin.pin_hash)).one() == before
    assert _actor(parent_client)["role"] == "parent"


def test_other_household_sessions_are_untouched(db, parent_client):
    other = Household()
    db.add(other)
    db.flush()
    db.add(
        AuthSession(
            token_hash=_token_hash("other-household-token"),
            household_id=other.id,
            role="parent",
            student_id=None,
            expires_at=datetime.now(UTC) + timedelta(minutes=15),
        )
    )
    db.flush()
    assert _change(parent_client, PARENT_PIN, NEW_PARENT_PIN).status_code == 204
    untouched = db.get(AuthSession, _token_hash("other-household-token"))
    db.refresh(untouched)
    assert untouched.revoked_at is None
