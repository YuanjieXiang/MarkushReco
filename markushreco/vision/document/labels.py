"""Shared OCR region label taxonomies for document stages.

Single source of truth for the text/table label sets. The analyzer gates
``DocStage.should_run`` on these while ``DocStage`` and ``OcrLLMParser`` consume
the same regions, so they must not drift apart.
"""

TEXT_LABELS = {
    "text",
    "paragraph",
    "paragraph_title",
    "doc_title",
    "abstract",
    "keywords",
    "number",
    "footnote",
    "vision_footnote",
    "header",
    "footer",
}
TABLE_LABELS = {"table"}
