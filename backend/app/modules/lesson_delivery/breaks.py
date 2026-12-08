"""Break activities: a small reviewed library and a deterministic picker. No model call is made.

Every word the teacher says during a break comes from this file. The picker filters by the time left in
the break and the child's settings, puts favourites first and moves the last choice to the end so the same
activity does not follow every class.
"""

# Minutes kept free at the end of every break for the reminder and getting ready for class.
REMINDER_MINUTES = 2
EFFORTS = ("seated", "low", "moderate", "active")


def _card(
    id,
    title,
    category,
    intro,
    instructions,
    minutes,
    *,
    space="indoor",
    equipment=(),
    effort="low",
    grown_up=False,
    permission=False,
    picture=False,
    default=False,
):
    return {
        "id": id,
        "title": title,
        "category": category,
        "intro": intro,
        "instructions": list(instructions),
        "minutes": minutes,
        "space": space,
        "equipment": list(equipment),
        "effort": effort,
        "grown_up": grown_up,
        "permission": permission,
        "picture": picture,
        "default": default,
    }


# Reviewed set. `minutes` includes getting ready and coming back. `permission`: only offered once a parent
# allows it. `default`: offered to a child whose parent has not set anything yet (simple and indoor).
LIBRARY = [
    _card(
        "ten_jumps",
        "Ten jumps",
        "movement",
        "Shall we do ten jumps?",
        ["Find a clear space.", "Jump ten times and count out loud.", "Then take two slow breaths."],
        1,
        effort="active",
        default=True,
    ),
    _card(
        "star_stretch",
        "Star stretch",
        "movement",
        "Shall we do a star stretch?",
        [
            "Stand up or stay in your chair.",
            "Stretch your arms and hands out wide like a star.",
            "Hold it while you count to five, then relax.",
        ],
        1,
        effort="seated",
        default=True,
    ),
    _card(
        "animal_walk",
        "Animal walk",
        "movement",
        "Shall we walk like animals?",
        [
            "Walk like a bear on your hands and feet.",
            "Now hop like a frog.",
            "Finish by standing tall like a giraffe.",
        ],
        3,
        effort="moderate",
    ),
    _card(
        "march",
        "March on the spot",
        "movement",
        "Shall we march on the spot?",
        ["Stand up tall.", "March on the spot and swing your arms.", "Count to thirty, then stop."],
        2,
        effort="active",
        default=True,
    ),
    _card(
        "dancing",
        "Dancing",
        "hobby",
        "Shall we have a little dance?",
        ["Find a clear space.", "Dance any way you like.", "Stop when you feel happy and warm."],
        4,
        effort="active",
    ),
    _card(
        "colouring",
        "Colouring",
        "hobby",
        "Shall we do some colouring?",
        ["Get some paper and your colours.", "Colour anything you like.", "Come back when you are ready."],
        8,
        equipment=("paper", "colours"),
        effort="seated",
        picture=True,
        default=True,
    ),
    _card(
        "drawing",
        "Drawing",
        "hobby",
        "Shall we draw a picture?",
        ["Get some paper and a pencil.", "Draw something you like.", "Come back when you are ready."],
        8,
        equipment=("paper", "pencil"),
        effort="seated",
        picture=True,
        default=True,
    ),
    _card(
        "puzzle",
        "Puzzle",
        "hobby",
        "Shall we do a puzzle?",
        ["Get a puzzle you like.", "Put a few pieces together.", "Leave it somewhere safe for later."],
        8,
        equipment=("a puzzle",),
        effort="seated",
    ),
    _card(
        "cycling",
        "Cycling",
        "hobby",
        "Shall we go for a short bike ride?",
        [
            "Put on your helmet and shoes.",
            "Ride where your grown-up says it is safe.",
            "Come back inside in good time for class.",
        ],
        15,
        space="outdoor",
        equipment=("bicycle", "helmet"),
        effort="active",
        grown_up=True,
        permission=True,
    ),
    _card(
        "outdoor_play",
        "Play outside",
        "movement",
        "Shall we play outside for a bit?",
        ["Put on your shoes.", "Play outside where it is safe.", "Come back inside in good time for class."],
        10,
        space="outdoor",
        effort="active",
        permission=True,
    ),
    _card(
        "breathing",
        "Slow breathing",
        "quiet",
        "Shall we do some slow breathing?",
        [
            "Sit comfortably.",
            "Breathe in slowly while you count to four.",
            "Breathe out slowly. Do it five times.",
        ],
        1,
        effort="seated",
        default=True,
    ),
    _card(
        "drink_water",
        "Drink of water",
        "quiet",
        "Shall we have a drink of water?",
        ["Get a glass of water.", "Drink it slowly.", "Come back when you are ready."],
        2,
        effort="low",
        default=True,
    ),
    _card(
        "look_far",
        "Look far away",
        "quiet",
        "Shall we rest our eyes?",
        [
            "Look out of a window or across the room.",
            "Find something far away.",
            "Look at it while you count to twenty.",
        ],
        1,
        effort="seated",
        default=True,
    ),
]
BY_ID = {card["id"]: card for card in LIBRARY}


def default_settings():
    return {
        "configured": False,
        "favourites": [],
        "allowed": [c["id"] for c in LIBRARY if c["default"]],
        "outdoor_allowed": False,
        "grown_up": [],
        "low_movement_only": False,
    }


def suggestions(settings, minutes_left, recent, *, seed=0):
    """Ordered activities the child may be offered now. Resting is always possible and is not listed."""
    configured = bool(settings)
    s = {**default_settings(), **(settings or {})}
    allowed = set(s["allowed"])
    favourites = set(s["favourites"])
    grown_up = set(s["grown_up"])
    order = {card["id"]: i for i, card in enumerate(LIBRARY)}
    out = []
    for card in LIBRARY:
        if not configured and not card["default"]:
            continue
        if card["id"] not in allowed:
            continue
        if card["space"] == "outdoor" and not s["outdoor_allowed"]:
            continue
        if s["low_movement_only"] and card["effort"] not in {"seated", "low"}:
            continue
        if card["minutes"] + REMINDER_MINUTES > minutes_left:
            continue
        out.append({**card, "grown_up": card["grown_up"] or card["id"] in grown_up})
    last = recent[0] if recent else None
    n = len(LIBRARY)
    out.sort(key=lambda c: (c["id"] == last, c["id"] not in favourites, (order[c["id"]] - seed) % n))
    return out


def lines_for(next_title):
    """The fixed lines the teacher may say during a break, besides each card's own words."""
    nxt = next_title or "the next lesson"
    return {
        "rest": "Good idea. Rest your eyes and take some slow breaths.",
        "welcome": "Welcome back! Well done.",
        "welcome_picture": "Welcome back! Would you like to show me your picture?",
        "thanks": "Thanks for sharing your picture!",
        "tell": "I would love to hear about it. Tell me about your picture.",
        "reminder": f"Two minutes until {nxt}. Let's start getting ready.",
        "class_ready": f"{nxt} is ready. Put your things somewhere safe. Let's join the class.",
        "no_time": f"{nxt} starts very soon. Let's rest and get ready.",
        "none_left": "That's all for now. Shall we just rest?",
    }


def spoken(line, card, next_title, first=False):
    """Text for one spoken line. `line` is a fixed name: free text is never spoken."""
    if line == "offer":
        if card is None:
            raise ValueError("Choose an activity.")
        return ("It's break time! " if first else "") + card["intro"]
    if line == "instructions":
        if card is None:
            raise ValueError("Choose an activity.")
        extra = ["Ask a grown-up to come with you."] if card["grown_up"] else []
        return " ".join(extra + card["instructions"])
    lines = lines_for(next_title)
    if line not in lines:
        raise ValueError("Unknown break line.")
    return lines[line]


# Preparation states in which a lesson script is still being written by the local model.
NOT_PREPARING = {"ready", "waiting", "cancelled", "failed", None}


def voice_key(state):
    """The prepared lesson job that may lend the teacher's voice, or None if borrowing it would interrupt
    a lesson being prepared (the break then shows the words instead of speaking them)."""
    lessons = [s for s in state.get("slots", []) if s.get("kind") == "lesson" and s.get("job_id")]
    if any(
        s["status"] not in {"completed", "unfinished", "cancelled"}
        and s.get("preparation", {}).get("status") not in NOT_PREPARING
        for s in lessons
    ):
        return None
    ready = [s for s in lessons if s.get("preparation", {}).get("status") == "ready"]
    upcoming = [s for s in ready if s["status"] not in {"completed", "unfinished", "cancelled"}]
    chosen = (upcoming or ready[::-1] or [None])[0]
    return chosen["job_id"] if chosen else None
