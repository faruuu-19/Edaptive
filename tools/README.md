# Science curriculum extraction

The primary result is one lesson JSON containing a `pages` array. Each entry belongs to one original PDF page. Use `pages`, rather than the legacy lesson-level `text`, for faithful transcription and display.

## Run

```powershell
python C:\FYP\curriculum\tools\build_lessons.py --all --check --output C:\FYP\curriculum\science_output_v2
python C:\FYP\curriculum\tools\build_lessons.py --grade 1 --output C:\FYP\curriculum\science_output_v2
python C:\FYP\curriculum\tools\build_lessons.py 3 3 --output C:\FYP\curriculum\science_output_v2
python C:\FYP\curriculum\tools\build_lessons.py 3 1 --pdf C:\Books\student.pdf --output C:\Books\extracted
```

For a different curriculum directory, supply `--root`. Archive discovery expects `science/gradeN/*.zip` with grade/unit identifiers in the archive name. A standalone PDF need not follow that naming scheme.

For a book without a reliable contents page or chapter badges, supply `--ranges reviewed_boundaries.json`. The JSON is a list such as:

```json
[
  {"lesson": 1, "title": "Habitats", "start_pdf_page": 6},
  {"lesson": 2, "title": "Adaptations", "start_pdf_page": 12, "end_pdf_page": 17}
]
```

All PDF page numbers in this boundary file are one-based. The final `end_pdf_page` is optional. Without reviewed boundaries, unknown book structure produces an explicit error.

## Preservation rules

* SR and SB are student sources. Prefer SR when both exist; exclude TG, organizers and licence files. Ambiguous different PDFs of the preferred kind require `--pdf`.
* Parse multiline contents entries, leader dots, control characters, chapters or lessons, and continuing contents pages. Cross-check with printed page numbers and chapter badges. Never treat contents entries as chapter openers.
* Exclude glossary, index, credits and trailing blank pages from lesson ranges. Preserve meaningful unnumbered material within a lesson. Reviewed boundaries can override automatic structure.
* `pages[].source_text` preserves the PDF extractor's original text sequence. `pages[].text` contains the shared cleaned text in this snapshot; `position_sorted_text` retains the earlier position-sorted extraction. Neither guarantees human reading order for complex layouts. `text_blocks` preserve coordinates and font information; coordinates are in the original unrotated PDF page space.
* `paragraphs` and `diagram_labels` are derived conveniences. They may classify or order complex layouts imperfectly. Original page text remains available independently. Numeric values and punctuation are retained in page text; scientific formula layout remains visible in the reference and original PDF.
* Save the complete original student PDF byte-for-byte once per unit. Each page points to that PDF and a zero-based `source_page_index`. This retains vector art, clipping, colour profiles, optional content and original image streams. Splitting a PDF into new single-page documents can change colours.
* Identify raster resources actually drawn on the page and extract them at native dimensions, including soft masks and an RGBA reconstruction where present. Store their source placement coordinates. Do not treat unused entries in a shared PDF resource dictionary as page illustrations. The extracted file representation may differ from the encoding inside the PDF; the complete original PDF retains the original streams.
* Save composed illustration regions by copying their pixels from a single untouched full-page reference render. Record exact pixel crop bounds so every crop can be checked byte-for-byte against that reference. Never redact or paint over text: labels and captions may be part of an illustration. Each crop records its bounds, method, hash and overlapping text. Crop coordinates are in the rotated display-page space.
* Preserve a full-page PNG as the visual reference. It has text and is explicitly named `reference_image`; it is separate from the `images` list. It protects review against missed or incomplete crop boundaries.
* A crop can contain surrounding prose when artwork and prose overlap. `contains_text` and `text_in_region` expose that fact. Crop selection is heuristic; use the reference and original PDF to review uncertain composition.
* Sparse, undecodable and failed pages are reported. RapidOCR provides local OCR for pages with fewer than 40 native words. Candidate lines retain confidence and coordinates; `ocr_additions` supplement the native layer and `transcribed_text` gives a reviewable combined view. Low-confidence candidates remain in `ocr_low_confidence`. Use `--ocr-all` to examine every page for image lettering, including pages with substantial native text; `--no-ocr` disables OCR. OCR never overwrites source text, and all OCR results require visual review. The original Windows runtime was local to `tools/ocr_env` and is excluded from this upload; install the dependencies in `tested_versions.json` into your own environment.
* Stage each unit before publication. Keep prior outputs by rename. Asset extraction failure leaves prior output intact and records the staged directory for diagnosis.
* Keep check reports separate (`_check_report.json`) from actual build reports (`_report.json`). A dry run checks structure and text availability; it does not claim image preservation passed.

## JSON layout

```text
lesson_NN.json
  schema_version: 2.0
  grade, unit, lesson, lesson_title
  source_pdf, source_sha256, pdf_pages
  pages[]
    pdf_page, printed_page, width, height, rotation
    text, source_text, text_blocks
    paragraphs, diagram_labels
    images[]: file, bbox, method, contains_text, text_in_region, sha256
    embedded_assets[]: file, xref, width, height, mask_file?, rgba_file?
    reference_image, reference_sha256
    source_page_pdf, source_page_index
    warnings
  review_required, warnings
```

All asset paths resolve relative to the lesson JSON directory. `source_page_pdf` normally points to `../source_student.pdf` in the unit directory. Keep the whole unit folder together when moving it.

## Verification

```powershell
C:\FYP\curriculum\tools\ocr_env\Scripts\python.exe C:\FYP\curriculum\tools\test_preservation.py
python C:\FYP\curriculum\tools\validate_preservation.py C:\FYP\curriculum\science_output_v2 C:\FYP\curriculum\science_output_v2\validation.json
```

The validator checks page continuity, source text equality, resource inventories, extracted image bytes, crop hashes and source-rendered crop pixels. It verifies the archived original PDF hash and renders equally fresh source and archived documents at the recorded page index. Small repeat-render interpolation differences are recorded separately, with measured maximum channel difference, changed fraction and mean error. Current-format crops must match the preserved reference pixels exactly. The tolerance of 5/255, 2% of channels and a mean channel error of 0.02 applies only when auditing legacy crops that were rendered separately; measured legacy differences are reported. Source PDF and extracted-image byte checks remain exact. These checks establish conservation relative to the source; they do not prove that the source PDF's text layer is a correct transcription of visible lettering. Photo-only pages, text converted to paths and scans require visual inspection or reviewed OCR.

No universal parser can infer correct reading order and image boundaries for every PDF. This script retains the source information and reports uncertainty instead of certifying unreviewed transcription.

## Parallel generation and OCR enrichment

```powershell
python C:\FYP\curriculum\tools\batch_build.py --workers 3 --output C:\FYP\curriculum\science_output_v2
C:\FYP\curriculum\tools\ocr_env\Scripts\python.exe C:\FYP\curriculum\tools\add_ocr_to_outputs.py C:\FYP\curriculum\science_output_v2 --workers 3
```

Batch generation uses separate processes, because MuPDF is not thread-safe. It resumes completed units only when the input archive fingerprint still matches and expected assets exist, builds preserved assets first, and leaves OCR to the enrichment step. Missing or changed inputs are reported per unit instead of stopping the collection. Add `--all-pages` to OCR enrichment for a slower scan of every page. The default sparse-page pass can miss lettering inside an image on a page that also has substantial native text; use the all-pages pass and visual review when full visible-lettering transcription is required.

For another machine, create a project virtual environment and install `pymupdf`, `Pillow`, `pypdf`, and `rapidocr_onnxruntime`. Do not copy the bundled Windows runtime to a different platform or Python version.
