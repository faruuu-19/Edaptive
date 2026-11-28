#!/usr/bin/env python3
"""Convert CKSci unit zips into per-lesson JSON (text) plus text-free picture crops.

Per unit: find the zip -> extract -> pick the student PDF (SR / SB) -> read the table of contents ->
locate every lesson's pages (printed page numbers + chapter-opener badges, cross-checked) ->
per page: rebuild paragraphs, classify them, crop pictures -> verify the text against the PDF -> write.

  python build_lessons.py 3 3            one unit (grade 3, unit 3)
  python build_lessons.py --grade 3      every unit of a grade
  python build_lessons.py --all          every unit
  python build_lessons.py --all --check  dry run: parse + verify, write nothing but the report
  python build_lessons.py 3 3 --no-images

Output: science_output/grade{G}/unit{U}/lesson_NN/lesson_NN.json + page_PPP_imgK.png
        science_output/_report.json  (per-unit status, warnings, per-lesson counts)

Design rules (each exists because a real unit needed it):
  * Every layout decision is relative to the page size and to the body font size, never absolute.
  * Every structural fact has a primary source and a fallback; disagreements become warnings.
  * One bad page, lesson or unit never stops the run; it is recorded in the report instead.
  * Output is built in a temp folder and swapped in, so a failed run never destroys good output.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
import traceback
import zipfile
from collections import Counter
from pathlib import Path

import pymupdf

pymupdf.TOOLS.mupdf_display_errors(False)
try:
    pymupdf.TOOLS.mupdf_display_warnings(False)
except Exception:
    pass

ROOT = Path(r"C:\FYP\curriculum")
SRC = ROOT / "science"
EXTRACTED = ROOT / "science_extracted"
OUT = ROOT / "science_output"

RENDER_SCALE = 2.0
MAX_CROP_PIXELS = 3000  # longest side of a saved crop
MIN_PICTURE = 120  # pdf points; images whose longest side is smaller are badges/ornaments
HEADER_FRACTION = 0.2  # first page of a lesson: images ending above this share of the page height are banner art
VECTOR_MIN_PATHS = 300  # a page with this many vector paths and no covering picture has drawn artwork
VECTOR_MAX_PATH_FRACTION = 0.9  # a single path larger than this share of the page is a card/background fill
ROW_TOLERANCE = 15  # pt; blocks whose tops differ by less than this share a row
PAGE_NUMBER_BOTTOM = 0.86  # printed page numbers sit below this share of the page height ...
PAGE_NUMBER_TOP = 0.07  # ... or above this one
SECTION_STOPS = re.compile(
    r"^(glossary|index|appendix.*|image credits|illustration and photo credits|photo credits|credits|"
    r"acknowledg(e)?ments|about the (author|authors|illustrator|illustrators))$", re.I)
CREDITS_MARKERS = ("Series Editor-in-Chief", "Subject Matter Expert", "Creative Commons Licensing")

LIGATURES = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st"}
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200d\u2060\ufeff\u00ad]")
_HEAVY = re.compile(r"(?<!semi)(?<!demi)(bold|black|heavy)", re.I)
_LEADER = r"(?:\.[^\w.]{0,3}){3,}"
_TOC_ENTRY = re.compile(rf"(?P<title>.+?)\s*{_LEADER}\s*(?P<page>\d{{1,3}})(?=\s|$)")
_TOC_NO_LEADER = re.compile(r"(?i)\b(chapter|lesson)\s+(\d+)\s+(.+?)\s+(\d{1,3})(?=\s+(?:chapter|lesson)\b|\s*$)")
_CHAPTER_HEAD = re.compile(r"(?i)^(chapter|lesson)\s+(\d+)\s*[:.\-\u2013\u2014]?\s*(.*)$")


class UnitError(Exception):
    """A unit cannot be processed; the message says why."""


# --------------------------------------------------------------------------- text helpers

def clean(s: str) -> str:
    s = _CONTROL.sub("", s)
    for k, v in LIGATURES.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s: str) -> list[str]:
    for k, v in LIGATURES.items():
        s = s.replace(k, v)
    s = s.lower().replace("\u2019", "'").replace("\u2018", "'")
    return [t for t in re.findall(r"[^\W_]+(?:'[^\W_]+)*", s) if not t.isdigit() and t != "chapter"]


def norm_title(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def strip_title_prefix(text: str, title: str):
    """If `text` starts with `title` (ignoring case/punctuation/spacing) return the remainder, else None."""
    want = norm_title(title)
    if not want:
        return None
    acc = ""
    words = text.split()
    for i, w in enumerate(words):
        acc += norm_title(w)
        if acc == want:
            return " ".join(words[i + 1:])
        if not want.startswith(acc):
            return None
    return None


# --------------------------------------------------------------------------- zip / file discovery

def parse_zip_name(path: Path):
    m = re.search(r"G_?(\d+)_?U_?(\d+)", path.stem.replace("-", "_"), re.I)
    return (int(m.group(1)), int(m.group(2))) if m else None


def list_zips():
    """[(grade, unit, zip_path, notes)] for every zip under science/grade*/."""
    found = []
    for gdir in sorted(SRC.glob("grade*")):
        gm = re.search(r"(\d+)", gdir.name)
        if not gm:
            continue
        grade = int(gm.group(1))
        for z in sorted(gdir.glob("*.zip")):
            notes = []
            parsed = parse_zip_name(z)
            if not parsed:
                notes.append(f"cannot read grade/unit from file name {z.name}")
                continue
            if parsed[0] != grade:
                notes.append(f"zip name says grade {parsed[0]} but it is in {gdir.name}")
            found.append((grade, parsed[1], z, notes))
    return sorted(found, key=lambda t: (t[0], t[1]))


def extract(zip_path: Path, dest: Path, notes: list):
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            base = Path(info.filename).name
            if info.is_dir() or info.filename.startswith("__MACOSX") or base.startswith("._") or base == ".DS_Store":
                continue
            target = (dest / info.filename).resolve()
            if root not in target.parents:
                notes.append(f"skipped unsafe zip entry {info.filename!r}")
                continue
            if target.exists() and target.stat().st_size == info.file_size:
                continue
            z.extract(info, dest)
    for nested in list(dest.rglob("*.zip")):  # one level of zips inside zips
        extract(nested, nested.with_suffix(""), notes)


def _tag(stem: str, *tags: str) -> bool:
    return any(re.search(rf"(?:^|[^A-Za-z]){t}(?:[^A-Za-z]|$)", stem) for t in tags)


def _excluded(stem: str) -> bool:
    """Teacher guide, organizer, licence/terms files are never the student module."""
    return _tag(stem, "TG", "ORG") or bool(re.search(r"TG$", stem)) or bool(re.search(r"terms|licen[sc]e|CCL", stem, re.I))


def student_candidates(dest: Path):
    """Student-facing PDFs, best first: SR (reader) > SB (student book) > 'Student ...' > content-sniffed."""
    ranked = []
    for p in sorted(dest.rglob("*.pdf")):
        stem = p.stem
        if _excluded(stem):
            continue
        if _tag(stem, "SR"):
            ranked.append((0, p))
        elif _tag(stem, "SB"):
            ranked.append((1, p))
        elif re.search(r"student[\s_\-]*(reader|book)", stem, re.I):
            ranked.append((2, p))
    if not ranked:  # no tag in any name: sniff the content
        for p in sorted(dest.rglob("*.pdf")):
            if _excluded(p.stem):
                continue
            try:
                doc = pymupdf.open(p)
                head = " ".join(doc[i].get_text() for i in range(min(12, len(doc))))
                if re.search(r"table of contents", head, re.I) and len(re.findall(r"Chapter\s+\d+", head)) >= 3 \
                        and not re.search(r"teacher guide", head, re.I):
                    ranked.append((5, p))
            except Exception:
                continue
    ranked.sort(key=lambda t: (t[0], -t[1].stat().st_size))
    return [p for _, p in ranked]


# --------------------------------------------------------------------------- the book: cached per-page lines

def page_lines(page):
    out = []
    for bi, b in enumerate(page.get_text("dict")["blocks"]):
        if b["type"] != 0:
            continue
        for ln in b["lines"]:
            text = clean("".join(s["text"] for s in ln["spans"]))
            if not text:
                continue
            main = max(ln["spans"], key=lambda s: len(s["text"].strip()))
            dx, dy = ln.get("dir", (1.0, 0.0))
            out.append({"text": text, "bbox": list(ln["bbox"]), "font": main["font"], "size": round(main["size"], 1),
                        "block": bi, "block_lines": len(b["lines"]), "horizontal": abs(dy) < 0.3,
                        "heavy": bool(_HEAVY.search(main["font"]))})
    return out


class Book:
    def __init__(self, path: Path):
        doc = pymupdf.open(path)
        if doc.needs_pass and not doc.authenticate(""):
            raise UnitError(f"{path.name} is password protected")
        if doc.page_count == 0:
            raise UnitError(f"{path.name} has no pages")
        self.path, self.doc = path, doc
        self._lines: dict[int, list] = {}
        self._printed: dict[int, int | None] = {}
        self.page_errors: list[str] = []

    def __len__(self):
        return self.doc.page_count

    def size(self, i):
        r = self.doc[i].rect
        return r.width, r.height

    def lines(self, i):
        if i not in self._lines:
            try:
                self._lines[i] = page_lines(self.doc[i])
            except Exception as e:  # a corrupt page must not stop the unit
                self.page_errors.append(f"page {i + 1}: cannot read text ({e})")
                self._lines[i] = []
        return self._lines[i]

    def printed(self, i):
        if i not in self._printed:
            w, h = self.size(i)
            cands = []
            for ln in self.lines(i):
                m = re.fullmatch(r"(?:page\s+)?(\d{1,3})", ln["text"], re.I)
                if not m or not ln["horizontal"]:
                    continue
                x0, y0, x1, y1 = ln["bbox"]
                edge = min(x0, w - x1)
                if y0 > PAGE_NUMBER_BOTTOM * h:
                    cands.append((0, edge, int(m.group(1))))
                elif y1 < PAGE_NUMBER_TOP * h:
                    cands.append((1, edge, int(m.group(1))))
            self._printed[i] = min(cands)[2] if cands else None
        return self._printed[i]

    def numbered_pages(self):
        return [(i, n) for i in range(len(self)) if (n := self.printed(i)) is not None]

    def idx_of_printed(self, p):
        """pdf page index of printed page p: exact match, else extrapolated from the nearest numbered page."""
        pairs = self.numbered_pages()
        exact = [i for i, n in pairs if n == p]
        if len(exact) == 1:
            return exact[0], "printed"
        if exact:  # duplicates: take the one consistent with the usual offset
            off = Counter(i - n for i, n in pairs).most_common(1)[0][0]
            return min(exact, key=lambda i: abs(i - (p + off))), "printed"
        if not pairs:
            return None, "none"
        i, n = min(pairs, key=lambda t: abs(t[1] - p))
        return i + (p - n), "interpolated"


# --------------------------------------------------------------------------- table of contents / structure

def clean_toc_title(s: str) -> str:
    """Drop leader-dot debris glued to the end of a TOC title, keeping real closing punctuation (? ! ) quotes)."""
    return re.sub(r"[^\w?!)'\"’”]+$", "", clean(s))


def find_toc(book: Book):
    """(unit_title, chapters[(no, title, printed_page)], extras[(title, printed_page)], last_toc_page_index)."""
    for i in range(min(len(book), 20)):
        lines = book.lines(i)
        flat_idx = next((k for k, ln in enumerate(lines)
                         if re.fullmatch(r"(?i)table of contents|contents", ln["text"])), None)
        if flat_idx is None:
            continue
        unit_title = clean(" ".join(ln["text"] for ln in lines[:flat_idx]))
        parts = [ln["text"] for ln in lines[flat_idx + 1:]]
        last_toc = i
        for j in (i + 1, i + 2):  # a long TOC may continue on the next page
            if j < len(book) and len(_TOC_ENTRY.findall(" ".join(ln["text"] for ln in book.lines(j)))) >= 2:
                parts += [ln["text"] for ln in book.lines(j)]
                last_toc = j
        flat = clean(" ".join(parts))
        chapters, extras = [], []
        entries = [(m.group("title").strip(), int(m.group("page"))) for m in _TOC_ENTRY.finditer(flat)]
        if not any(_CHAPTER_HEAD.match(t) for t, _ in entries):  # TOC without leader dots
            entries = [(f"{m.group(1)} {m.group(2)} {m.group(3)}", int(m.group(4))) for m in _TOC_NO_LEADER.finditer(flat)]
        for title, page in entries:
            m = _CHAPTER_HEAD.match(title)
            if m:
                chapters.append((int(m.group(2)), clean_toc_title(m.group(3)), page))
            elif title:
                extras.append((clean_toc_title(title), page))
        if chapters:
            return unit_title, sorted(chapters), extras, last_toc
    return "", [], [], -1


def detect_openers(book: Book, after: int = -1):
    """{chapter number: pdf index} from 'CHAPTER' + number badges near the top of a page (first occurrence).

    Pages up to `after` (the table of contents) are skipped: its "Chapter N" entries look like badges.
    """
    out = {}
    for i in range(after + 1, len(book)):
        w, h = book.size(i)
        top = [ln for ln in book.lines(i) if ln["horizontal"] and ln["bbox"][1] < 0.25 * h]
        for word in top:
            m = re.fullmatch(r"(?i)chapter(?:\s+(\d{1,3}))?", word["text"])
            if not m:
                continue
            n = m.group(1)
            if n is None:
                cx = (word["bbox"][0] + word["bbox"][2]) / 2
                for d in top:
                    if re.fullmatch(r"\d{1,3}", d["text"]) and abs(cx - (d["bbox"][0] + d["bbox"][2]) / 2) <= 70 \
                            and -5 <= d["bbox"][1] - word["bbox"][1] <= 70:
                        n = d["text"]
                        break
            if n:
                out.setdefault(int(n), i)
    return out


def guess_title_from_page(book: Book, i: int, n: int):
    h = book.size(i)[1]
    cands = [ln for ln in book.lines(i) if ln["bbox"][1] < 0.4 * h and not re.fullmatch(r"(?i)chapter|\d+", ln["text"])]
    if not cands:
        return f"Chapter {n}"
    big = max(c["size"] for c in cands)
    return clean(" ".join(c["text"] for c in cands if c["size"] >= big - 0.5)) or f"Chapter {n}"


def resolve_chapters(book: Book, toc, openers, notes):
    """[(num, title, start_idx)] using printed pages and openers; disagreements are warnings."""
    chapters = []
    if toc:
        for num, title, printed in toc:
            est, how = book.idx_of_printed(printed)
            op = openers.get(num)
            idx = est
            if op is not None:
                if est is None or abs(op - est) <= 2:
                    idx = op
                else:
                    notes.append(f"chapter {num}: opener badge on page {op + 1} disagrees with TOC page {printed} "
                                 f"(page {est + 1}); using the TOC")
            if idx is None:
                raise UnitError(f"cannot place chapter {num} (printed page {printed}); no page numbers and no opener")
            if how == "interpolated" and op is None:
                notes.append(f"chapter {num}: start page {idx + 1} extrapolated (printed page {printed} not found)")
            chapters.append((num, title, idx))
    elif openers:
        notes.append("no table of contents found; chapters taken from opener badges, titles guessed from the pages")
        for num in sorted(openers):
            chapters.append((num, guess_title_from_page(book, openers[num], num), openers[num]))
    else:
        raise UnitError("no table of contents and no chapter openers found")
    nums = [c[0] for c in chapters]
    if len(set(nums)) != len(nums):
        notes.append("duplicate chapter numbers in the TOC; renumbered by order")
        chapters = [(k, t, i) for k, (_, t, i) in enumerate(chapters, 1)]
    elif nums != list(range(nums[0], nums[0] + len(nums))):
        notes.append(f"chapter numbers are not consecutive: {nums}")
    starts = [c[2] for c in chapters]
    if starts != sorted(starts) or len(set(starts)) != len(starts):
        raise UnitError(f"chapter start pages are not increasing: {[s + 1 for s in starts]}")
    if starts[-1] >= len(book) or starts[0] < 0:
        raise UnitError(f"chapter start pages fall outside the PDF: {[s + 1 for s in starts]}")
    return chapters


def find_last_page(book: Book, last_start: int, last_printed, extras, notes):
    """Last pdf index of the final chapter: stop before glossary/index/credits, else the last numbered page."""
    stops = []
    for title, page in extras:
        if last_printed is None or page > last_printed:
            idx, _ = book.idx_of_printed(page)
            if idx is not None and idx > last_start:
                stops.append(idx - 1)
    for i in range(last_start + 1, len(book)):
        w, h = book.size(i)
        head = [ln for ln in book.lines(i) if ln["bbox"][1] < 0.2 * h and ln["horizontal"]]
        if any(SECTION_STOPS.match(ln["text"]) for ln in head):
            stops.append(i - 1)
            break
        page_text = " ".join(ln["text"] for ln in book.lines(i))
        if any(m in page_text for m in CREDITS_MARKERS):
            stops.append(i - 1)
            break
    if stops:
        end = max(last_start, min(stops))
    else:
        numbered = [i for i, _ in book.numbered_pages() if i >= last_start]
        if numbered:
            end = max(numbered)
        else:
            notes.append("no page numbers after the last chapter start; ending at the last page")
            end = len(book) - 1
    while end > last_start and is_blank(book, end):  # blank pad pages before the credits
        end -= 1
    return end


def is_blank(book: Book, i: int) -> bool:
    page = book.doc[i]
    return not book.lines(i) and not page.get_image_info() and len(page.get_drawings()) < 30


# --------------------------------------------------------------------------- per-page text

def reading_order(items):
    """Top-to-bottom by row, left-to-right inside a row (stream order is column-major for picture grids)."""
    items = sorted(items, key=lambda b: b["bbox"][1])
    rows, row = [], []
    for b in items:
        if row and b["bbox"][1] - row[0]["bbox"][1] > ROW_TOLERANCE:
            rows.append(row)
            row = []
        row.append(b)
    if row:
        rows.append(row)
    return [b for r in rows for b in sorted(r, key=lambda b: b["bbox"][0])]


def order_items(items, page_width):
    """Reading order; true two-column body text (tightly stacked paragraphs per column) is read column by column."""
    if len(items) < 4:
        return reading_order(items)
    narrow = [b for b in items if (b["bbox"][2] - b["bbox"][0]) <= 0.55 * page_width]
    if len(narrow) != len(items):
        return reading_order(items)
    left = [b for b in items if (b["bbox"][0] + b["bbox"][2]) / 2 < page_width / 2]
    right = [b for b in items if b not in left]

    def stacked(col):
        col = sorted(col, key=lambda b: b["bbox"][1])
        return len(col) >= 2 and all(col[k + 1]["bbox"][1] - col[k]["bbox"][3] <= 2.5 * col[k]["size"] for k in range(len(col) - 1)) \
            and all(b["n_lines"] >= 3 for b in col)

    if stacked(left) and stacked(right):
        return sorted(left, key=lambda b: b["bbox"][1]) + sorted(right, key=lambda b: b["bbox"][1])
    return reading_order(items)


def group_lines(lines):
    """Rebuild paragraphs: same size, same left edge, the line sits directly below the previous one.

    A multi-line PDF block is already one paragraph (so tight paragraph spacing never merges two of them);
    books that put every line in its own block are regrouped by geometry.
    """
    lines = sorted(lines, key=lambda l: (l["bbox"][1], l["bbox"][0]))
    paras = []
    for ln in lines:
        best = None
        for p in paras:
            last = p["lines"][-1]
            if not (last["horizontal"] and ln["horizontal"]):
                continue
            if last["block"] != ln["block"] and (last["block_lines"] > 1 or ln["block_lines"] > 1):
                continue
            gap = ln["bbox"][1] - last["bbox"][3]
            if abs(p["size"] - ln["size"]) <= 0.6 and abs(ln["bbox"][0] - last["bbox"][0]) <= 4 \
                    and -2 <= gap <= 0.5 * ln["size"] and (best is None or gap < best[0]):
                best = (gap, p)
        if best:
            p = best[1]
            p["lines"].append(ln)
            p["bbox"] = [min(p["bbox"][0], ln["bbox"][0]), p["bbox"][1], max(p["bbox"][2], ln["bbox"][2]), ln["bbox"][3]]
        else:
            paras.append({"lines": [ln], "bbox": list(ln["bbox"]), "font": ln["font"], "size": ln["size"],
                          "heavy": ln["heavy"], "horizontal": ln["horizontal"]})
    for p in paras:
        p["text"] = clean(" ".join(l["text"] for l in p["lines"]))
        p["n_lines"] = len(p["lines"])
    return paras


def overlaps(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w > 0 and h > 0 and w * h > 0.5 * min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))


def find_boilerplate(book: Book, first, last):
    """Running headers/footers: header/footer-band lines (digits ignored) repeated on many lesson pages."""
    counts, n = Counter(), last - first + 1
    for i in range(first, last + 1):
        _, h = book.size(i)
        seen = set()
        for ln in book.lines(i):
            if ln["bbox"][1] > 0.93 * h or ln["bbox"][3] < 0.06 * h:
                key = re.sub(r"\d+", "#", ln["text"].lower())
                if key.strip("# ") and key not in seen:
                    seen.add(key)
                    counts[key] += 1
    threshold = max(4, int(0.3 * n))
    return {k for k, v in counts.items() if v >= threshold}


def body_font_size(book: Book, first, last):
    counts = Counter()
    for i in range(first, last + 1):
        for ln in book.lines(i):
            counts[ln["size"]] += len(ln["text"])
    return counts.most_common(1)[0][0] if counts else 12.0


def page_content(book: Book, idx, title, body, is_first_page, boiler):
    """(paragraphs, labels, subtitle, reference_tokens) for one page.

    paragraph type: "heading" (larger than body), "text" (body), "note" (sidebar/caption/bold-at-body-size).
    labels: short words sitting on a diagram or picture, and rotated text.
    reference_tokens: every visible word of the page (shadow duplicates removed) for the verification pass.
    """
    page = book.doc[idx]
    w, h = book.size(idx)
    lines = [ln for ln in book.lines(idx)
             if not ((ln["bbox"][1] > 0.93 * h or ln["bbox"][3] < 0.06 * h)
                     and re.sub(r"\d+", "#", ln["text"].lower()) in boiler)]
    main, notes, labels, subtitle, seen = [], [], [], None, []
    for p in group_lines(lines):
        text = p["text"]
        if not text:
            continue
        x0, y0, x1, y1 = p["bbox"]
        in_number_band = y0 > PAGE_NUMBER_BOTTOM * h or y1 < PAGE_NUMBER_TOP * h
        if text.isdigit() and (in_number_band or (is_first_page and y0 < 0.25 * h and p["size"] > body + 1)):
            continue  # page number or the big chapter-number badge
        if is_first_page and text.lower() == "chapter":
            continue
        if not p["horizontal"]:
            labels.append(text)
            continue
        if any(t == text and overlaps(b, p["bbox"]) for t, b in seen):  # text drawn twice (shadow effect)
            continue
        seen.append((text, p["bbox"]))
        big = p["size"] > body + 1
        if is_first_page and norm_title(text) == norm_title(title):
            continue
        if is_first_page and big:
            rest = strip_title_prefix(text, title)
            if rest is not None:
                if rest and norm_title(rest) != norm_title(title):
                    subtitle = rest
                continue
        short = len(text.split()) <= 2 and not re.search(r"[.?!]$", text)
        if big:
            kind = "heading"
        elif short and not p["heavy"] and p["size"] >= body - 1:
            labels.append(text)
            continue
        elif p["heavy"] or p["size"] < body - 1:
            kind = "note"
        else:
            kind = "text"
        item = {"text": text, "type": kind, "bbox": p["bbox"], "size": p["size"], "n_lines": p["n_lines"]}
        (notes if kind == "note" else main).append(item)
    ordered = order_items(main, w) + order_items(notes, w)

    boiler_boxes = [ln["bbox"] for ln in book.lines(idx) if ln not in lines]
    words, ref = [], Counter()
    try:
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            box = (x0, y0, x1, y1)
            if any(overlaps(box, b) for b in boiler_boxes):
                continue
            if any(word == t and overlaps(box, b) for t, b in words):
                continue
            words.append((word, box))
            ref.update(tokens(word))
    except Exception as e:
        book.page_errors.append(f"page {idx + 1}: cannot read words ({e})")
    return [{"text": p["text"], "type": p["type"]} for p in ordered], labels, subtitle, ref


# --------------------------------------------------------------------------- pictures

def merge_boxes(boxes):
    boxes = list(boxes)
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                inter = boxes[i] & boxes[j]
                smaller = min(boxes[i].get_area(), boxes[j].get_area())
                if not inter.is_empty and inter.get_area() > 0.5 * smaller:
                    boxes[i] |= boxes.pop(j)
                    merged = True
                    break
            if merged:
                break
    return boxes


def vector_art_box(page):
    """Illustrations drawn as vector paths: the area covered by the drawings (None if the page has little drawing)."""
    drawings = page.get_drawings()
    if len(drawings) < VECTOR_MIN_PATHS:
        return None
    page_area = page.rect.width * page.rect.height
    box = None
    for d in drawings:
        r = pymupdf.Rect(d["rect"]) & page.rect
        if r.is_empty or r.get_area() > VECTOR_MAX_PATH_FRACTION * page_area:
            continue
        box = r if box is None else box | r
    if box is None or min(box.width, box.height) < MIN_PICTURE:
        return None
    return box


def picture_boxes(page, is_first_page):
    h = page.rect.height
    boxes = []
    for im in page.get_image_info():
        r = pymupdf.Rect(im["bbox"]) & page.rect
        if r.is_empty or max(r.width, r.height) < MIN_PICTURE:
            continue
        if is_first_page and r.y1 < HEADER_FRACTION * h:  # chapter banner / number badge
            continue
        boxes.append(r)
    boxes = merge_boxes(boxes)
    vb = vector_art_box(page)
    if vb and not (is_first_page and vb.y1 < HEADER_FRACTION * h):
        covered = sum((vb & b).get_area() for b in boxes)
        if covered < 0.6 * vb.get_area():
            boxes = merge_boxes(boxes + [vb])
    return sorted(boxes, key=lambda r: (r.y0, r.x0))


def render_pictures(book: Book, idx, out_dir: Path, is_first_page):
    """Remove the page text (in memory), then save each picture region. Call after the page text has been read."""
    page = book.doc[idx]
    boxes = picture_boxes(page, is_first_page)
    if not boxes:
        return []
    printed = book.printed(idx)
    for b in page.get_text("blocks"):
        if b[6] == 0:
            page.add_redact_annot(pymupdf.Rect(b[:4]))
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    files = []
    for n, box in enumerate(boxes, 1):
        scale = min(RENDER_SCALE, MAX_CROP_PIXELS / max(box.width, box.height))
        name = f"page_{idx + 1:03d}_img{n}.png"
        page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=box, alpha=False).save(out_dir / name)
        files.append({"file": name, "pdf_page": idx + 1, "printed_page": printed,
                      "bbox": [round(v, 1) for v in box]})
    return files


# --------------------------------------------------------------------------- one unit

def build_lesson(book, num, title, first, last, body, boiler, unit_ctx, ldir, render):
    paragraphs, labels, images, subtitle = [], [], [], None
    ref, flags = Counter(), []
    for pi in range(first, last + 1):
        try:
            paras, page_labels, page_sub, page_ref = page_content(book, pi, title, body, pi == first, boiler)
            subtitle = subtitle or page_sub
            paragraphs.extend({"pdf_page": pi + 1, **p} for p in paras)
            labels.extend({"pdf_page": pi + 1, "text": t} for t in page_labels)
            ref.update(page_ref)
        except Exception as e:
            flags.append(f"page {pi + 1}: text extraction failed ({e})")
        if render:
            try:
                images.extend(render_pictures(book, pi, ldir, pi == first))
            except Exception as e:
                flags.append(f"page {pi + 1}: picture extraction failed ({e})")

    text = "\n\n".join(p["text"] for p in paragraphs)
    got = Counter(tokens(" ".join([text, " ".join(x["text"] for x in labels), title, subtitle or ""])))
    missing = {k: v for k, v in (ref - got).items()}
    title_tokens = Counter(tokens(title))
    extra = {k: v for k, v in (got - ref - title_tokens).items()}
    if missing:
        flags.append(f"words in the PDF but not in the JSON: {missing}")
    if extra:
        flags.append(f"words in the JSON but not in the PDF: {extra}")
    if "\ufffd" in text or re.search(r"[\ue000-\uf8ff]", text):
        flags.append("text contains undecodable characters")
    if not paragraphs:
        flags.append("no text (picture-only lesson?)")
    if render and not images:
        flags.append("no pictures found")
    if last - first + 1 > 24:
        flags.append(f"unusually long lesson ({last - first + 1} pages)")
    data = {
        "grade": unit_ctx["grade"], "unit": unit_ctx["unit"], "unit_title": unit_ctx["unit_title"],
        "lesson": num, "lesson_title": title, "lesson_subtitle": subtitle,
        "source_pdf": unit_ctx["pdf"], "pdf_pages": [first + 1, last + 1],
        "text": text, "paragraphs": paragraphs, "diagram_labels": labels, "images": images,
    }
    return data, flags


def unit_title_from_zip(zip_path: Path):
    m = re.search(r"U_?\d+[_\-\s]+(.*)$", zip_path.stem.replace("_Unit_Materials", ""), re.I)
    name = re.sub(r"_?W\d+$", "", m.group(1)) if m else zip_path.stem
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name.replace("-", " ").replace("_", " "))
    return clean(name)


def swap_in(tmp: Path, final: Path, notes: list):
    """Replace `final` with `tmp`; retry because Windows may briefly lock folders (Explorer, a shell cwd)."""
    for attempt in range(6):
        try:
            if final.exists():
                shutil.rmtree(final)
            tmp.rename(final)
            return True
        except OSError:
            time.sleep(0.5 * (attempt + 1))
    notes.append(f"could not replace {final} (folder in use?); the new output is in {tmp}")
    return False


def process_unit(grade, unit, zip_path, opts):
    t0 = time.time()
    rep = {"grade": grade, "unit": unit, "zip": zip_path.name, "status": "ok", "notes": [], "info": [], "lessons": []}
    notes, info = rep["notes"], rep["info"]
    tmp = None
    try:
        dest = EXTRACTED / f"grade{grade}" / f"unit{unit}"
        extract(zip_path, dest, notes)
        cands = student_candidates(dest)
        if not cands:
            raise UnitError("no student PDF (SR/SB) found in the zip")
        if len(cands) > 1:
            notes.append(f"several student PDFs {[c.name for c in cands]}; using {cands[0].name}")
        book = Book(cands[0])
        rep["pdf"], rep["pages"] = cands[0].name, len(book)

        unit_title, toc, extras = find_toc(book)
        if not toc:
            notes.append("table of contents not found")
        unit_title = unit_title if 0 < len(unit_title) <= 90 else unit_title_from_zip(zip_path)
        openers = detect_openers(book)
        chapters = resolve_chapters(book, toc, openers, notes)
        if toc and openers:
            extra_openers = sorted(set(openers) - {c[0] for c in chapters})
            if extra_openers:
                notes.append(f"chapter badges for {extra_openers} found but not in the TOC (not exported)")

        last_printed = toc[-1][2] if toc else None
        last = find_last_page(book, chapters[-1][2], last_printed, extras, notes)
        ranges = [(c[0], c[1], c[2], (chapters[k + 1][2] - 1) if k + 1 < len(chapters) else last)
                  for k, c in enumerate(chapters)]
        body = body_font_size(book, ranges[0][2], last)
        boiler = find_boilerplate(book, ranges[0][2], last)
        if boiler:
            info.append(f"ignoring repeated header/footer text: {sorted(boiler)}")
        if extras:
            info.append(f"TOC entries outside the chapters (not exported): {extras}")
        n_numbered = len(book.numbered_pages())
        offs = Counter(i - n for i, n in book.numbered_pages())
        if offs and offs.most_common(1)[0][1] < 0.8 * n_numbered:
            notes.append(f"printed page numbers are inconsistent with PDF page order: offsets {dict(offs)}")

        render = not opts.no_images
        out_unit = OUT / f"grade{grade}" / f"unit{unit}"
        tmp = OUT / f"grade{grade}" / f".unit{unit}.tmp"
        if tmp.exists():
            shutil.rmtree(tmp)
        ctx = {"grade": grade, "unit": unit, "unit_title": unit_title, "pdf": cands[0].name}
        for num, title, first, lastp in ranges:
            ldir = tmp / f"lesson_{num:02d}"
            if not opts.check:
                ldir.mkdir(parents=True, exist_ok=True)
            data, flags = build_lesson(book, num, title, first, lastp, body, boiler, ctx, ldir, render and not opts.check)
            if not opts.check:
                with open(ldir / f"lesson_{num:02d}.json", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            rep["lessons"].append({"lesson": num, "title": title, "pdf_pages": data["pdf_pages"],
                                   "paragraphs": len(data["paragraphs"]), "labels": len(data["diagram_labels"]),
                                   "images": len(data["images"]), "flags": flags})
        notes.extend(book.page_errors)
        if not opts.check:
            if not swap_in(tmp, out_unit, notes):
                rep["status"] = "warn"
        if any(l["flags"] for l in rep["lessons"]) or notes:
            rep["status"] = rep["status"] if rep["status"] != "ok" else "warn"
    except UnitError as e:
        rep["status"], rep["error"] = "error", str(e)
    except Exception as e:  # never let one unit stop the batch
        rep["status"], rep["error"] = "error", f"{type(e).__name__}: {e}"
        rep["traceback"] = traceback.format_exc(limit=6)
    finally:
        if tmp and tmp.exists() and rep["status"] == "error":
            shutil.rmtree(tmp, ignore_errors=True)
    rep["seconds"] = round(time.time() - t0, 1)
    return rep


# --------------------------------------------------------------------------- CLI

def print_unit(rep):
    head = f"G{rep['grade']}U{rep['unit']} [{rep['status'].upper()}] {rep.get('pdf', '')} ({rep['seconds']}s)"
    print(head)
    if rep["status"] == "error":
        print(f"    ERROR: {rep['error']}")
    for l in rep["lessons"]:
        flag = f"  !! {'; '.join(l['flags'])}" if l["flags"] else ""
        print(f"    lesson {l['lesson']:02d} {l['title'][:44]:44} pp {l['pdf_pages'][0]}-{l['pdf_pages'][1]} "
              f"{l['paragraphs']:3d} para {l['labels']:2d} lbl {l['images']:2d} img{flag}")
    for n in rep["notes"]:
        print(f"    WARNING: {n}")
    for n in rep.get("info", []):
        print(f"    info: {n}")
    sys.stdout.flush()


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("grade", nargs="?", type=int)
    ap.add_argument("unit", nargs="?", type=int)
    ap.add_argument("--grade", dest="grade_opt", type=int, help="process every unit of this grade")
    ap.add_argument("--all", action="store_true", help="process every unit")
    ap.add_argument("--check", action="store_true", help="dry run: parse and verify, write only the report")
    ap.add_argument("--no-images", action="store_true", help="write JSON only")
    opts = ap.parse_args(argv)

    grade = opts.grade_opt if opts.grade_opt is not None else opts.grade
    if not opts.all and grade is None:
        ap.error("give <grade> <unit>, --grade N, or --all")
    todo = [z for z in list_zips() if opts.all or (z[0] == grade and (opts.unit is None or z[1] == opts.unit))]
    if not todo:
        print("no matching zips")
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    report_path = OUT / "_report.json"
    report = {}
    if report_path.exists():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except Exception:
            report = {}
    failures = 0
    for g, u, z, zip_notes in todo:
        rep = process_unit(g, u, z, opts)
        rep["notes"] = zip_notes + rep["notes"]
        print_unit(rep)
        report[f"g{g}u{u}"] = rep
        failures += rep["status"] == "error"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(1 for g, u, *_ in todo if report[f"g{g}u{u}"]["status"] == "ok")
    warn = sum(1 for g, u, *_ in todo if report[f"g{g}u{u}"]["status"] == "warn")
    print(f"\n{len(todo)} unit(s): {ok} ok, {warn} with warnings, {failures} failed. Report: {report_path}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
