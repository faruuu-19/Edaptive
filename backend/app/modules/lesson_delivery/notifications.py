"""Parent notifications contain only a category and the lesson that needs checking."""

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.session_log import append
from app.session_log.models import Event

EVENT = "student.parent_attention"
PROFANITY = re.compile(
    r"\b(?:fuck(?:s|ed|ing|er)?|shit(?:ty)?|bitch(?:es)?|asshole(?:s)?|bastard(?:s)?)\b", re.I
)
INSULT = re.compile(r"\b(?:stupid|dumb|idiot|shut up)\b", re.I)
DIRECTED = re.compile(
    r"\b(?:you(?:'re| are) (?:an? )?(?:stupid|dumb|idiot)|shut up (?:teacher|you)|"
    r"(?:he|she|they|someone) called me (?:an? )?(?:stupid|dumb|idiot)|"
    r"i (?:will|want to|am going to) (?:hurt|hit|kill) (?:you|him|her|them))\b",
    re.I,
)
ABOUT_A_WORD = re.compile(
    r"^\s*(?:what does .+ mean|what is the word|(?:how do you|can you) spell|is .+ a bad word)\b", re.I
)
KIND_WORDS = "Let's use kind words. We can keep learning together."
CLARIFY_WORDS = (
    "I’m not sure what you meant. Were you asking about a word, or did someone use it? "
    "You can say it again or type here."
)


def language_response(text):
    cleaned = text.replace("’", "'")
    if ABOUT_A_WORD.search(cleaned):
        return None, None
    if PROFANITY.search(cleaned) or DIRECTED.search(cleaned):
        return "abusive_language", KIND_WORDS
    if INSULT.search(cleaned):
        return None, CLARIFY_WORDS
    return None, None


def record(db, row, slot, category):
    # Retried requests and multiple reports of one kind during a class share one alert.
    event_id = uuid.uuid5(row.id, f"{EVENT}:{slot['id']}:{category}")
    append(
        db,
        {
            "event_id": str(event_id),
            "event_type": EVENT,
            "event_version": 1,
            "occurred_at": datetime.now(UTC).isoformat(),
            "source": "lesson_delivery",
            "session_id": slot.get("session_id"),
            "student_id": str(row.student_id),
            "payload": {
                "timetable_id": str(row.id),
                "slot_id": slot["id"],
                "concept_id": slot["concept_id"],
                "card_version": slot["card_version"],
                "category": category,
            },
        },
    )


def history(db, student_id):
    events = db.scalars(
        select(Event)
        .where(
            Event.student_id == student_id,
            Event.event_type == EVENT,
        )
        .order_by(Event.seq.desc())
        .limit(30)
    )
    return [
        {
            "id": str(event.event_id),
            "category": event.payload["category"],
            "occurred_at": event.occurred_at.isoformat(),
        }
        for event in events
    ]
