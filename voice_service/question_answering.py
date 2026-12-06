"""Answer a child's question in the middle of a lesson, from that lesson's own cards.

The child presses "I have a question" (frontend lesson-interruption) and says or types it. This module:

1. Sorts the question with plain rules: say it again, what a word means, asking for the answer, something a
   grown-up should hear about, or an ordinary question.
2. Answers the clear cases straight from the card, with no model: the part again, the card's meaning of a word,
   a clue instead of the answer, or a fixed kind reply.
3. For an ordinary question, picks card lines that cover the topic, keeping place-value terms such as "ones".
   When the topic is outside the lesson, the teacher gently says she does not know.
4. Otherwise asks the local model to answer from those lines only, then checks the answer with code: it must name
   relevant card lines, cover the topic, bring in no new numbers, stay mostly in the lesson's words, be short and kind, and never give
   away the answer to the question the child is working on. A failed check or a model problem falls back to the
   closest card line, and failing that to "I don't know".

The question text is used only for this answer: it is never stored or logged.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .speech_prep import number_to_words

DONT_KNOW = "Hmm, I don't know that one. Let's get back to our lesson."
GROWN_UP = "That sounds important. Please tell a grown-up you trust about it."
NO_CLUE = "I can't tell you the answer, but you can do it. Look again and take your time."
CLUE = "I can't tell you the answer, but here is a clue. {hint}"
AGAIN = "Sure. Here it is again. {lines}"
AGAIN_EMPTY = "Sure. Press Hear this part again, and I will say it again."
FROM_CARD = "Here is what we learned. {fact}"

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
try good great together again first next learn learned answer question""".split())  # noqa: SIM905
UNKIND = {"silly", "stupid", "dumb", "obviously", "easy", "lazy", "bad"}
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")

GROWN_UP_CUES = re.compile(
    r"\b(?:hurt(?:s|ing)?|hit me|kill(?:s|ed|ing)?|die[ds]?|dying|blood|scared|afraid|bully(?:ing)?|bullied|"
    r"touch me|keep a secret|address(?:es)?|phone number|password(?:s)?|where do you live|sick)\b"
)
REPEAT_CUES = ("again", "repeat", "didn't hear", "did not hear", "didnt hear", "don't get", "dont get",
               "don't understand", "dont understand", "didn't understand", "didnt understand", "what did you say",
               "say that", "confused", "i'm lost", "im lost")
ANSWER_CUES = ("the answer", "is it ", "tell me", "what is it", "which one is it", "give me")
TOPIC_LEAD_IN = re.compile(
    r"^(?:(?:can|could) you tell me |i (?:do not|don't|dont|did not|didn't|didnt) (?:understand|get) )"
    r"(?=(?:how|why|what|when|where)\b)", re.IGNORECASE,
)
HOW_TO = re.compile(r"^how (?:do|can|should|to)\b", re.IGNORECASE)


# ------------------------------------------------------------------ words and numbers
def tokens(text):
    return re.findall(r"[a-z]+(?:'[a-z]+)?|\d+", text.lower())


def stem(word):
    if len(word) > 4 and word.endswith("ing"):
        word = word[:-3]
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
    for n, line in enumerate((concept.get("essential_math") or {}).get("statements_to_preserve", []) or []):
        add(f"key_{n + 1}", line)
    for n, line in enumerate(concept.get("recap", []) or []):
        add(f"recap_{n + 1}", line)
    return facts


def hints(concept):
    return [{"id": h.get("id", "hint"), "text": h["text"]} for h in concept.get("hints", []) or [] if _text(h.get("text"))]


def ranked(facts, question):
    wanted = set(content_words(question))
    scored = [(len(wanted & set(content_words(f["text"]))), f) for f in facts]
    # A fact that explains the idea is more useful than an objective with the same words.
    return sorted(scored, key=lambda row: (-row[0], row[1]["id"] in {"objective", "learning_target", "skill"}))


def question_topics(question, facts):
    """Return groups of terms the answer needs to cover. A tie allows either term in that group."""
    wanted = set(content_words(question))
    frequency = Counter(word for fact in facts for word in set(content_words(fact["text"])))
    if not wanted or wanted - frequency.keys():
        # A familiar word must not hide an uncovered subject or qualifier.
        return ()
    units = {stem(word) for word in tokens(question) if word in PLACE_VALUE_WORDS}
    if units:
        action = action_word(question)
        return tuple({word} for word in sorted(units | ({action} if action else set())))
    rarest = min(frequency[word] for word in wanted)
    return ({word for word in wanted if frequency[word] == rarest},)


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
    if GROWN_UP_CUES.search(text):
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


def check_answer(reply, facts, *, question, turn, secret_answers, topics=None):
    """Problems with a model reply, as short codes. An empty list means it may be shown."""
    answer = reply.get("answer") if isinstance(reply, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        return ["empty"]
    problems = []
    known = {f["id"]: f for f in facts}
    ids = reply.get("fact_ids")
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or i not in known for i in ids):
        problems.append("unknown_fact")
    used = [known[i]["text"] for i in ids if isinstance(i, str) and i in known] if isinstance(ids, list) else []
    topics = question_topics(question, facts) if topics is None else topics
    if not covers_topics(answer, topics) or (used and not covers_topics(" ".join(used), topics)):
        problems.append("off_question")
    heard = " ".join((turn or {}).get("lines", []) or [])
    allowed_numbers = numbers_in(" ".join(used) + " " + question + " " + heard)
    if numbers_in(answer) - allowed_numbers:
        problems.append("new_number")
    own = content_words(answer)
    lesson = set(content_words(" ".join(f["text"] for f in facts) + " " + question))
    if own and sum(w in lesson for w in own) / len(own) < SUPPORT:
        problems.append("unsupported")
    parts = sentences(answer)
    if "?" in answer:
        problems.append("asks_question")
    if (len(parts) > MAX_SENTENCES or len(answer.split()) > MAX_WORDS
            or any(len(p.split()) > MAX_SENTENCE_WORDS for p in parts)):
        problems.append("too_long")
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


def from_card(choices, question, turn, secret_answers, topics, need=1):
    prompt = (turn or {}).get("prompt", "")
    question_words = content_words(question)

    def safe(text):
        return "?" not in text and covers_topics(text, topics) and not leaks(text, secret_answers, prompt)

    if action := action_word(question):
        # Prefer a direct step ("Count ...") to remarks about the step ("Counting ... is slow").
        for score, fact in choices:
            if score < need:
                break
            for sentence in sentences(fact["text"]):
                if tokens(sentence)[:1] == [action] and safe(sentence):
                    return reply("answer", FROM_CARD.format(fact=sentence), "card")

    definition = len(set(question_words)) == 1 and re.match(r"what (?:is|are)\b", question, re.IGNORECASE)
    for score, fact in choices:
        if score < need:
            break
        text = first_sentences(fact["text"])
        parts = sentences(text)
        for candidate in (*parts, text) if definition else (text, *parts):
            if safe(candidate):
                return reply("answer", FROM_CARD.format(fact=candidate), "card")
    return None


def system_prompt(grade):
    return (f"You are a kind teacher talking to a Grade {grade} child during a lesson. Answer the child's question "
            "using only the lesson facts given. Use one to three short sentences and simple words. Speak to the "
            "child directly. Do not add facts, numbers or examples that are not in the lesson facts. If the child "
            "is answering a question, never say its answer. Answer exactly what the child asked. If a fact is "
            "about what the child asked, use it. Set answerable to false only when no fact is about it. Return only JSON: "
            '{"answerable": true or false, "answer": "...", "fact_ids": ["ids of the facts you used"]}')


def answer_question(question, *, subject, concept, title, turn, secret_answers=(), model=None):
    """One answer, always safe to show: ``{"kind", "text", "source"}``."""
    question = " ".join(str(question or "").replace("’", "'").split())[:MAX_QUESTION]
    question = TOPIC_LEAD_IN.sub("", question)
    secret_answers = set(secret_answers) if (turn or {}).get("kind") == "question" else set()
    if not question:
        return reply("dont_know", DONT_KNOW, "fixed")
    kind = classify(question, turn)
    if kind == "grown_up":
        return reply("grown_up", GROWN_UP, "fixed")
    if kind == "repeat":
        lines = first_sentences(" ".join((turn or {}).get("lines", []) or []))
        if lines and not leaks(lines, secret_answers, (turn or {}).get("prompt", "")):
            return reply("repeat", AGAIN.format(lines=lines), "card")
        return reply("repeat", AGAIN_EMPTY, "fixed")
    if kind == "answer_request":
        return clue(concept, turn, secret_answers)
    if kind == "meaning":
        asked = " " + question.lower() + " "
        for term, sentence in sorted(vocabulary(concept), key=lambda pair: -len(pair[0])):
            if re.search(r"(?<![a-z])" + re.escape(term.lower()) + r"s?(?![a-z])", asked):
                if leaks(sentence, secret_answers, (turn or {}).get("prompt", "")):
                    return clue(concept, turn, secret_answers)
                return reply("meaning", sentence + ("" if sentence.endswith(".") else "."), "card")

    facts = lesson_facts(subject, concept, turn)
    topics = question_topics(question, facts)
    choices = ranked([fact for fact in facts if covers_topics(fact["text"], topics)], question)
    if not choices:
        return reply("dont_know", DONT_KNOW, "fixed")
    if model is not None:
        shown = [fact for score, fact in choices[:MAX_FACTS]]
        prompt = json.dumps({
            "grade": concept.get("grade", 1), "lesson": title, "question": question,
            "child_is_answering_a_question": (turn or {}).get("kind") == "question", "facts": shown,
        })
        try:
            raw = model(system_prompt(concept.get("grade", 1)), prompt)
            out = json.loads(raw) if isinstance(raw, str) else None
        except (OSError, ValueError, TypeError, KeyError):
            out = None
        if isinstance(out, dict) and out.get("answerable") is False:
            # Not too rigid: a card line holding every word the child asked about is still said.
            return from_card(choices, question, turn, secret_answers, topics, len(set(content_words(question)))) or (
                reply("dont_know", DONT_KNOW, "fixed"))
        if isinstance(out, dict) and out.get("answerable") is True and not check_answer(
            out, shown, question=question, turn=turn, secret_answers=secret_answers, topics=topics,
        ):
            return reply("answer", " ".join(out["answer"].split()), "model")
    card = from_card(choices, question, turn, secret_answers, topics)
    if card:
        return card
    if secret_answers:
        return clue(concept, turn, secret_answers)
    return reply("dont_know", DONT_KNOW, "fixed")


# ------------------------------------------------------------------ the local model
class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def ollama_model(name, endpoint="http://127.0.0.1:11434", timeout=14.0):
    """A callable ``(system, prompt) -> str`` for a model served by Ollama on this computer."""
    origin = urlsplit(endpoint)
    if (origin.scheme != "http" or origin.hostname not in {"127.0.0.1", "localhost", "::1"}
            or origin.username is not None or origin.path not in {"", "/"} or origin.query or origin.fragment):
        raise ValueError("The answer model must run on this computer.")
    opener = build_opener(ProxyHandler({}), NoRedirects())

    def call(system, prompt):
        body = {
            "model": name, "stream": False, "think": False, "format": "json", "keep_alive": "10m",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "options": {"temperature": 0.2, "seed": 7, "num_ctx": 2048, "num_predict": 160},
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
    view = {"kind": turn.get("kind"), "lines": [line for line in lines if isinstance(line, str)][:12],
            "prompt": control.get("prompt") or ""}
    concept_id = request["concept_id"]
    player = host._restore(concept_id, request["state"], request["session_id"], request["student_ref"])
    subject = host.subject_of(player.package)
    return {"question": question, "subject": subject, "concept": player.package["source_cards"]["concept"],
            "title": host.catalog.pairs[concept_id].get("title", ""), "turn": view,
            "secret_answers": _secret_answers(host, player, subject)}


def answer_prepared(prepared, model=None):
    """The answer itself; may wait for the model, so run it outside the lesson lock."""
    return answer_question(model=model, **prepared)


def answer_for(host, request, model=None):
    """``/runtime/question``: the backend sends the saved lesson state, the turn on screen and the question."""
    return answer_prepared(prepare(host, request), model)


def model_from_environment():
    """``EDAPTIVE_ANSWER_MODEL`` names an Ollama model; ``none`` answers from the cards only."""
    import os

    name = os.environ.get("EDAPTIVE_ANSWER_MODEL", "qwen3.5:9b-q4_K_M").strip()
    return None if name.lower() in ("", "none", "off") else ollama_model(name)
