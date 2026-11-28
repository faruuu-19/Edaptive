#!/usr/bin/env python3
"""Convert science student modules to page-wise lesson JSON with preserved source assets.

Per unit: find the zip -> extract -> pick the student PDF (SR / SB) -> read the table of contents ->
locate every lesson's pages (printed page numbers + chapter-opener badges, cross-checked) ->
per page: retain source text and coordinates, preserve raster bytes and source composition -> write.

  python build_lessons.py 3 3            one unit (grade 3, unit 3)
  python build_lessons.py --grade 3      every unit of a grade
  python build_lessons.py --all          every unit
  python build_lessons.py --all --check  dry run: parse + verify, write nothing but the report
  python build_lessons.py 3 3 --no-images

Output: science_output/grade{G}/unit{U}/lesson_NN/lesson_NN.json + page_PPP_imgK.png
        science_output/_report.json  (per-unit status, warnings, per-lesson counts)

Design rules (each exists because a real unit needed it):
  * Geometry and fonts guide semantic classification; original source data is retained separately.
  * Every structural fact has a primary source and a fallback; disagreements become warnings.
  * One bad page, lesson or unit never stops the run; it is recorded in the report instead.
  * Output is staged and swapped by rename; the previous generation is retained.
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
import hashlib
import uuid
import os
import zlib
import math
from PIL import Image
from collections import Counter
from pathlib import Path

import pymupdf
from text_cleanup import CleanupPolicy, VERSION as CLEANUP_VERSION, SECTION as NONLESSON_SECTION, credits_page, section_intervals, reference_section_page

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
CREDITS_MARKERS = ("Series Editor-in-Chief", "Subject Matter Expert", "Creative Commons Licensing", "Editorial Director")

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


def extract(zip_path: Path, dest: Path, notes: list, depth=0):
    if depth > 8:
        raise UnitError("nested zip depth exceeds 8; review archive structure")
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
                crc = 0
                with target.open("rb") as previous:
                    for chunk in iter(lambda: previous.read(1024 * 1024), b""):
                        crc = zlib.crc32(chunk, crc)
                if crc == info.CRC:
                    continue
            z.extract(info, dest)
    for nested in list(dest.rglob("*.zip")):  # one level of zips inside zips
        extract(nested, nested.with_suffix(""), notes, depth + 1)


def _tag(stem: str, *tags: str) -> bool:
    return any(re.search(rf"(?:^|[^A-Za-z]){t}(?:[^A-Za-z]|$)", stem, re.I) for t in tags)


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
    for bi, b in enumerate(page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]):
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
        self.image_cache = {}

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
                if est is None or how == "interpolated" or op == est:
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
        if not NONLESSON_SECTION.fullmatch(title.strip()):
            continue
        if last_printed is None or page > last_printed:
            idx, _ = book.idx_of_printed(page)
            if idx is not None and idx > last_start:
                stops.append(idx - 1)
    for i in range(last_start + 1, len(book)):
        w, h = book.size(i)
        head = [ln for ln in book.lines(i) if ln["bbox"][1] < 0.2 * h and ln["horizontal"]]
        if credits_page(book.lines(i), h) or reference_section_page(book.lines(i), h):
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
    if book.lines(i) or page.get_image_info():
        return False
    # PDFs may draw dozens of invisible crop/production marks on an empty page.
    pix = page.get_pixmap(matrix=pymupdf.Matrix(0.15, 0.15), colorspace=pymupdf.csGRAY)
    return sum(v < 245 for v in pix.samples) <= max(2, len(pix.samples) * 0.0002)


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
    unique = []
    for ln in lines:
        if not any(ln["text"] == p["text"] and overlaps(ln["bbox"], p["bbox"]) for p in unique):
            unique.append(ln)
    lines = sorted(unique, key=lambda l: (l["bbox"][1], l["bbox"][0]))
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
                    and -2 <= gap <= 0.65 * ln["size"] and (best is None or gap < best[0]):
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


def page_content(book: Book, idx, title, body, is_first_page, boiler, cleanup_policy=None):
    """(paragraphs, labels, subtitle, reference_tokens) for one page.

    paragraph type: "heading" (larger than body), "text" (body), "note" (sidebar/caption/bold-at-body-size).
    labels: short words sitting on a diagram or picture, and rotated text.
    reference_tokens: every visible word of the page (shadow duplicates removed) for the verification pass.
    """
    page = book.doc[idx]
    w, h = book.size(idx)
    lines = cleanup_policy.filter_lines(idx)[0] if cleanup_policy else [ln for ln in book.lines(idx)
             if not ((ln["bbox"][1] > 0.93 * h or ln["bbox"][3] < 0.06 * h)
                     and re.sub(r"\d+", "#", ln["text"].lower()) in boiler)]
    main, notes, labels, subtitle, seen = [], [], [], None, []
    for p in group_lines(lines):
        text = p["text"]
        if not text:
            continue
        x0, y0, x1, y1 = p["bbox"]
        in_number_band = y0 > PAGE_NUMBER_BOTTOM * h or y1 < PAGE_NUMBER_TOP * h
        if not cleanup_policy and text.isdigit() and (in_number_band or (is_first_page and y0 < 0.25 * h and p["size"] > body + 1)):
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
    return [{"text": p["text"], "type": p["type"], "bbox": p["bbox"]} for p in ordered], labels, subtitle, ref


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
    if len(drawings) < 10:
        return None
    frame = page.rect * page.derotation_matrix
    page_area = frame.width * frame.height
    box = None
    for d in drawings:
        r = pymupdf.Rect(d["rect"]) & frame
        if r.is_empty or r.get_area() > VECTOR_MAX_PATH_FRACTION * page_area:
            continue
        box = r if box is None else box | r
    if box is None or min(box.width, box.height) < 0.08 * min(page.rect.width, page.rect.height):
        return None
    return box


def picture_boxes(page, is_first_page):
    frame = page.rect * page.derotation_matrix
    h = frame.height
    boxes = []
    for im in page.get_image_info():
        r = pymupdf.Rect(im["bbox"]) & frame
        if r.is_empty or r.get_area() < page.rect.get_area() * 0.001:
            continue
        if r.y0 > 0.88 * h and max(r.width, r.height) < 0.18 * min(page.rect.width, h):
            continue
        boxes.append(r)
    boxes = merge_boxes(boxes)
    vb = vector_art_box(page)
    if vb:
        covered = sum((vb & b).get_area() for b in boxes)
        if covered < 0.6 * vb.get_area() and len(page.get_drawings()) >= VECTOR_MIN_PATHS:
            boxes = merge_boxes(boxes + [vb])
        elif not boxes:
            boxes = [vb]
    boxes = [r * page.rotation_matrix for r in boxes]
    return sorted(boxes, key=lambda r: (r.y0, r.x0))


def digest_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def render_pictures(book: Book, idx, out_dir: Path, is_first_page):
    """Preserve source objects and render source regions without deleting labels or artwork.

    Embedded originals are archival assets, not assumed to be standalone illustrations:
    a PDF can clip, recolor, rotate or cover them. The page render is authoritative.
    """
    page = book.doc[idx]
    files = []
    originals = {}
    placements = page.get_image_info(xrefs=True)
    used = {im["xref"] for im in placements if im.get("xref")}
    # Preserve every raster resource, including masks and small components.
    for resource in page.get_images(full=True):
        xref, smask = resource[:2]
        if xref not in used:
            continue
        if xref in originals:
            continue
        raw = book.image_cache.get(xref)
        if raw is None:
            raw = book.doc.extract_image(xref)
            book.image_cache[xref] = raw
        name = f"page_{idx + 1:03d}_object_{xref}.{raw['ext']}"
        (out_dir / name).write_bytes(raw["image"])
        asset = {"file": name, "xref": xref, "width": raw["width"], "height": raw["height"],
                 "sha256": digest_file(out_dir / name), "method": "pdf_image_extraction"}
        asset["placements"] = [list(im["bbox"]) for im in placements if im.get("xref") == xref]
        if smask:
            mask = book.image_cache.get(smask)
            if mask is None:
                mask = book.doc.extract_image(smask)
                book.image_cache[smask] = mask
            maskname = f"page_{idx + 1:03d}_mask_{smask}.{mask['ext']}"
            (out_dir / maskname).write_bytes(mask["image"])
            asset["mask_file"] = maskname
            pix = pymupdf.Pixmap(book.doc, xref)
            mpix = pymupdf.Pixmap(book.doc, smask)
            if pix.alpha:
                pix = pymupdf.Pixmap(pix, 0)
            if pix.colorspace and pix.colorspace.n > 3:
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            composed = pymupdf.Pixmap(pix, mpix)
            composed_name = f"page_{idx + 1:03d}_object_{xref}_rgba.png"
            composed.save(out_dir / composed_name)
            asset["rgba_file"] = composed_name
        originals[xref] = asset
    # Crop pixels from one fresh full-page render. Rendering clips separately can
    # select different interpolation/cache paths and shift colours or edge pixels.
    ref_name = f"page_{idx + 1:03d}_reference.png"
    scale = min(RENDER_SCALE, MAX_CROP_PIXELS / max(page.rect.width, page.rect.height))
    with pymupdf.open(book.path) as fresh:
        pix = fresh[idx].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    pix.save(out_dir / ref_name)
    canvas = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    for n, box in enumerate(picture_boxes(page, is_first_page), 1):
        name = f"page_{idx + 1:03d}_img{n}.png"
        pixel_box = [max(0, math.floor(box.x0 * scale)), max(0, math.floor(box.y0 * scale)),
                     min(pix.width, math.ceil(box.x1 * scale)), min(pix.height, math.ceil(box.y1 * scale))]
        if pixel_box[2] <= pixel_box[0] or pixel_box[3] <= pixel_box[1]:
            continue
        canvas.crop(pixel_box).save(out_dir / name)
        included = [dict(ln) for ln in book.lines(idx)
                    if (pymupdf.Rect(ln["bbox"]) * page.rotation_matrix).intersects(box)]
        files.append({"file": name, "pdf_page": idx + 1, "printed_page": book.printed(idx),
                      "bbox": list(box), "pixel_bbox": pixel_box, "reference_image": ref_name,
                      "method": "source_reference_crop", "coordinate_system": "rotated_page_points",
                      "contains_text": bool(included), "text_in_region": [x["text"] for x in included],
                      "sha256": digest_file(out_dir / name)})
    return files, list(originals.values())


# --------------------------------------------------------------------------- one unit

_OCR_ENGINE = None

def ocr_page(page):
    """Local OCR candidates with source coordinates and confidence; never a silent correction."""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError:
            # Use only the explicitly bundled environment adjacent to this script.
            site = Path(__file__).resolve().parent / "ocr_env" / "Lib" / "site-packages"
            if site.is_dir():
                sys.path.insert(0, str(site))
            from rapidocr_onnxruntime import RapidOCR
        _OCR_ENGINE = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1, det_limit_side_len=1600)
    scale = min(3.0, 2400 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    result, _ = _OCR_ENGINE(pix.tobytes("png"))
    lines = []
    for polygon, text, score in result or []:
        xs, ys = [float(p[0])/scale for p in polygon], [float(p[1])/scale for p in polygon]
        lines.append({"text": text, "confidence": float(score), "bbox": [min(xs), min(ys), max(xs), max(ys)],
                      "method": "rapidocr", "coordinate_system": "rotated_page_points"})
    return lines


def enrich_ocr(record, page, native_lines):
    ocr_lines = ocr_page(page)
    record["ocr_lines"] = ocr_lines
    record["ocr_text"] = "\n".join(x["text"] for x in ocr_lines)
    native = []
    for x in native_lines:
        candidate = {"text": x["text"], "bbox": list(pymupdf.Rect(x["bbox"]) * page.rotation_matrix)}
        if not any(candidate["text"] == n["text"] and overlaps(candidate["bbox"], n["bbox"]) for n in native):
            native.append(candidate)
    additions = [x for x in ocr_lines if x["confidence"] >= 0.9 and not any(overlaps(x["bbox"], n["bbox"]) for n in native)]
    record["ocr_additions"] = additions
    record["ocr_low_confidence"] = [x for x in ocr_lines if x["confidence"] < 0.9]
    record["transcribed_text"] = "\n".join(x["text"] for x in reading_order(native + additions))
    record["warnings"].append(f"OCR supplied {len(additions)} additional lines; visually review spelling, punctuation and reading order")


def make_cleanup_policy(book, indices, body, first_titles, graphics=None):
    if graphics is None:
        graphics={i:[list(im["bbox"]) for im in book.doc[i].get_image_info()] for i in indices}
    pages=[]
    for i in indices:
        frame=book.doc[i].rect*book.doc[i].derotation_matrix
        pages.append({"index":i,"width":frame.width,"height":frame.height,"lines":book.lines(i),"figures":graphics.get(i,[])})
    return CleanupPolicy(pages,body,first_titles)


def apply_text_cleanup(book, idx, record, title, body, is_first, policy):
    kept,removed=policy.filter_lines(idx)
    groups=order_items(group_lines(kept),book.size(idx)[0])
    record.setdefault("position_sorted_text",book.doc[idx].get_text(sort=True))
    record["cleaned_text_blocks"]=kept
    record["clean_text"]="\n\n".join(p["text"] for p in groups)
    record["text"]=record["clean_text"]
    record["text_representation"]="general margin filtering and paragraph grouping; source_text is untouched"
    paras,labels,subtitle,_=page_content(book,idx,title,body,is_first,set(),policy)
    record["paragraphs"],record["diagram_labels"]=paras,labels
    if "ocr_lines" in record:
        derotate=lambda box:list(pymupdf.Rect(box)*book.doc[idx].derotation_matrix)
        clean_ocr,ocr_removed=policy.filter_ocr(idx,record["ocr_lines"],derotate)
        record["cleaned_ocr_lines"]=clean_ocr
        record["clean_ocr_text"]="\n".join(p["text"] for p in clean_ocr)
        additions,additional_removed=policy.filter_ocr(idx,record.get("ocr_additions",[]),derotate)
        record["cleaned_ocr_additions"]=additions
        record.setdefault("unfiltered_transcribed_text",record.get("transcribed_text",""))
        content=[{"text":p["text"],"bbox":p["bbox"]} for p in groups]
        content.extend({"text":p["text"],"bbox":derotate(p["bbox"])} for p in additions)
        record["transcribed_text"]="\n\n".join(p["text"] for p in reading_order(content))
        removed.extend(ocr_removed)
    record["text_cleanup"]={"version":CLEANUP_VERSION,"removed":removed,"counts":dict(Counter(p["reason"] for p in removed))}
    return subtitle


def build_lesson(book, num, title, first, last, body, boiler, unit_ctx, ldir, render):
    paragraphs, labels, images, subtitle, pages = [], [], [], None, []
    flags = []
    excluded_pages = []
    for pi in range(first, last + 1):
        if pi in unit_ctx.get("excluded_indices", set()):
            excluded_pages.append({"pdf_page":pi+1,"source_page_index":pi,"source_text":book.doc[pi].get_text(),"source_page_pdf":unit_ctx.get("archive_pdf",str(book.path)),"reason":"nonlesson_section"})
            continue
        page = book.doc[pi]
        record = {"pdf_page": pi + 1, "printed_page": book.printed(pi),
                  "width": page.rect.width, "height": page.rect.height, "rotation": page.rotation,
                  "text": page.get_text(sort=True), "source_text": page.get_text(),
                  "text_blocks": book.lines(pi), "paragraphs": [], "diagram_labels": [],
                  "images": [], "embedded_assets": [], "warnings": []}
        try:
            paras, page_labels, page_sub, page_ref = page_content(book, pi, title, body, pi == first, boiler, unit_ctx.get("cleanup_policy"))
            subtitle = subtitle or page_sub
            record["paragraphs"] = paras
            record["diagram_labels"] = page_labels
            paragraphs.extend({"pdf_page": pi + 1, **p} for p in paras)
            labels.extend({"pdf_page": pi + 1, "text": t} for t in page_labels)
            # Page source text and all spans remain even if semantic classification fails.
            if chr(0xfffd) in record["source_text"] or re.search(r"[\ue000-\uf8ff]", record["source_text"]):
                record["warnings"].append("undecodable_source_text: visual transcription review required")
            if len(tokens(record["source_text"])) < 4:
                record["warnings"].append("sparse_text: inspect reference; may be photo-only, outlined text or scan")

        except Exception as e:
            record["warnings"].append(f"semantic extraction failed: {e}")
        if unit_ctx.get("ocr") and (unit_ctx.get("ocr_all") or len(tokens(record["source_text"])) < 40):
            try:
                enrich_ocr(record, page, book.lines(pi))
            except Exception as e:
                record["warnings"].append(f"OCR unavailable or failed: {e}")
        if render:
            try:
                refname = f"page_{pi + 1:03d}_reference.png"
                record["images"], record["embedded_assets"] = render_pictures(book, pi, ldir, pi == first)
                record["reference_image"] = refname
                record["reference_scale"] = min(RENDER_SCALE, MAX_CROP_PIXELS / max(page.rect.width, page.rect.height))
                record["reference_sha256"] = digest_file(ldir / refname)
                images.extend(record["images"])
                # Document-level OutputIntents / optional-content state can affect colours.
                # Preserve the original document bytes, not a reconstructed single-page PDF.
                pdfname = unit_ctx.get("archive_pdf", "source_student.pdf")
                if not (ldir / pdfname).exists():
                    shutil.copyfile(book.path, ldir / pdfname)
                record["source_page_pdf"] = pdfname
                record["source_page_index"] = pi
            except Exception as e:
                raise UnitError(f"page {pi + 1}: asset preservation failed ({e}); previous output kept") from e
        else:
            record["assets_checked"] = False
        if unit_ctx.get("cleanup_policy"):
            apply_text_cleanup(book,pi,record,title,body,pi==first,unit_ctx["cleanup_policy"])
        flags.extend(f"page {pi + 1}: {w}" for w in record["warnings"])
        pages.append(record)
    data = {"schema_version": "2.0", "grade": unit_ctx["grade"], "unit": unit_ctx["unit"],
            "unit_title": unit_ctx["unit_title"], "lesson": num, "lesson_title": title,
            "lesson_subtitle": subtitle, "source_pdf": unit_ctx["pdf"],
            "source_sha256": unit_ctx["sha256"], "pdf_pages": [first + 1, last + 1],
            "pages": pages, "text": "\n\n".join(p["text"] for p in pages),
            "paragraphs": paragraphs, "diagram_labels": labels, "images": images,
            "review_required": bool(flags), "warnings": flags}
    if excluded_pages:
        data["excluded_pages"] = excluded_pages
    data["text_cleanup_version"] = CLEANUP_VERSION
    data["text_cleanup"] = {"version":CLEANUP_VERSION,"removed":[{"pdf_page":p["pdf_page"],**r} for p in pages for r in p.get("text_cleanup",{}).get("removed",[])]}
    return data, flags


def unit_title_from_zip(zip_path: Path):
    m = re.search(r"U_?\d+[_\-\s]+(.*)$", zip_path.stem.replace("_Unit_Materials", ""), re.I)
    name = re.sub(r"_?W\d+$", "", m.group(1)) if m else zip_path.stem
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name.replace("-", " ").replace("_", " "))
    return clean(name)


def swap_in(tmp: Path, final: Path, notes: list):
    """Keep the previous output intact until the staged replacement is ready."""
    parent = final.parent.resolve()
    if tmp.resolve().parent != parent or final.resolve().parent != parent:
        raise UnitError("output replacement is outside its unit parent")
    backup = parent / (final.name + ".previous." + uuid.uuid4().hex)
    moved = False
    try:
        if final.exists():
            final.rename(backup)
            moved = True
        tmp.rename(final)
        # Preserve the previous generation for recovery; never recursively delete it here.
        if moved:
            notes.append(f"previous output retained at {backup}")
        return True
    except OSError:
        if moved and not final.exists():
            backup.rename(final)
    notes.append(f"could not replace {final} (folder in use?); the new output is in {tmp}")
    return False


def process_unit(grade, unit, zip_path, opts):
    t0 = time.time()
    rep = {"grade": grade, "unit": unit, "zip": zip_path.name, "status": "ok", "notes": [], "info": [], "lessons": []}
    notes, info = rep["notes"], rep["info"]
    tmp = None
    try:
        rep["zip_sha256"] = digest_file(zip_path)
        rep["text_cleanup_version"] = CLEANUP_VERSION
        dest = EXTRACTED / f"grade{grade}" / f"unit{unit}"
        if getattr(opts, "pdf", None):
            cands = [opts.pdf.resolve()]
        else:
            extract(zip_path, dest, notes)
            cands = student_candidates(dest)
        if not cands:
            raise UnitError("no student PDF (SR/SB) found in the zip")
        if len(cands) > 1:
            same_kind = [p for p in cands if _tag(p.stem, "SR") == _tag(cands[0].stem, "SR")]
            if len({digest_file(p) for p in same_kind}) > 1:
                raise UnitError("ambiguous student PDFs; use --pdf to select the reviewed student module")
            notes.append(f"several student PDFs {[c.name for c in cands]}; using {cands[0].name}")
        book = Book(cands[0])
        rep["pdf"], rep["pages"] = cands[0].name, len(book)

        unit_title, toc, extras, last_toc = find_toc(book)
        if not toc:
            notes.append("table of contents not found")
        unit_title = unit_title if 0 < len(unit_title) <= 90 else unit_title_from_zip(zip_path)
        openers = detect_openers(book, last_toc)
        chapters = [] if getattr(opts, "ranges", None) else resolve_chapters(book, toc, openers, notes)
        if getattr(opts, "ranges", None):
            custom = json.loads(opts.ranges.read_text(encoding="utf-8"))
            if not isinstance(custom, list) or not custom:
                raise UnitError("manual lesson boundaries must be a nonempty list")
            chapters = [(int(x["lesson"]), x["title"], int(x["start_pdf_page"]) - 1) for x in custom]
            if any(x[2] < 0 or x[2] >= len(book) for x in chapters):
                raise UnitError("manual lesson boundary is outside the PDF")
            if [x[2] for x in chapters] != sorted(set(x[2] for x in chapters)):
                raise UnitError("manual lesson boundaries must be unique and increasing")
        if toc and openers:
            extra_openers = sorted(set(openers) - {c[0] for c in chapters})
            if extra_openers:
                notes.append(f"chapter badges for {extra_openers} found but not in the TOC (not exported)")

        last_printed = toc[-1][2] if toc else None
        last = find_last_page(book, chapters[-1][2], last_printed, extras, notes)
        if getattr(opts, "ranges", None) and custom[-1].get("end_pdf_page"):
            last = int(custom[-1]["end_pdf_page"]) - 1
            if not chapters[-1][2] <= last < len(book):
                raise UnitError("manual final page is outside the PDF")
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
        tmp = OUT / f"grade{grade}" / f".unit{unit}.{uuid.uuid4().hex}.tmp"
        excluded_sections = section_intervals(book,toc,extras,chapters)
        rep["excluded_sections"] = excluded_sections
        excluded_indices = {i for section in excluded_sections for i in range(section["start_index"],section["end_index"]+1)}
        cleanup_policy = make_cleanup_policy(book, [i for i in range(ranges[0][2],last+1) if i not in excluded_indices],body,{c[2]:c[1] for c in chapters})
        ctx = {"cleanup_policy":cleanup_policy,"excluded_indices":excluded_indices,"grade": grade, "unit": unit, "unit_title": unit_title, "pdf": cands[0].name, "sha256": digest_file(cands[0]), "ocr": not opts.check and not getattr(opts, "no_ocr", False), "ocr_all": getattr(opts, "ocr_all", False)}
        if not opts.check and render:
            tmp.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cands[0], tmp / "source_student.pdf")
            ctx["archive_pdf"] = "../source_student.pdf"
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
        book.doc.close()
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
            rep["staged_output"] = str(tmp)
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
    ap.add_argument("--root", type=Path, default=ROOT, help="curriculum root containing science/")
    ap.add_argument("--output", type=Path, help="separate output directory")
    ap.add_argument("--ocr", action="store_true", help="enable the default sparse-page OCR")
    ap.add_argument("--no-ocr", action="store_true", help="disable OCR; flag sparse pages for review")
    ap.add_argument("--ocr-all", action="store_true", help="OCR every page to find text embedded inside pictures")
    ap.add_argument("--pdf", type=Path, help="process a standalone student PDF; supply grade and unit")
    ap.add_argument("--ranges", type=Path, help="reviewed lesson starts in a JSON list")
    ap.add_argument("--all", action="store_true", help="process every unit")
    ap.add_argument("--check", action="store_true", help="dry run: parse and verify, write only the report")
    ap.add_argument("--no-images", action="store_true", help="write JSON only")
    opts = ap.parse_args(argv)

    global SRC, EXTRACTED, OUT
    SRC, EXTRACTED = opts.root / "science", opts.root / "science_extracted"
    OUT = opts.output or opts.root / "science_output"
    grade = opts.grade_opt if opts.grade_opt is not None else opts.grade
    if not opts.all and grade is None:
        ap.error("give <grade> <unit>, --grade N, or --all")
    if opts.pdf:
        if grade is None or opts.unit is None or not opts.pdf.is_file():
            ap.error("--pdf needs a readable PDF, grade and unit")
        todo = [(grade, opts.unit, opts.pdf, [])]
    else:
        todo = [z for z in list_zips() if opts.all or (z[0] == grade and (opts.unit is None or z[1] == opts.unit))]
    if not todo:
        print("no matching zips")
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    report_path = OUT / ("_check_report.json" if opts.check else "_report.json")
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
