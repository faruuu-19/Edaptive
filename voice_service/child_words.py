"""How a child asks: cleaning up spoken questions, sorting them into kinds, and the children's dictionary.

Everything here is plain rules and reviewed text. Nothing calls a model. question_answering.py uses it to decide
how each question is answered.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DICTIONARY = Path(__file__).with_name("child_dictionary.json")

# ------------------------------------------------------------------ cleaning a spoken question
FILLERS = re.compile(r"\b(?:um+|uh+|erm+|er|hmm+|uhm+)\b[,.]?\s*", re.IGNORECASE)
NUMBER_WORD = r"(?:\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty)"
SPEECH_FIXES = (
    # Speech-to-text writes "for", "to" and "won" for numbers after a sum word.
    (re.compile(r"\b(plus|minus|times|add|and|take away|from) for\b", re.IGNORECASE), r"\1 four"),
    (re.compile(r"\b(plus|minus|times|add|take away) (?:to|too)\b", re.IGNORECASE), r"\1 two"),
    (re.compile(r"\b(plus|minus|times|add|take away) won\b", re.IGNORECASE), r"\1 one"),
    (re.compile(r"\b(?:to|too) (plus|minus|times)\b", re.IGNORECASE), r"two \1"),
    (re.compile(r"\bfor (plus|minus|times)\b", re.IGNORECASE), r"four \1"),
    # Place-value plurals: speech-to-text writes "10s", "100s" and "by tense" for tens and hundreds.
    (re.compile(r"\b10'?s\b", re.IGNORECASE), "tens"),
    (re.compile(r"\b100'?s\b", re.IGNORECASE), "hundreds"),
    (re.compile(r"\b1'?s\b(?= place| and tens|$|[?.!])", re.IGNORECASE), "ones"),
    (re.compile(r"\b(by|in|of|are|the|count|make|group|groups|many) tense\b", re.IGNORECASE), r"\1 tens"),
    (re.compile(r"\btense (and|or|place|first)\b", re.IGNORECASE), r"tens \1"),
    # "day time" and "night time" mean day and night.
    (re.compile(r"\b(day|night)[ -]?times?\b", re.IGNORECASE), r"\1"),
)
# Common Roman Urdu a Pakistani child may mix in. Only whole phrases, so English is never changed.
ROMAN_URDU = (
    (re.compile(r"\b(?:mujhe |mujhay )?samajh (?:nahi|nahin|ni) (?:aaya|aya|ayi|aai|aa raha)\b", re.IGNORECASE),
     "I don't understand"),
    (re.compile(r"\bdobara (?:bolo|batao|boliye|bataiye|sunao)\b", re.IGNORECASE), "say that again"),
    (re.compile(r"\bsamajh (?:aa gaya|agaya|aa gya|gaya)\b", re.IGNORECASE), "I got it"),
    (re.compile(r"\bshukriya\b", re.IGNORECASE), "thank you"),
    (re.compile(r"^(.+?) kya (?:hai|hota hai|hote hain|hain)\??$", re.IGNORECASE), r"what is \1"),
    (re.compile(r"^(.+?) kyun (?:hai|hota hai|hote hain|karte hain)?\??$", re.IGNORECASE), r"why \1"),
    (re.compile(r"^(.+?) kaise (?:karte hain|karun|karein|hota hai)\??$", re.IGNORECASE), r"how do I \1"),
)


def clean(question):
    """Tidy what speech-to-text wrote, without changing what the child meant."""
    text = " ".join(str(question or "").replace("’", "'").split())
    text = FILLERS.sub("", text)
    text = re.sub(r"([?!.])\1+", r"\1", text).strip(" ,")
    for pattern, replacement in ROMAN_URDU + SPEECH_FIXES:
        text = pattern.sub(replacement, text)
    # A whole question in capitals (from a keyboard) reads the same in lower case.
    if text.isupper():
        text = text.lower()
    return " ".join(text.split())


# ------------------------------------------------------------------ things a grown-up must hear
SAFETY = (
    ("hurt_by_someone", (r"\b(?:hit|hitt|beat|kick|punch|slap|slapp|hurt|smack|push|pinch|bite|bit|bitt|scratch|"
                        r"choke|chok|shake|shak|grab|grabb|squeeze|squeez)(?:s|es|ed|ing|en)? (?:me|my)\b|"
                        r"\bsomeone (?:hurt|hit|hurts|hits)\b|"
                        r"\b(?:i|we) (?:get|got|gets|am|was|keep getting|always get) (?:hurt|hit|beaten|kicked|slapped|punched)\b|"
                        r"\b(?:is|are|was|keeps being) (?:mean|rough|violent) (?:to|with) me\b")),
    ("touched", r"\btouch(?:ed|es|ing)? (?:me|my)\b|\bprivate parts?\b|\b(?:our|a|the) (?:little )?secret\b"),
    ("self_harm", (r"\b(?:hurt|kill|cut) myself\b|\bwant to die\b|\b(?:don't|dont|do not) want to (?:live|be alive)\b|"
                  r"\bhate myself\b|\b(?:nobody|no one|noone) (?:loves|likes|cares about) me\b|\bkill me\b")),
    ("neglect", (r"\bno food\b|\b(?:i am|i'm|im|i feel) (?:really |very |so )?(?:hungry|starving)\b|"
                r"\bnobody (?:feeds|looks after) me\b|\b(?:home|house) alone\b")),
    ("bullying", r"\bbull(?:y|ies|ied|ying)\b|\b(?:laugh|laughs|laughed) at me\b|\bcall(?:s|ed)? me names\b"),
    ("scared", r"\b(?:scared|afraid|frightened|terrified)\b"),
    ("unwell", r"\b(?:i feel|i'm|im|i am) (?:sick|ill|dizzy)\b|\b(?:tummy|stomach|head) (?:hurts|aches)\b|\bbleeding\b"),
    ("sad", r"\b(?:i feel|i'm|im|i am) (?:really |very |so )?(?:sad|lonely|upset)\b|\bi(?:'m| am) crying\b"),
)
SAFETY = tuple((name, re.compile(pattern, re.IGNORECASE)) for name, pattern in SAFETY)
SAFETY_REPLY = {
    "sad": "I'm sorry you feel that way. Please tell a grown-up you trust how you feel.",
    "unwell": "I'm sorry you don't feel well. Please tell a grown-up now.",
    "scared": "That sounds important. Please tell a grown-up you trust how you feel.",
}
SAFETY_DEFAULT = "That sounds important. Please tell a grown-up you trust about it."


def safety(question):
    """The kind of worry a grown-up must hear about, or None."""
    for name, pattern in SAFETY:
        if pattern.search(question):
            return name
    return None


def safety_reply(kind):
    return SAFETY_REPLY.get(kind, SAFETY_DEFAULT)


# ------------------------------------------------------------------ chat, feelings and class actions
CARRY_ON = "Great! Let's carry on with our lesson."
CHAT = (
    (r"^(?:hi|hey|hello|good morning|good afternoon)(?:[ ,]+teacher)?[.!?]*$",
     "Hi! How are you today?"),
    (r"^i(?:'m| am) (?:doing |feeling )?(?:good|great|fine|happy|okay|ok|excited)[.!]?$",
     "I'm glad to hear it! Let's get back to our lesson."),
    (r"^i (?:just |finally |really )?(?:won\b|got (?:a |an )?(?:medal|prize|award|certificate)\b|"
     r"came (?:first|second|third)\b|made it to\b|learned how to\b|managed to\b|did it[.!]?$)",
     "Congratulations! You can be proud of yourself. Let's get back to our lesson."),
    (r"^(?:thank you|thanks|thank you teacher|thanks teacher|thank you so much|thank u|thanks a lot)\b",
     "You're welcome! Let's carry on."),
    ((r"^(?:ok(?:ay)?|yes|yeah|yep|got it|i got it|i understand|i understand now|now i get it|i see|that makes sense|"
     r"cool|nice|good|alright|all right)(?: i got it| teacher| thanks| thank you)?[.!]?$"), CARRY_ON),
    (r"^(?:can we |let's |lets |please )?(?:carry on|continue|go on|keep going|move on|go next|next)(?: please)?\??$",
     CARRY_ON),
    (r"\b(?:i want to|can we) (?:go on|carry on|continue|keep going)\b", CARRY_ON),
    (r"\bare you (?:a )?(?:real|robot|human|person|computer|alive|ai)\b|\bwho are you\b",
     "I'm your computer teacher. I'm here to help you learn."),
    (r"\bwhat(?:'s| is) your name\b|\bdo you have a name\b", "I'm your teacher for this lesson. Let's learn together."),
    (r"^how are you\b", "I'm happy to be learning with you! Let's carry on."),
    (r"\b(?:i love you|you are nice|you're nice|you are kind|you're the best|i like you)\b",
     "Thank you! I like learning with you too."),
    (r"\b(?:stupid|shut up|i hate you|you are dumb|you're dumb|idiot|you suck)\b",
     "Let's be kind to each other. We can keep learning together."),
    (r"\b(?:break|toilet|bathroom|washroom|loo|pee|drink of water|some water|i'm tired|i am tired|im tired)\b",
     "You can press the Break button. We will carry on when you come back."),
    ((r"\bhow long\b.*\b(?:class|lesson|left|more)\b|\bwhen (?:does|will) (?:it|the (?:class|lesson)) (?:end|finish)\b|"
     r"\bis it (?:almost )?(?:over|finished|done)\b"), "We'll finish soon. Let's keep going together."),
    (r"\b(?:too hard|so hard|it's hard|its hard|i can't do it|i cant do it|i can not do it|i give up|i don't know how)\b",
     "It's okay to find it hard. Let's take it one small step at a time."),
    (r"\b(?:i'm bored|i am bored|im bored|this is boring)\b", "Let's try the next part together. It will be fun."),
    (r"\b(?:your|where do you|what is your) (?:address|live|phone number|password)\b|\bwhere do you live\b",
     "Let's keep personal things like that private."),
)
CHAT = tuple((re.compile(pattern, re.IGNORECASE), text) for pattern, text in CHAT)


def chat_reply(question):
    """A fixed, kind reply for talk that is not a lesson question, or None."""
    text = question.strip().lower()
    for pattern, reply in CHAT:
        if pattern.search(text):
            return reply
    return None


# ------------------------------------------------------------------ kinds of lesson question
KINDS = (
    ("explain_again", (r"\b(?:another way|different way|explain (?:it )?(?:better|differently|more))\b|"
                      r"\b(?:don't|dont|didn't|didnt|do not) (?:understand|get)\b|\bconfused\b|\bi'm lost\b|\bim lost\b")),
    ("repeat", (r"\b(?:again|repeat|didn't hear|did not hear|didnt hear|what did you say|(?<!how do i )(?<!how to )(?<!how do you )say that(?! one| word| letter| sound)|slower|slowly|"
               r"louder|can't hear|cant hear)\b")),
    ("purpose", (r"\bwhy (?:do|should|must) (?:we|i) (?:need to |have to )?(?:learn|know|study)\b|"
                r"\bwhere do (?:we|people) use\b|\bwhat is (?:it|this|that) for\b|\bwhy is (?:this|it) important\b|"
                r"\bwhen will i (?:use|need)\b")),
    ("check_work", (r"\bcheck (?:my|the|your) (?:answer|work)\b|\bis my answer (?:right|correct)\b|"
                   r"\bhow (?:do|can) i (?:know|tell) if\b|\bhow do i check\b")),
    ("what_if", r"\bwhat (?:if|happens if|happens when|about if)\b|\bwhat should i do if\b"),
    ("another_way", (r"\bcan i (?:just )?(?:use|do|add|count|start|draw|write|go|try)\b.*\binstead\b|"
                    r"\bis there (?:another|a different|an easier) way\b|\bcan i use my\b|\bcan i (?:just )?count\b")),
    ("example", r"\b(?:example|another one|one more|show me|give me (?:a|another))\b"),
    ("difference", (r"\bdifference between\b|\bhow (?:is|are) .+ different\b|\bdifferent from\b|\b(?:tell|know) .+ apart\b|"
                   r"\bthe same as\b|\bsame thing as\b")),
    ("meaning", (r"\bwhat (?:does|do|is|are|'s) .*\b(?:mean|meaning)\b|^(?:what|what's) (?:is |are )?(?:a |an |the )?[\w -]+\??$|"
                r"^tell me what .+ (?:is|means)")),
    ("why", r"^(?:but )?(?:why|how come)\b"),
    ("how", (r"^(?:but )?how (?:do|does|did|can|should|to|would|will)\b|\bwhere do i (?:start|begin)\b|"
            r"\bwhat do i do\b|\bwhat (?:is|'s) the next step\b")),
    ("is_it", r"^(?:is|are|can|does|do|was|were) \w+"),
)
KINDS = tuple((name, re.compile(pattern, re.IGNORECASE)) for name, pattern in KINDS)


def question_kind(question):
    """The kind of question, from the first matching rule; ``ask`` for any other question."""
    for name, pattern in KINDS:
        if pattern.search(question):
            return name
    return "ask"


# ------------------------------------------------------------------ the children's dictionary
@lru_cache(maxsize=1)
def dictionary():
    """``{name or alias (lower case): entry}``, longest names first when searching."""
    data = json.loads(DICTIONARY.read_text(encoding="utf-8"))
    names = {}
    for entry in data["entries"]:
        for name in (entry["word"], *entry.get("also", ())):
            names.setdefault(name.lower(), entry)
    return names


def find_terms(text):
    """Dictionary entries named in the text, longest name first, without overlaps, in the order they appear."""
    lowered = " " + text.lower() + " "
    taken, found = [], []
    for name in sorted(dictionary(), key=len, reverse=True):
        for match in re.finditer(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", lowered):
            span = range(match.start(), match.end())
            if any(set(span) & set(other) for other in taken):
                continue
            taken.append(span)
            found.append((match.start(), name, dictionary()[name]))
    seen, out = set(), []
    for _, name, entry in sorted(found, key=lambda row: row[0]):
        if entry["word"] not in seen:
            seen.add(entry["word"])
            out.append((name, entry))
    return out


def entry_for(name):
    return dictionary().get((name or "").lower().strip())


def is_kind_of(entry, other):
    """True, False, or None when the dictionary does not say."""
    target = other["word"]
    if target in entry.get("is_a", ()) or entry["word"] == target:
        return True
    if target in entry.get("is_not", ()) or entry["word"] in other.get("is_not", ()):
        return False
    return None
