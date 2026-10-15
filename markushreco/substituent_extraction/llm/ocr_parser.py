# -*- coding: utf-8 -*-
"""Router that splits OCR results into text/table streams and routes to handlers."""

from markushreco.vision.document.labels import TABLE_LABELS, TEXT_LABELS
from markushreco.vision.document.table_struct import normalize_paddle_table


class OcrLLMParser:
    """Router that splits OCR-VL results into text/table streams and routes to handlers."""

    def __init__(self, text_handler=None, table_handler=None):
        self._text_handler = text_handler or self._stub_parse_text
        self._table_handler = table_handler or self._stub_parse_table

    def parse(self, parsing_res_list):
        text_stream = [
            r for r in parsing_res_list
            if (r.get("label") or "").lower() in TEXT_LABELS
        ]
        table_stream = [
            r for r in parsing_res_list
            if (r.get("label") or "").lower() in TABLE_LABELS
        ]

        return {
            "text": self._text_handler(text_stream),
            "tables": self._table_handler(table_stream),
            "molecules": [],
        }

    def _stub_parse_text(self, text_regions):
        return {
            "cleaned_text": [
                r.get("content", "").strip()
                for r in text_regions
                if r.get("content", "").strip()
            ],
            "status": "stub",
        }

    def _stub_parse_table(self, table_regions):
        return {
            "tables": [self._stub_table_rows(r) for r in table_regions],
            "status": "stub",
        }

    @staticmethod
    def _stub_table_rows(region):
        table = normalize_paddle_table(region)
        return table.rows if table else []
