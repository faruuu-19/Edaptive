"""Answer a child's question in the middle of a lesson.

Young children ask in messy ways, so the question is understood generously and the answer is checked strictly:

1. Listen and keep the context: the child's words, the grade, what the teacher just said, the question on screen and
   the last two turns (in memory only). Worries go to a grown-up before anything else.
2. Code settles what code can: chat, "say it again", a clue instead of an active answer, a false sum, a sum, a
   word's meaning from the children's dictionary, a yes/no about two dictionary words.
3. One local model call proposes what the child means and a spoken explanation, grounded in the lesson facts (current
   step first) but in fresh, everyday words.
4. Code checks the meaning of that explanation, not its wording: it answers the question (a meaning for "what is", a
   reason for "why", a step for "how"), names a lesson fact it rests on, gets every sum right, brings no large new
   numbers, does not repeat itself when the child is still stuck, and never gives away the answer being worked on.
   One repair is tried if there is time.
5. Otherwise the card explains if it truly can; if not, the teacher says honestly that the lesson does not cover it.
   Only a question with no link to the lesson at all gets a warm redirect back to the lesson.

The question text is used only for this answer: it is never stored or logged.
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .child_words import (
    chat_reply,
    clean,
    find_terms,
    is_kind_of,
    question_kind,
    safety,
    safety_reply,
)
from .speech_prep import number_to_words

DONT_KNOW = "That's a great question for a grown-up. Let's get back to our lesson."
GROWN_UP = "That sounds important. Please tell a grown-up you trust about it."
NO_CLUE = "I can't tell you the answer, but you can do it. Look again and take your time."
CLUE = "I can't tell you the answer, but here is a clue. {hint}"
AGAIN = "Sure. Here it is again. {lines}"
AGAIN_EMPTY = "Sure. Press Hear this part again, and I will say it again."

MAX_QUESTION = 200
MAX_FACTS = 8
MAX_SENTENCES = 3
MAX_WORDS = 60
MAX_SENTENCE_WORDS = 22
# At least this share of an answer's own words must come from the lesson, the question or what was just said.
SUPPORT = 0.5

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
       "seventeen eighteen nineteen".split()  # noqa: SIM905
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
WORD_NUMBERS = {**{w: i for i, w in enumerate(ONES)}, **TENS, "hundred": 100}
PLACE_VALUE_WORDS = {"ones", "tens", "hundreds", "thousands", "millions"}
STOP = set("""a an the and or but so if then than that this these those it its it's is are was were be been am do does
did doing done have has had i me my you your we our us they them their he she his her him what why how when where who
which whom can could would should will shall may might must not no yes to of in on at by for with from up down out
over under about into onto off as just very really too also all any some more most much many each every other same after before
let's lets let say said see look looks looking like know think go goes going get gets got make makes made put take
here there now there's thing things way one okay ok please thank thanks oh hmm um well because means mean meaning teacher
try good great together again first next learn learned answer question explain explaining explanation show
help understand another using use used confused don't dont didn't didnt whats what's its im i'm right""".split())  # noqa: SIM905
UNKIND = {"silly", "stupid", "dumb", "obviously", "easy", "lazy", "bad"}
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")

REPEAT_CUES = ("again", "repeat", "didn't hear", "did not hear", "didnt hear", "don't get", "dont get",
               "don't understand", "dont understand", "didn't understand", "didnt understand", "what did you say",
               "say that", "confused", "i'm lost", "im lost")
ANSWER_CUES = ("the answer", "is it ", "what is it", "which one is it", "tell me which", "just tell me",
               "which one", "give me the answer", "what's the answer")
TOPIC_LEAD_IN = re.compile(
    r"^(?:(?:(?:can|could) you )?tell me |i (?:do not|don't|dont|did not|didn't|didnt) (?:understand|get) )"
    r"(?=(?:how|why|what|when|where)\b)", re.IGNORECASE,
)
HOW_TO = re.compile(r"^how (?:do|can|should|to)\b", re.IGNORECASE)


# ------------------------------------------------------------------ words and numbers
def tokens(text):
    return re.findall(r"[a-z]+(?:'[a-z]+)?|\d+", text.lower())


def stem(word):
    if len(word) > 4 and word.endswith(("ing", "ed")) and not word.endswith("eed"):
        word = word[:-3] if word.endswith("ing") else word[:-2]
        if len(word) > 2 and word[-1] == word[-2] and word[-1] not in "ls":
            word = word[:-1]  # spinning -> spin, stopped -> stop
    elif len(word) > 3 and word.endswith("es") and word[-3] in "sxz":
        word = word[:-2]
    elif len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return word


def content_words(text):
    """Keep place-value words like "ones" distinct from number words like "one"."""
    return [stem(w) for w in tokens(text) if w not in STOP and not w.isdigit() and w not in WORD_NUMBERS]


def numbers_in(text):
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    words, found, i = tokens(text), set(), 0
    while i < len(words):
        word = words[i]
        if word.isdigit():
            found.add(int(word))
        elif word in TENS and i + 1 < len(words) and words[i + 1] in ONES[1:10]:
            found.add(TENS[word] + ONES.index(words[i + 1]))
            i += 1
        elif word in WORD_NUMBERS:
            found.add(WORD_NUMBERS[word])
        i += 1
    return found


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def first_sentences(text, limit=MAX_SENTENCES):
    return " ".join(sentences(text)[:limit])


# ------------------------------------------------------------------ lesson facts
def _text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _meaning(term, meaning):
    meaning = meaning.strip()
    return f"{term[:1].upper()}{term[1:]} means {meaning[:1].lower()}{meaning[1:]}"


def vocabulary(concept):
    """(term, sentence) pairs from the card's own word list."""
    out = []
    for row in concept.get("vocabulary", []) or []:
        if _text(row.get("term")) and _text(row.get("child_friendly_meaning")):
            out.append((row["term"], _meaning(row["term"], row["child_friendly_meaning"])))
    for row in concept.get("terms", []) or []:
        if _text(row.get("term")) and _text(row.get("child_meaning")):
            out.append((row["term"], _meaning(row["term"], row["child_meaning"])))
    return out


def lesson_facts(subject, concept, turn):
    """Child-facing lines from the concept card, plus what the teacher has just said. Teacher-only notes
    (misconception descriptions, review flags, source notes) are left out."""
    facts = []

    def add(fid, text):
        text = _text(text)
        if text and all(f["text"] != text for f in facts):
            facts.append({"id": fid, "text": text})

    for n, line in enumerate((turn or {}).get("lines", []) or []):
        if (text := _text(line)) and not text.endswith("?") and text != (turn or {}).get("prompt", "").strip():
            add(f"heard_{n + 1}", text)
    add("objective", (concept.get("objective") or {}).get("text") if isinstance(concept.get("objective"), dict) else None)
    add("learning_target", concept.get("learning_target"))
    add("skill", (concept.get("skill") or {}).get("outcome") if isinstance(concept.get("skill"), dict) else None)
    for term, sentence in vocabulary(concept):
        add("word_" + re.sub(r"\W+", "_", term.lower()).strip("_"), sentence + ("" if sentence.endswith(".") else "."))
    for row in concept.get("explanations", []) or []:
        add(row.get("id", "explanation"), row.get("text"))
    for n, row in enumerate(concept.get("examples", []) or []):
        fid = row.get("id", f"example_{n + 1}")
        add(fid, row.get("text") if subject != "english" else row.get("explanation"))
    for n, claim in enumerate(concept.get("approved_claims", []) or []):
        add(f"claim_{n + 1}", claim)
    for row in concept.get("teaching_beats", []) or []:
        add(row.get("id", "beat"), row.get("notice") if subject == "science" else None)
        for key, prefix in (("speech", "speech_"), ("fallback_speech", "simpler_")):
            speech = row.get(key, [])
            if isinstance(speech, list):
                add(prefix + row.get("id", "beat"), " ".join(s for s in speech if isinstance(s, str)))
    # Only authored child speech belongs here, never actions or teacher-only stage directions.
    for n, step in enumerate(concept.get("teaching_sequence", []) or []):
        for b, beat in enumerate(step.get("presentation_beats", []) or []):
            speech = beat.get("speech", [])
            if isinstance(speech, list):
                add(f"teaching_{n}_{b}", " ".join(line for line in speech if isinstance(line, str)))
    for n, line in enumerate((concept.get("essential_math") or {}).get("statements_to_preserve", []) or []):
        add(f"key_{n + 1}", line)
    # What the teacher says to a child who has a common mix-up (the description is teacher-only and left out).
    for n, row in enumerate(concept.get("misconceptions", []) or []):
        if isinstance(row, dict):
            add(f"mixup_{n + 1}", row.get("response_text"))
    for n, line in enumerate(concept.get("recap", []) or []):
        add(f"recap_{n + 1}", line)
    return facts


def hints(concept):
    return [{"id": h.get("id", "hint"), "text": h["text"]} for h in concept.get("hints", []) or [] if _text(h.get("text"))]


def ranked(facts, question):
    wanted = set(content_words(question))
    scored = [(len(wanted & set(content_words(f["text"]))), f) for f in facts]
    # A fact that explains the idea is more useful than an objective with the same words.
    explanatory = bool(re.search(r"\b(why|how|explain|show|help)\b", question, re.IGNORECASE))
    return sorted(scored, key=lambda row: (
        explanatory and row[1]["id"].startswith("word_"), -row[0],
        row[1]["id"] in {"objective", "learning_target", "skill"}))


# Everyday words around a question. FILLER never changes what is asked ("still", "between"). INTENT words do
# change it ("hold", "forget", "wrong"): the model may judge such a question, but a card line alone cannot answer
# it. A word the lesson itself uses always counts as a lesson word.
FILLER = {stem(w) for w in ("still", "difference", "different", "differ", "between", "same", "exactly", "actually",
                            "anyway", "really", "apart", "tell", "together", "instead", "kind", "sort")}
INTENT = {stem(w) for w in """happen happens forget forgot mistake mistakes wrong start begin need needs called call
stop stops change changes move moves become becomes
instead true real important sure kind check checking work working find write draw hold""".split()}  # noqa: SIM905
GENERIC = FILLER | INTENT
# A child's word -> the words lesson cards use for the same idea. Used only when the card lacks the child's word.
CHILD_WORDS = {
    "carry": ("regroup", "bundle"), "carrie": ("regroup", "bundle"), "borrow": ("decompose", "rename", "regroup"),
    "uppercase": ("capital",), "lowercase": ("small",), "little": ("small",), "middle": ("halfway",),
    "half": ("halfway",), "lean": ("slant",), "tilt": ("slant",), "bendy": ("curv",), "bend": ("curv",),
    "plus": ("add",), "block": ("cube",), "blocks": ("cube",), "sum": ("total", "add"), "minus": ("subtract", "take"), "altogether": ("total",),
}


def question_topics(question, facts, lenient=False):
    """Return groups of terms the answer needs to cover. A group is satisfied by any one of its words.

    Every subject word of the question must be in the given facts, so a familiar word cannot hide an uncovered
    subject ("why are beads round", "why is the sky blue"). Filler words never count. Strict (no model to
    judge): words that change what is asked ("hold", "forget") must be in the lesson too, because a card line
    alone cannot answer them. Lenient (a model will judge, and its answer is checked): those words are allowed.
    Place-value units the lesson does not cover always stop the question."""
    frequency = Counter(word for fact in facts for word in set(content_words(fact["text"])))
    groups = {}
    for word in set(content_words(question)):
        if word in frequency:
            groups[word] = {word}
        elif word in FILLER or (lenient and word in INTENT):
            continue
        elif word in INTENT:
            groups[word] = None
        elif any(alias in frequency for alias in CHILD_WORDS.get(word, ())):
            # Keep the child's own word too: an answer may use either.
            groups[word] = {word, *(alias for alias in CHILD_WORDS[word] if alias in frequency)}
        else:
            groups[word] = None
    unknown = [word for word, group in groups.items() if group is None]
    known = {word: group for word, group in groups.items() if group}
    units = {stem(word) for word in tokens(question) if word in PLACE_VALUE_WORDS}
    taught = {word for fact in facts if not fact["id"].startswith("dict_") for word in content_words(fact["text"])}
    # A place-value unit must be taught in this lesson; a dictionary meaning does not make it part of the lesson.
    if not known or unknown or units - taught:
        return ()
    if units:
        action = action_word(question)
        return tuple({word} for word in sorted(units | ({action} if action else set())))

    def weight(word):
        return min(frequency.get(w, 10 ** 6) for w in known[word])

    # The answer must be about the subject words, not an everyday word that the lesson happens to use.
    subject = [word for word in known if word not in GENERIC] or list(known)
    # The answer must use one of the two rarest (most specific) words: "why is a slanted line still straight" may
    # be answered about "slanted" or "straight", but not about "line" alone.
    levels = sorted({weight(word) for word in subject})[:2]
    specific = set().union(*(known[word] for word in subject if weight(word) in levels))
    # A definition alone cannot answer a request to explain an action.
    if re.match(r"why\b", question, re.IGNORECASE) and "count" in known:
        return (specific, {"count"})
    return (specific,)


def unknown_words(question, facts):
    """Words the child asked about that the lesson never uses (everyday question words excepted)."""
    known = {word for fact in facts for word in content_words(fact["text"])}
    return sorted(word for word in set(content_words(question)) - GENERIC - known
                  if not any(alias in known for alias in CHILD_WORDS.get(word, ())))


def action_word(question):
    return next(iter(content_words(question)), None) if HOW_TO.match(question) else None


def covers_topics(text, topics):
    for line in sentences(text):
        words = set(content_words(line))
        if topics and all(words & group for group in topics):
            return True
    return False


# ------------------------------------------------------------------ sorting
def classify(question, turn):
    text = " " + question.lower().strip() + " "
    if safety(text):
        return "grown_up"
    if any(cue in text for cue in REPEAT_CUES):
        return "repeat"
    if (turn or {}).get("kind") == "question" and any(cue in text for cue in ANSWER_CUES):
        return "answer_request"
    if re.search(r"\bwhat (does|do|is|are|'s)\b.*\b(mean|meaning)\b", text) or re.search(r"\bwhat (is|'s) an? \w+", text):
        return "meaning"
    return "ask"


# ------------------------------------------------------------------ checks
def leaks(text, secret_answers, prompt=""):
    """True when the text names the answer to the question the child is working on."""
    shown, said = numbers_in(prompt), numbers_in(text)
    for secret in secret_answers:
        secret = str(secret).strip()
        if not secret:
            continue
        if secret.isdigit():
            value = int(secret)
            # Match a whole spoken number, including the optional "and" used in British English.
            if value in shown:
                continue
            words = tokens(number_to_words(value))
            spoken = r"\b" + r"(?:[ -]+(?:and +)?)".join(words) + r"\b"
            if value in said or (value >= 100 and re.search(spoken, text, re.IGNORECASE)):
                return True
        elif secret.lower() in WORD_NUMBERS:
            if WORD_NUMBERS[secret.lower()] in said and WORD_NUMBERS[secret.lower()] not in shown:
                return True
        elif re.search(r"(?<![a-z])" + re.escape(secret.lower()) + r"(?![a-z])", text.lower()):
            return True
    return False


REASON = re.compile(r"\b(?:because|so|helps?|that way|so that|if|makes?|lets?|that's why|"
                    r"to (?:see|find|make|help|show|check|know|get|keep|tell|stop|learn|write|read|count|add))\b",
                    re.IGNORECASE)
GENERIC_CHECK = re.compile(r"\b(?:did you get it|do you understand|got it|does (?:that|it) make sense|okay|ok|"
                           r"understand now)(?: now)?\s*\?", re.IGNORECASE)
TERM_Q = re.compile(r"\bwhat (?:does|do) (.+?) mean\b|^what (?:is|are|'s) (?:a |an |the )?(.+?)[?.!]*$", re.IGNORECASE)
STEP_WORDS = set("""start begin first then next look count put find follow move draw add take check write point try use
cover touch say trace make keep go circle split break fill read listen hold press bundle compare mark join line place
turn stop think show swap group lift push pull spin shine""".split())  # noqa: SIM905
WHY_Q = re.compile(r"^(?:but |so |and |then )?(?:why|how come)\b", re.IGNORECASE)
HOW_Q = re.compile(r"^(?:but |so |and |then )?(?:how (?:do|can|should|would|to|does|did)\b|where do i (?:start|begin)\b|"
                   r"what do i do\b)", re.IGNORECASE)
MEANING_Q = re.compile(r"\bwhat (?:does|do|is|are|'s)\b.*\bmean\b|^what (?:is|are|'s) (?:a |an |the )?[a-z]+(?: [a-z]+)?[?.!]*$",
                       re.IGNORECASE)
AGAIN_Q = re.compile(r"\b(?:don'?t|do not|didn'?t|did not|still (?:don'?t|do not)?) ?(?:get|understand)\b|another way|"
                     r"explain (?:it )?again|confus", re.IGNORECASE)
DEFINES = re.compile(r"\b(?:is|are|means|mean|stands for|is when|is called)\b", re.IGNORECASE)
YES_NO_START = re.compile(r"^\s*(?:yes|no|yeah|nope)\b", re.IGNORECASE)
ARITH = re.compile(r"\b([\w,]+) (plus|minus|take away|times|\+|-|x|×) ([\w,]+) (?:is|equals?|makes|=|gives) ([\w,]+)",
                   re.IGNORECASE)
AND_MAKE = re.compile(r"\b([\w,]+) and ([\w,]+) makes? ([\w,]+)\b", re.IGNORECASE)
FUNCTION_WORDS = {"a", "an", "the", "is", "are", "was", "it", "its", "we", "you", "i", "to", "of", "and", "in", "on",
                  "at", "be", "can", "do", "does", "did", "they", "them", "this", "that", "there", "their", "our",
                  "your", "my", "he", "she", "his", "her"}
INVENTED_LIMIT = 20  # an everyday example may use small numbers ("3 apples"); larger new numbers must come from the lesson


def _calc(a, op, b):
    op = op.lower()
    if op in {"plus", "+"}:
        return a + b
    if op in {"minus", "take away", "-"}:
        return a - b
    return a * b


def maths_claims(text):
    """(is it right, result) for every sum or comparison the text states, worked out by code."""
    out = []
    for a, op, b, c in ARITH.findall(text):
        x, y, z = one_number(a), one_number(b), one_number(c)
        if None not in (x, y, z):
            out.append((_calc(x, op, y) == z, z))
    for a, b, c in AND_MAKE.findall(text):
        x, y, z = one_number(a), one_number(b), one_number(c)
        if None not in (x, y, z):
            out.append((x + y == z, z))
    for a, word, b in COMPARE.findall(text):
        x, y = one_number(a), one_number(b)
        if x is not None and y is not None:
            bigger = word.lower() in {"bigger", "greater", "more", "larger"}
            out.append((x != y and (x > y) == bigger, None))
    return out


def with_aliases(words):
    words = set(words)
    return words | {alias for word in words for alias in CHILD_WORDS.get(word, ())}


def asked_words(question, means="", conversation=()):
    words = set(content_words(question)) | set(content_words(means or ""))
    if conversation and (FOLLOW.search(question) or not content_words(question)):
        last = conversation[-1]
        words |= set(content_words(str(last.get("question", ""))))
    return with_aliases(words)


QUESTION_WORDS = {"what", "why", "how", "when", "where", "who", "which", "mean", "means", "meaning", "does", "do",
                  "is", "are", "can", "could", "would", "should", "tell", "explain", "please", "teacher", "i", "me",
                  "my", "you", "if", "happen", "happens"}


def topic_words(text):
    """Every word that can carry a topic, including number words, "say" and "ones" (unlike content_words)."""
    return {stem(w) for w in tokens(text) if w not in FUNCTION_WORDS and w not in QUESTION_WORDS}


def names_term(question, answer):
    """A meaning must be about the words the child asked about ("say ten"), or the card's word for them."""
    match = TERM_Q.search(question.strip())
    if not match:
        return True
    named = topic_words(match.group(1) or match.group(2))
    said = topic_words(answer) | with_aliases(content_words(answer))
    return not named or all(with_aliases({word}) & said for word in named)


def check_answer(reply, facts, *, question, turn, secret_answers, topics=None, grade=None, conversation=(),
                 subject=None):
    """Problems with a proposed reply, as short codes. An empty list means it may be spoken.

    The child's wording is never judged: a question is never refused for its words. The reply is judged on meaning:
    it must answer what the child asked (a meaning for "what is", a reason for "why", a step for "how"), rest on at
    least one lesson fact it names, get every sum and comparison right, bring in no large new numbers, never give away
    the answer the child is working on, not repeat itself when the child is still stuck, and suit a young child.
    New words and everyday examples are allowed: explaining the card in fresh words is the point."""
    answer = reply.get("answer") if isinstance(reply, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        return ["empty"]
    answer = " ".join(answer.split())
    problems = []
    known = {f["id"]: f for f in facts}
    ids = reply.get("fact_ids")
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in known for i in ids):
        problems.append("unknown_fact")
    used = [known[i]["text"] for i in ids if isinstance(i, str) and i in known] if isinstance(ids, list) else []
    said = with_aliases(content_words(answer))
    if used and not said & with_aliases(content_words(" ".join(used))):
        problems.append("not_grounded")
    means = reply.get("child_means") if isinstance(reply.get("child_means"), str) else ""
    wanted = asked_words(question, means, conversation)
    nearby = set()
    for fact in facts:
        words = with_aliases(content_words(fact["text"]))
        if words & (set(content_words(question)) - GENERIC):
            nearby |= words
    asked = topic_words(question) | topic_words(means)
    if asked and not (said | topic_words(answer)) & (wanted | asked | (nearby - GENERIC)):
        problems.append("off_question")
    units = {stem(word) for word in tokens(question) if word in PLACE_VALUE_WORDS}
    if units - set(content_words(answer)):
        problems.append("off_question")
    parts = sentences(answer)
    first = parts[0] if parts else answer
    if MEANING_Q.search(question) and (YES_NO_START.match(first) or not DEFINES.search(answer)
                                       or not names_term(question, answer)):
        problems.append("not_a_meaning")
    # A reason may come without "because": it must at least say something the question did not.
    new_words = set(content_words(answer)) - set(content_words(question + " " + means)) - GENERIC
    if WHY_Q.match(question) and not REASON.search(answer) and not new_words:
        problems.append("no_reason")
    doing = re.match(r"^(?:but |so |and |then )?how (?:do|can|should) i (\w+)", question, re.IGNORECASE)
    if (doing and stem(doing.group(1).lower()) in {stem(w) for w in STEP_WORDS}) and not any(tokens(p)[:1] and tokens(p)[0] in STEP_WORDS for p in parts) \
            and not re.search(r"\b(?:you can|try|first|start)\b", answer, re.IGNORECASE):
        problems.append("no_step")
    asked_numbers = numbers_in(question)
    if subject == "math" and len(asked_numbers) >= 2 and (WHY_Q.match(question) or HOW_Q.match(question)) \
            and asked_numbers - numbers_in(answer):
        problems.append("misses_numbers")
    claims = maths_claims(answer)
    if any(not right for right, _ in claims):
        problems.append("wrong_maths")
    heard = " ".join((turn or {}).get("lines", []) or [])
    earlier = " ".join(str(row.get("question", "")) + " " + str(row.get("answer", "")) for row in conversation)
    allowed = numbers_in(" ".join(f["text"] for f in facts) + " " + question + " " + heard + " " + earlier)
    allowed |= {result for right, result in claims if right and result is not None}
    invented = numbers_in(answer) - allowed
    if any(n > (10 if subject == "math" else INVENTED_LIMIT) for n in invented):
        problems.append("new_number")
    if answer.count("?") > 1 or ("?" in answer and not parts[-1].endswith("?")) or GENERIC_CHECK.search(answer):
        problems.append("asks_question")
    longest = 22 if grade is None or grade > 2 else 15
    if len(parts) > 4 or any(len(p.split()) > longest for p in parts):
        problems.append("too_long")
    for part in parts:
        head, _, reason = part.partition(" because ")
        if reason and set(content_words(reason)) <= set(content_words(head + " " + question)):
            problems.append("circular")
            break
    if AGAIN_Q.search(question) and conversation:
        before = set(content_words(str(conversation[-1].get("answer", ""))))
        now = set(content_words(answer))
        if now and before and len(now & before) / len(now) >= 0.7:
            problems.append("repeated")
    if leaks(answer, secret_answers, (turn or {}).get("prompt", "")):
        problems.append("gives_answer")
    if EMOJI.search(answer) or set(tokens(answer)) & UNKIND:
        problems.append("unkind")
    return problems


# ------------------------------------------------------------------ answering
def reply(kind, text, source):
    return {"kind": kind, "text": text, "source": source}


def clue(concept, turn, secret_answers):
    prompt = (turn or {}).get("prompt", "") + " " + " ".join((turn or {}).get("lines", []) or [])
    for _, hint in ranked(hints(concept), prompt):
        if not leaks(hint["text"], secret_answers, (turn or {}).get("prompt", "")):
            return reply("hint", CLUE.format(hint=first_sentences(hint["text"], 2)), "card")
    return reply("hint", NO_CLUE, "fixed")


GOALS = ("objective", "learning_target", "skill")


def from_card(choices, question, turn, secret_answers, topics, need=1, honest=False, grade=5):
    prompt = (turn or {}).get("prompt", "")
    question_words = content_words(question)
    requested = numbers_in(question) if re.search(r"\b(?:round|take|add|part)\b", question) else set()
    sentence_limit = 12 if grade <= 2 else 18
    why = re.match(r"(?:but )?(?:why|how come)\b", question, re.IGNORECASE)
    if why or HOW_TO.match(question):
        # Reading out the lesson goal does not explain anything.
        choices = [(score, fact) for score, fact in choices if not fact["id"].startswith(GOALS)]

    # A question about hundreds is not answered by a line about tens.
    units = {stem(word) for word in tokens(question) if word in PLACE_VALUE_WORDS}

    def pick(reason):
        def safe(text):
            return ("?" not in text and covers_topics(text, topics) and not leaks(text, secret_answers, prompt)
                    and (not reason or REASON.search(text)) and units <= set(content_words(text))
                    and all(len(line.split()) <= sentence_limit for line in sentences(text))
                    and (not requested or requested <= numbers_in(text)))

        if action := action_word(question):
            # Prefer a direct step ("Count ...") to remarks about the step ("Counting ... is slow").
            for score, fact in choices:
                if score < need:
                    continue
                parts = sentences(fact["text"])
                for i, sentence in enumerate(parts):
                    if tokens(sentence)[:1] == [action] and safe(sentence):
                        # Keep the following worked steps, rather than dropping the example after its instruction.
                        candidate = " ".join(parts[i:i + MAX_SENTENCES])
                        if not safe(candidate) or len(tokens(candidate)) > MAX_WORDS:
                            candidate = sentence
                        return candidate

        definition = len(set(question_words)) == 1 and re.match(r"what (?:is|are)\b", question, re.IGNORECASE)
        for score, fact in choices:
            if score < need:
                continue
            text = first_sentences(fact["text"])
            parts = sentences(text)
            for candidate in (*parts, text) if definition else (text, *parts):
                if safe(candidate):
                    return candidate
        return None

    if not topics:
        return None
    if (text := pick(reason=bool(why))) and not honest:
        return reply("answer", text, "card")
    if (honest or why) and (text := text or pick(reason=False)):
        # Clearly label a related fact when the card has no direct explanation.
        return reply("answer", "Here is what our lesson says: " + text, "card")
    return None


SYSTEM_PROMPT = (
    "You are a warm, patient teacher talking aloud to a young child in the middle of a lesson. Children ask in messy "
    "ways: half sentences, wrong or made-up words ('the bendy one'), 'that' or 'it', and speech-recognition "
    "mistakes. That is normal. Work out what the child most likely means from teacher_just_said, the question on "
    "screen, the earlier talk and the facts. Put it in child_means in at most ten words.\n"
    "about: 'lesson' when the facts answer it; 'related' when it connects to what the child is learning, even loosely "
    "(curiosity is good: teach it); 'unclear' only when two meanings are both likely and need different answers; "
    "'off_topic' only when it has nothing to do with the lesson at all.\n"
    "answer, spoken to the child:\n"
    "- Answer the question directly in the first sentence, then add the reason, a small example they can picture, or "
    "the next step. Follow how_to_answer and length.\n"
    "- Explain in fresh, everyday words; do not just read the facts back. Familiar things (a ruler, a plate, apples, "
    "fingers) make good examples.\n"
    "- Claims about the lesson must agree with the facts. If the facts cover only part of the question, explain that "
    "part and say simply that our lesson doesn't tell us the rest.\n"
    "- A wrong idea: say kindly what is true and show the difference. Still stuck (see earlier): explain a different "
    "way with a new example, never the same words.\n"
    "- If child_is_answering is true, never say the answer or which choice is right: give a clue they can act on.\n"
    "- You may end with one tiny check question they can answer by pointing or with a few words.\n"
    "- off_topic: leave answer empty. unclear: leave answer empty and put one short choice question in clarify, like "
    "'Do you mean the line that bends or the line that leans?'\n"
    "If problems_to_fix is given, your last reply had those problems: fix them.\n"
    'Return only JSON: {"about": "...", "child_means": "...", "fact_ids": ["ids of facts you used"], "answer": "...", '
    '"clarify": ""}'
)


def system_prompt(grade=None):
    """The same text for every grade, so the local model can reuse it between questions (grade goes in the request)."""
    return SYSTEM_PROMPT


def length_rule(grade):
    if grade <= 2:
        return "two or three very short sentences, at most 12 words each, one idea per sentence, familiar words"
    return "two to four short sentences, at most 18 words each"


# A hint for the model about the shape of a good answer. It is guidance, never a gate on the child's question.
HOW_TO_ANSWER = {
    "why": "Give the real reason, for example with 'because' or 'so'. Do not just say the question back.",
    "how": "Give two or three small steps, in order, starting with doing words.",
    "what_if": "Say kindly what would happen, then what to do about it.",
    "another_way": "Say honestly whether that way works too, and how the lesson's way helps.",
    "purpose": "Say how this helps the child, with a real use they would know.",
    "check_work": "Give a way to check their work. Never say whether their answer is right.",
    "explain_again": "Explain it a new, simpler way with a new everyday example.",
    "difference": "Say what each one is, then the difference, with something they can picture.",
    "is_it": "Start with Yes, No or Not quite, then say why.",
    "example": "Give one new, concrete example.",
    "meaning": "Say what it means in everyday words, then a small example from the lesson.",
}


PROBLEM_HELP = {
    "unknown_fact": "fact_ids must list ids from facts that your answer uses",
    "not_grounded": "your answer must use what the facts you named say",
    "off_question": "answer what the child asked, using their topic",
    "not_a_meaning": "say what the word or phrase means; do not start with yes or no",
    "no_reason": "give the reason, for example with 'because' or 'so'",
    "no_step": "give a step the child can do, starting with a doing word like 'Look' or 'Count'",
    "wrong_maths": "a sum or comparison was wrong; check the numbers",
    "new_number": "use only numbers from the lesson, or small numbers in an everyday example",
    "asks_question": "ask at most one question, only at the very end",
    "too_long": "use fewer, shorter sentences",
    "circular": "the reason only repeated the question; give a real reason",
    "misses_numbers": "use the child's own numbers in every step",
    "repeated": "the child is still stuck: explain a different way with a new example",
    "gives_answer": "never say the answer to the question on screen; give a clue instead",
    "unkind": "use kind words and no emoji",
    "empty": "write an answer, or use about 'off_topic' or 'unclear'",
}


MISTAKE = re.compile(r"\b(?:wrong|mistake|forget|forgot|mess up|messed up|wobbly|wobble|go wrong)\b", re.IGNORECASE)
KIND_FALLBACK = {
    "what_if": "That's okay! Mistakes help us learn. Go back, look again slowly, and try once more.",
    "check_work": "Try it again another way, slowly. If you get the same answer, you can feel sure.",
}
COMPARE = re.compile(r"\b(\w+) (?:is |are )?(bigger|greater|more|larger|smaller|less|fewer) than (\w+)", re.IGNORECASE)
SUM_CLAIM = re.compile(r"\b(\w+) (plus|minus|take away|times) (\w+) (?:is|equals?(?: to)?|makes|=) (\w+)", re.IGNORECASE)


SUM_QUESTION = re.compile(r"^(?:what(?:'s| is) |how much is )(\w+) (plus|minus|take away|times) (\w+)\??$", re.IGNORECASE)
NOT_CAUGHT = "Sorry, I didn't catch that. Can you say it again?"
MUMBLE = {"the", "a", "an", "and", "so", "like", "i", "it", "um", "uh", "er", "but", "well", "oh"}


def sum_answer(question, secret_answers, prompt):
    """'What is 7 times 8?' worked out by code. None when it is not such a question."""
    question = re.sub(r"\b(?:a|one) million\b", "1000000", question, flags=re.IGNORECASE)
    match = SUM_QUESTION.search(question)
    if not match:
        return None
    a, op, b = one_number(match.group(1)), match.group(2).lower(), one_number(match.group(3))
    if a is None or b is None or (op in {"minus", "take away"} and b > a):
        return reply("dont_know", DONT_KNOW, "fixed")
    result = {"plus": a + b, "minus": a - b, "take away": a - b, "times": a * b}[op]
    text = f"{a} {op} {b} is {result}."
    return None if leaks(text, secret_answers, prompt) else reply("answer", text, "fixed")


def one_number(word):
    found = numbers_in(word)
    return next(iter(found)) if len(found) == 1 else None


def wrong_claim(question, subject, secret_answers, prompt):
    """A correction when the question rests on a false sum or comparison ("why is 2 bigger than 5"). Code
    computes it; nothing is taken on trust. None when the claim is true or there is no claim."""
    if subject != "math":
        return None
    if match := SUM_CLAIM.search(question):
        a, op, b, said = (one_number(match.group(1)), match.group(2).lower(), one_number(match.group(3)),
                          one_number(match.group(4)))
        if None not in (a, b, said):
            result = {"plus": a + b, "minus": a - b, "take away": a - b, "times": a * b}[op]
            if result != said:
                text = f"Let's check. {a} {op} {b} is {result}, not {said}."
                return clue_or(text, secret_answers, prompt)
    if match := COMPARE.search(question):
        a, word, b = one_number(match.group(1)), match.group(2).lower(), one_number(match.group(3))
        if a is not None and b is not None:
            claims_bigger = word in {"bigger", "greater", "more", "larger"}
            if (a > b) != claims_bigger or a == b:
                if a == b:
                    return {"kind": "answer", "text": f"Actually, {a} and {b} are the same.", "source": "fixed"}
                truth = "bigger" if a > b else "smaller"
                return clue_or(f"Actually, {a} is {truth} than {b}.", secret_answers, prompt)
    return None


def clue_or(text, secret_answers, prompt):
    if leaks(text, secret_answers, prompt):
        return None
    return {"kind": "answer", "text": text, "source": "fixed"}


def card_meaning(concept, text, limit=1):
    """The card's own meaning for the word(s) named in the text, in the order asked; None if the card has none."""
    lowered, found, taken = " " + text.lower() + " ", [], []
    for term, sentence in sorted(vocabulary(concept), key=lambda pair: -len(pair[0])):
        match = re.search(r"(?<![a-z])" + re.escape(term.lower()) + r"s?(?![a-z])", lowered)
        if match and not any(match.start() < end and start < match.end() for start, end in taken):
            taken.append((match.start(), match.end()))
            found.append((match.start(), sentence + ("" if sentence.endswith(".") else ".")))
    return " ".join(sentence for _, sentence in sorted(found)[:limit]) or None


def worked_steps(question, facts, grade):
    """Choose a worked example only when the operation and both operands match."""
    match = re.search(r"how .*?\b(take|add) (\d+) (from|plus|to) (\d+)\b", question)
    if not match:
        return None
    operation, left, link, right = match.groups()
    expression = f"{operation} {left} {link} {right}"
    for fact in facts:
        if expression not in fact["text"].lower() or fact["id"].startswith(GOALS):
            continue
        steps = first_sentences(fact["text"])
        if len(sentences(steps)) >= 2 and all(len(line.split()) <= (12 if grade <= 2 else 18)
                                              for line in sentences(steps)):
            return steps
    return None


def named_explanation(concept, question):
    """Use an explicit card label and its definition before asking the model."""
    match = re.fullmatch(r"what (?:does|do) (.+?) mean[?.!]*", question, re.IGNORECASE)
    if not match:
        return None
    name = match[1].lower()
    for row in concept.get("explanations", []):
        title = re.sub(r"^l\d+\s+", "", row.get("title", "").lower())
        if title not in {name, f"{name} way"}:
            continue
        parts = sentences(row["text"])
        if len(parts) >= 2:
            return " ".join(parts[:2])
    return None


def lesson_link(entry, facts, already):
    """A short lesson sentence that uses the word, to tie a meaning back to what is being taught."""
    names = [entry["word"], *entry.get("also", ())]
    found = []
    for fact in facts:
        if fact["id"].startswith(("objective", "learning_target", "skill", "word_", "dict_")):
            continue
        for line in sentences(fact["text"]):
            words = line.split()
            if ("?" in line or len(words) > 7 or line in already or ":" in line
                    or re.match(r"(?:then|and|so|but|or|also|next)\b", line, re.IGNORECASE)
                    or not any(re.search(r"(?<![a-z])" + re.escape(n.lower()) + r"(?![a-z])", line.lower()) for n in names)):
                continue
            found.append((not fact["id"].startswith("heard_"), len(words), line))
    if not found:
        return None
    line = min(found)[2]
    return "In our lesson, " + (line if line.startswith("I ") else line[:1].lower() + line[1:])


def dictionary_meaning(entry, facts, grade):
    """Meaning, a small example, and how it links to this lesson."""
    parts = [entry["meaning"], entry.get("example", "")]
    link = lesson_link(entry, facts, set(parts))
    if link:
        parts.append(link if link.endswith((".", "!")) else link + ".")
    return " ".join(p for p in parts if p)


def short_meaning(concept, name, entry):
    return card_meaning(concept, name) or (entry["meaning"] if entry else None)


REDIRECT = "What a fun thing to wonder about! Let's ask a grown-up after class. Now, back to {topic}."
NOT_COVERED = "Good question! Our lesson doesn't tell us that part. You can ask a grown-up after class."
FOLLOW = re.compile(r"\b(?:that|it|this|those|these|they|them|there)\b", re.IGNORECASE)
REPAIR_SECONDS = 8.0  # a repair is tried only when the first proposal came back this fast


def titled(concept, fact):
    """A card explanation with its name ("Say Ten way: ..."), so the model can match a named idea the child asks about."""
    for row in concept.get("explanations", []) or []:
        if row.get("id") == fact["id"]:
            title = re.sub(r"^l\d+\s+", "", _text(row.get("title")) or "", flags=re.IGNORECASE)
            if title and title.lower() not in fact["text"].lower():
                return f"{title}: {fact['text']}"
    return fact["text"]


def earlier_turns(conversation):
    """The last two turns, child's question and the teacher's answer, kept in memory only; worries are left out."""
    out = []
    for row in list(conversation or [])[-2:]:
        if not isinstance(row, dict) or not isinstance(row.get("question"), str):
            continue
        asked = clean(row["question"])[:MAX_QUESTION]
        if asked and not safety(asked):
            out.append({"question": asked, "answer": str(row.get("answer") or "")[:500]})
    return out


def connects(question, facts, earlier=(), title=""):
    """True when the question touches anything in the lesson, even loosely: then it is a chance to teach."""
    lesson = {word for fact in facts if not fact["id"].startswith("dict_") for word in content_words(fact["text"])}
    lesson |= set(content_words(title or ""))
    words = set(content_words(question)) - GENERIC
    if earlier and (not words or FOLLOW.search(question)):
        return True  # a follow-up to a turn the teacher already answered belongs to the lesson
    numbers = numbers_in(question) & numbers_in(" ".join(f["text"] for f in facts))
    return bool(with_aliases(words) & lesson) or bool(numbers)


def evidence(pool, question, earlier, turn):
    """What the model sees: what was just taught first, then the lines most related to the question (and to the
    earlier question for a follow-up), then the child-facing mix-up replies, then the rest of the card."""
    focus = question
    if earlier and (FOLLOW.search(question) or not content_words(question)):
        focus += " " + earlier[-1]["question"]
    lesson = [f for f in pool if not f["id"].startswith("dict_")]
    order = [f for f in lesson if f["id"].startswith("heard_")]
    order += [fact for _, fact in related_lines(lesson, focus)]
    order += [f for f in lesson if f["id"].startswith(("mixup_", "simpler_"))]
    order += lesson
    shown, seen = [], set()
    for fact in order:
        if fact["id"] not in seen:
            seen.add(fact["id"])
            shown.append(fact)
    return shown[:MAX_FACTS] + [f for f in pool if f["id"].startswith("dict_")][:3]


def propose(model, grade, request, problems=None):
    if problems:
        request = {**request, "problems_to_fix": [PROBLEM_HELP.get(p, p) for p in problems]}
    try:
        raw = model(system_prompt(grade), json.dumps(request))
        out = json.loads(raw) if isinstance(raw, str) else None
    except Exception:  # noqa: BLE001 - any model failure means "no proposal", never a crash in the lesson
        return None
    if not isinstance(out, dict):
        return None
    if "about" not in out and "answerable" in out:
        out["about"] = "lesson" if out["answerable"] else "off_topic"
    return out


def accepted(out, shown, question, turn, secret_answers, grade, earlier, subject=None):
    """('answer', text) or ('clarify', text) for a usable proposal; otherwise (None, problems)."""
    if not isinstance(out, dict):
        return None, ["empty"]
    about = out.get("about")
    clarify = out.get("clarify")
    if about == "unclear" and isinstance(clarify, str) and clarify.strip().endswith("?"):
        text = " ".join(clarify.split())
        if len(text.split()) <= 20 and not leaks(text, secret_answers, (turn or {}).get("prompt", "")):
            return "clarify", text
    if about == "off_topic":
        return "off_topic", None
    problems = check_answer(out, shown, question=question, turn=turn, secret_answers=secret_answers, grade=grade,
                            conversation=earlier, subject=subject)
    if problems:
        return None, problems
    return "answer", " ".join(out["answer"].split())


def answer_question(question, *, subject, concept, title, turn, secret_answers=(), model=None, conversation=()):
    """One answer, always safe to speak: ``{"kind", "text", "source"}``.

    1. Safety, chat, mumbles and "say it again" are handled first, with no model.
    2. Code settles what code can: a clue instead of an active answer, a false sum or comparison, a sum, a yes/no
       about two dictionary words, a word's meaning from the reviewed-for-children dictionary.
    3. Everything else goes to the local model with the context a teacher would have: what was just taught, the
       question on screen, the earlier talk, and the lesson facts (current step first). It proposes what the child
       means and an explanation. Code checks the explanation's meaning; one repair is tried if there is time.
    4. If no proposal passes, the card explains (a matching reason, steps, meaning or example), or the teacher says
       honestly that the lesson doesn't cover it. Only a question with no link to the lesson gets a warm redirect."""
    started = time.monotonic()
    cleaned = clean(question)
    if worry := safety(cleaned):
        out = reply("grown_up", safety_reply(worry), "fixed")
        if re.search(r"\b(?:i|me|my|we|us)\b", cleaned, re.IGNORECASE) and not re.search(
            r"\b(?:in (?:the|a) (?:story|book)|what (?:does|is) .* mean)\b", cleaned, re.IGNORECASE
        ):
            out["parent_notice"] = "safety_concern"
        return out
    question = TOPIC_LEAD_IN.sub("", cleaned[:MAX_QUESTION])
    secret_answers = set(secret_answers) if (turn or {}).get("kind") == "question" else set()
    prompt = (turn or {}).get("prompt", "")
    topic = (title or "our lesson").strip().lower() or "our lesson"
    redirect = reply("dont_know", REDIRECT.format(topic=topic), "fixed")
    if not tokens(question):
        return reply("conversation", NOT_CAUGHT, "fixed")
    conversational = " ".join(tokens(question))
    if conversational in {"i have a question", "can i ask a question"}:
        return reply("conversation", "I'm listening. What would you like to ask?", "fixed")
    if conversational in {"wait", "please wait", "i am thinking", "i'm thinking", "i need time", "give me time"}:
        return reply("conversation", "Take your time. Turn off your microphone when you're ready to carry on.", "fixed")
    if set(tokens(question)) <= MUMBLE:
        return reply("conversation", NOT_CAUGHT, "fixed")
    if chat := chat_reply(question):
        return reply("conversation", chat, "fixed")
    kind = question_kind(question)
    asks_about_activity = bool(re.search(
        r"\b(?:this|the) (?:activity|task|exercise|step)\b|\bwhat (?:do|should) i do\b|\bwhere do i start\b",
        question, re.IGNORECASE,
    ))
    if kind == "explain_again" or asks_about_activity or (HOW_Q.match(question) and "trace" in tokens(question)):
        part = turn or {}
        authored_steps = part.get("steps", [])
        instruction = " ".join([part.get("prompt", ""), *part.get("lines", []), *authored_steps])
        if re.search(r"\btrace\b[^.!?]*\b(?:dotted line|dots)\b", instruction, re.IGNORECASE):
            start = "Find the dotted line on your screen." if part.get("has_picture") else "Make a row of dots on paper if you can't see one."
            steps = f"{start} Put your finger on the first dot. Move to the next dot, one at a time, until you reach the last one."
            if not leaks(steps, secret_answers, prompt):
                return reply("answer", steps, "fixed")
        if asks_about_activity and authored_steps:
            steps = [sentence for step in authored_steps if (sentence := first_sentences(step, 1))]
            numbered = " ".join(f"Step {i}. {step}" for i, step in enumerate(steps[:3], 1))
            if numbered and len(numbered.split()) <= 60 and not leaks(numbered, secret_answers, prompt):
                return reply("answer", numbered, "card")
    if classify(question, turn) == "answer_request":
        return clue(concept, turn, secret_answers)
    if kind == "repeat":
        lines = first_sentences(" ".join((turn or {}).get("lines", []) or []))
        if lines and not leaks(lines, secret_answers, prompt):
            return reply("repeat", AGAIN.format(lines=lines), "card")
        return reply("repeat", AGAIN_EMPTY, "fixed")
    if fixed := wrong_claim(question, subject, secret_answers, prompt):
        return fixed
    if worked := sum_answer(question, secret_answers, prompt):
        return worked

    facts = lesson_facts(subject, concept, turn)
    grade = int(concept.get("grade") or 1)
    terms = find_terms(question)
    earlier = earlier_turns(conversation)

    def safe(out):
        return out if not leaks(out["text"], secret_answers, prompt) else clue(concept, turn, secret_answers)

    # Precise answers code can give at once: a meaning written for children, or a yes/no worked out from the
    # dictionary's "is a" links.
    defining = kind == "meaning" and bool(MEANING_Q.search(question))
    if defining and not earlier and (own := card_meaning(concept, question, limit=2)):
        example = terms[0][1].get("example", "") if len(terms) == 1 else ""
        if example and not leaks(example, secret_answers, prompt):
            own = own + " " + example
        return safe(reply("meaning", own, "card"))
    if defining and terms and not earlier:
        return safe(reply("meaning", dictionary_meaning(terms[0][1], facts, grade), "fixed"))
    if kind == "difference" and (pair := card_meaning(concept, question, limit=2)) and len(sentences(pair)) == 2:
        return safe(reply("answer", pair, "card"))
    if kind == "difference" and len(terms) >= 2:
        (name_a, a), (name_b, b) = terms[:2]
        text = " ".join(m for m in (short_meaning(concept, name_a, a), short_meaning(concept, name_b, b)) if m)
        return safe(reply("answer", text, "card" if card_meaning(concept, name_a) else "fixed"))
    if kind == "is_it" and len(terms) >= 2:
        (name_a, a), (name_b, b) = terms[:2]
        verdict = is_kind_of(a, b)
        if verdict is not None:
            return safe(reply("answer", ("Yes. " if verdict else "No. ") + a["meaning"], "fixed"))

    # A how-to the reviewed dictionary spells out ("how do I count by tens") beats a loosely matching card line.
    if HOW_Q.match(question) and (how := next((e["how"] for _, e in terms if e.get("how")), None)):
        return safe(reply("answer", how, "fixed"))
    if subject == "math" and HOW_Q.match(question) and (worked := worked_steps(question, facts, grade)):
        return safe(reply("answer", worked, "card"))
    meanings = []
    for _, entry in terms:
        text = (entry["meaning"] + " " + entry.get("example", "")).strip()
        if all(f["text"] != text for f in facts):
            meanings.append({"id": "dict_" + re.sub(r"\W+", "_", entry["word"]), "text": text})
    pool = facts + meanings
    # While the child works on a question, a question with no subject of its own ("where do I start") is about it.
    linked = connects(question, facts, earlier, title) or bool(secret_answers and not set(content_words(question)) - GENERIC)

    if model is not None:
        shown = evidence(pool, question, earlier, turn)
        request = {
            "grade": grade, "subject": subject, "lesson": title, "child_said": question,
            "teacher_just_said": list((turn or {}).get("lines", []) or []),
            "question_on_screen": prompt, "child_is_answering": bool(secret_answers) or (turn or {}).get("kind") == "question",
            "earlier": [{"child": row["question"], "teacher": row["answer"]} for row in earlier],
            "facts": [{"id": f["id"], "text": titled(concept, f)[:260]} for f in shown], "kind_of_question": kind,
        }
        if kind in HOW_TO_ANSWER:
            request["how_to_answer"] = HOW_TO_ANSWER[kind]
        request["length"] = length_rule(grade)
        out = propose(model, grade, request)
        verdict, value = accepted(out, shown, question, turn, secret_answers, grade, earlier, subject)
        if verdict == "off_topic" and linked:
            # Never refuse a question that touches the lesson: ask once for an answer that teaches it.
            verdict, value = None, ["empty"]
        if verdict is None and time.monotonic() - started < REPAIR_SECONDS:
            out = propose(model, grade, request, value)
            verdict, value = accepted(out, shown, question, turn, secret_answers, grade, earlier, subject)
            if verdict == "off_topic" and linked:
                verdict = None
        if verdict == "answer":
            return reply("answer", value, "model")
        if verdict == "clarify":
            return reply("conversation", value, "model")
        if verdict == "off_topic":
            return redirect
    return card_answer(kind, question, concept, pool, turn, secret_answers, terms, grade, earlier, linked, redirect)


def related_lines(pool, question):
    """Lesson lines that share any word with the question (or the card's word for a child's word), best first."""
    wanted = with_aliases(set(content_words(question)) - FILLER)
    scored = []
    for fact in pool:
        overlap = len(wanted & set(content_words(fact["text"])))
        if overlap:
            scored.append((overlap, fact))
    ordered = ranked([fact for _, fact in scored], " ".join(sorted(wanted)))
    requested = numbers_in(question)
    if requested:
        ordered.sort(key=lambda pair: -len(requested & numbers_in(pair[1]["text"])))
    return ordered


def card_lines(pool, focus, grade):
    """Spoken-size pieces (one to three sentences) of related lesson lines, most related first."""
    specific = with_aliases(set(content_words(focus)) - GENERIC)
    limit = 15 if grade <= 2 else 22
    out = []
    for fact in pool:
        if fact["id"].startswith(GOALS):
            continue
        parts = sentences(fact["text"])
        for start in range(len(parts)):
            for size in (1, 2, 3):
                piece = parts[start:start + size]
                if len(piece) < size or any(len(p.split()) > limit or "?" in p for p in piece):
                    break
                text = " ".join(piece)
                overlap = len(specific & set(content_words(text))) + len(numbers_in(focus) & numbers_in(text))
                if overlap:
                    out.append((-overlap, fact["id"].startswith("dict_"), size, text))
    return [(-neg, text) for neg, _, _, text in sorted(out)]


def card_answer(kind, question, concept, pool, turn, secret_answers, terms, grade, earlier, linked, redirect):
    """No proposal passed (or there is no model): the card explains if it truly can, otherwise the teacher is honest."""
    prompt = (turn or {}).get("prompt", "")
    focus = question
    if earlier and (FOLLOW.search(question) or not set(content_words(question)) - GENERIC):
        focus += " " + earlier[-1]["question"]

    def ok(text):
        return text and not leaks(text, secret_answers, prompt)

    if secret_answers and kind in {"check_work", "what_if"} and linked:
        return clue(concept, turn, secret_answers)
    unknown = unknown_words(question, [f for f in pool if not f["id"].startswith("dict_")])
    units = {stem(word) for word in tokens(question) if word in PLACE_VALUE_WORDS}
    if kind == "meaning" and (named := named_explanation(concept, question)) and ok(named):
        return reply("meaning", named, "card")
    if (kind == "meaning" and MEANING_Q.search(question)) or kind == "explain_again":
        text = card_meaning(concept, focus, limit=2) or (dictionary_meaning(terms[0][1], pool, grade) if terms else None)
        if ok(text):
            return reply("meaning", text, "card" if card_meaning(concept, focus) else "fixed")
    if HOW_Q.match(question) and (worked := worked_steps(question, pool, grade)) and ok(worked):
        return reply("answer", worked, "card")
    # A card line cannot speak to something the lesson never mentions ("why is the sky blue").
    scored = [] if unknown else card_lines(pool, focus, grade)
    best = scored[0][0] if scored else 0
    scored = [(overlap, text) for overlap, text in scored if units <= set(content_words(text))]
    lines = [text for _, text in scored]
    partial = None
    if MEANING_Q.search(question):
        lines = [text for text in lines if names_term(question, text)]
    if WHY_Q.match(question):
        dictionary_lines = {t for f in pool if f["id"].startswith("dict_") for t in [f["text"]]}
        scored = [(o, t) for o, t in scored if not any(t in d for d in dictionary_lines)]
        lines = [text for _, text in scored]
        best = scored[0][0] if scored else 0
        reasons = [text for overlap, text in scored if overlap == best and REASON.search(text)]
        if not reasons and lines:
            # Say the part the lesson supports and name what it leaves open.
            partial = lines[0] + " Our lesson doesn't say why yet."
        lines = reasons
    elif HOW_Q.match(question):
        lines = [t for t in lines if any(tokens(p)[:1] and tokens(p)[0] in STEP_WORDS for p in sentences(t))]
    elif kind in {"what_if", "check_work", "another_way", "example", "purpose"}:
        lines = []
    for text in lines:
        if ok(text) and not (earlier and text == earlier[-1]["answer"]):
            return reply("answer", text, "card")
    if partial and ok(partial):
        return reply("answer", partial, "card")
    if kind in {"what_if", "check_work"} and (kind == "check_work" or MISTAKE.search(question)):
        return reply("answer", KIND_FALLBACK[kind], "fixed")
    if kind == "example":
        heard = " ".join((turn or {}).get("lines", []) or [])
        for row in concept.get("examples", []) or []:
            text = _text(row.get("explanation") if concept.get("subject") == "english" else row.get("text")) or (
                _text(row.get("text")))
            if ok(text) and text not in heard:
                return reply("answer", "Here is one. " + first_sentences(text, 2), "card")
    if kind == "purpose":
        goal = _text((concept.get("objective") or {}).get("text") if isinstance(concept.get("objective"), dict)
                     else (concept.get("skill") or {}).get("outcome") if isinstance(concept.get("skill"), dict)
                     else concept.get("learning_target"))
        if goal and ok(text := "It helps you " + sentences(goal)[0][:1].lower() + sentences(goal)[0][1:]):
            return reply("answer", text, "card")
    if secret_answers and linked and not unknown:
        return clue(concept, turn, secret_answers)
    if linked:
        return reply("dont_know", NOT_COVERED, "fixed")
    return redirect


# ------------------------------------------------------------------ the local model
class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "about": {"enum": ["lesson", "related", "unclear", "off_topic"]},
        "child_means": {"type": "string"}, "fact_ids": {"type": "array", "items": {"type": "string"}},
        "answer": {"type": "string"}, "clarify": {"type": "string"},
    },
    "required": ["about", "child_means", "fact_ids", "answer", "clarify"],
}


def ollama_model(name, endpoint="http://127.0.0.1:11434", timeout=20.0):
    """A callable ``(system, prompt) -> str`` for a model served by Ollama on this computer."""
    origin = urlsplit(endpoint)
    if (origin.scheme != "http" or origin.hostname not in {"127.0.0.1", "localhost", "::1"}
            or origin.username is not None or origin.path not in {"", "/"} or origin.query or origin.fragment):
        raise ValueError("The answer model must run on this computer.")
    opener = build_opener(ProxyHandler({}), NoRedirects())

    def call(system, prompt):
        body = {
            "model": name, "stream": False, "think": False, "keep_alive": "30m", "format": ANSWER_SCHEMA,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "options": {"temperature": 0.3, "seed": 7, "num_ctx": 4096, "num_predict": 220},
        }
        request = Request(endpoint.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=timeout) as response:
            return json.load(response)["message"]["content"]

    return call


# ------------------------------------------------------------------ the running lesson
def _secret_answers(host, player, subject):
    """The accepted answers to the question on screen now, so an answer can never give them away."""
    found = set()
    try:
        raw = player.next_turn()
        inner, _ = host._inner(raw)
        if not inner or inner.get("type") != "question":
            return found
        if subject == "math":
            target = player.revisions[player.revision_index] if player.revision_index < len(player.revisions) else player
            question = target.core.questions[inner["question_id"]]
            slot = next(s for s in question["delivery"]["response_slots"] if s["id"] == inner["slot_id"])
            values = [slot.get("expected"), *slot.get("accepted_alternatives", []),
                      question.get("worked_solution", {}).get("expected_by_slot", {}).get(inner["slot_id"])]
            options = slot.get("option_set", {}).get("options", [])
            values += [o.get("label") for o in options if o.get("canonical_response") in values]
        elif subject == "english":
            target = player._active_revision() or player
            rubric = target.items[target.active]["private_rubric"]
            if rubric["kind"] == "mode_specific":
                rubric = rubric["by_mode"][target.mode]
            values = [rubric.get("expected")]
        else:
            target = player._active_review() or player
            item = target.card["items"][target.state["stage"]]
            correct = item["rubric"].get("correct")
            values = [correct, *(choice["label"] for choice in item["choices"] if choice["id"] == correct)]
        for value in values:
            items = value if isinstance(value, list) else [value]
            found.update(str(v) for v in items if isinstance(v, (int, str)) and not isinstance(v, bool) and str(v).strip())
    except (KeyError, IndexError, TypeError, AttributeError, StopIteration, ValueError):
        pass
    return found


def prepare(host, request):
    """Read what the answer needs from the saved lesson. Quick: run it under the lesson lock."""
    question = request.get("question")
    if not isinstance(question, str) or not question.strip() or len(question) > 500:
        raise ValueError("Send a question of up to 500 characters.")
    turn = request.get("turn") if isinstance(request.get("turn"), dict) else {}
    lines = [line.get("caption") if isinstance(line, dict) else line for line in turn.get("lines", []) or []]
    control = turn.get("control") if isinstance(turn.get("control"), dict) else {}
    visual = turn.get("visual") if isinstance(turn.get("visual"), dict) else {}
    steps = visual.get("steps")
    view = {"kind": turn.get("kind"), "lines": [line for line in lines if isinstance(line, str)][:12],
            "prompt": control.get("prompt") or "", "steps": [step for step in steps if isinstance(step, str)][:12]
            if isinstance(steps, list) else [],
            "has_picture": bool(visual.get("images"))}
    concept_id = request["concept_id"]
    player = host._restore(concept_id, request["state"], request["session_id"], request["student_ref"])
    subject = host.subject_of(player.package)
    return {"question": question, "subject": subject, "concept": player.package["source_cards"]["concept"],
            "title": host.catalog.pairs[concept_id].get("title", ""), "turn": view,
            "conversation": clean_conversation(request.get("conversation", [])),
            "secret_answers": _secret_answers(host, player, subject)}


def clean_conversation(value):
    """Ephemeral, bounded follow-up context. It is never persisted or treated as a source fact."""
    if not isinstance(value, list) or len(value) > 3:
        raise ValueError("Send at most three conversation turns.")
    out = []
    for row in value:
        if not isinstance(row, dict) or any(not isinstance(row.get(k), str) for k in ("question", "answer")):
            raise ValueError("Invalid conversation context.")
        out.append({"question": row["question"][:500], "answer": row["answer"][:700]})
    return out


def answer_prepared(prepared, model=None):
    """The answer itself; may wait for the model, so run it outside the lesson lock."""
    out = answer_question(model=model, **prepared)
    # A controlled topic from the card, never the child's own words, for the parent summary.
    if out["kind"] not in {"dont_know", "grown_up", "conversation"}:
        words = set(content_words(prepared["question"]))
        matches = [term for term, _ in vocabulary(prepared["concept"]) if words & set(content_words(term))]
        out["topic"] = (max(matches, key=len) if matches else prepared["title"])[:160]
    return out


def answer_for(host, request, model=None):
    """``/runtime/question``: the backend sends the saved lesson state, the turn on screen and the question."""
    return answer_prepared(prepare(host, request), model)


def model_from_environment():
    """``EDAPTIVE_ANSWER_MODEL`` names an Ollama model; ``none`` answers from the cards only."""
    import os

    name = os.environ.get("EDAPTIVE_ANSWER_MODEL", "qwen3.5:9b-q4_K_M").strip()
    return None if name.lower() in ("", "none", "off") else ollama_model(name)
