# -*- coding: utf-8 -*-
"""Dataset loader utilities for Markush evaluation."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Sequence


def _load_csv(filepath: Path) -> dict[str, str]:
    """Load CXSMILES annotations/predictions from a CSV file."""
    data: dict[str, str] = {}
    with open(filepath, "r", encoding="utf-8-sig", errors="ignore") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            return data

        h_lower = [h.strip().lower() for h in header]
        img_idx = -1
        for cand in ("image_name", "id", "image", "img", "filename", "name"):
            if cand in h_lower:
                img_idx = h_lower.index(cand)
                break

        cxs_idx = -1
        for cand in ("cxsmiles", "prediction", "pred", "annotation", "target", "cxsmiles_opt", "smiles"):
            if cand in h_lower:
                cxs_idx = h_lower.index(cand)
                break

        has_header = (img_idx != -1 or cxs_idx != -1)
        if img_idx == -1:
            img_idx = 0
        if cxs_idx == -1:
            cxs_idx = 1 if len(header) > 1 else 0

        if not has_header and len(header) > max(img_idx, cxs_idx):
            k = header[img_idx].strip()
            if k:
                data[k] = header[cxs_idx].strip()

        for row in reader:
            if not row or len(row) <= max(img_idx, cxs_idx):
                continue
            img_name = row[img_idx].strip()
            cxs = row[cxs_idx].strip()
            if img_name:
                data[img_name] = cxs
    return data


def _load_jsonl(filepath: Path) -> dict[str, str]:
    """Load CXSMILES annotations/predictions from a JSONL file."""
    data: dict[str, str] = {}
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except Exception:
                continue
            sid = str(item.get("id") or item.get("image_name") or "").strip()
            cxs = str(
                item.get("cxsmiles")
                or item.get("prediction")
                or item.get("annotation")
                or item.get("cxsmiles_opt")
                or ""
            ).strip()
            if sid:
                data[sid] = cxs
    return data


def _load_json(filepath: Path) -> dict[str, str]:
    """Load CXSMILES annotations/predictions from a JSON file."""
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        content = json.load(f)
    if isinstance(content, dict):
        return {str(k).strip(): str(v).strip() for k, v in content.items()}
    if isinstance(content, list):
        return load_data(content)
    return {}


def load_data(source: str | Path | dict[str, str] | Sequence[dict[str, Any]]) -> dict[str, str]:
    """Load data from file path (CSV or JSONL), dict, or list of dicts.

    Returns a mapping of ``{sample_id: cxsmiles_str}``.
    """
    if isinstance(source, dict):
        return {str(k).strip(): str(v).strip() for k, v in source.items() if str(k).strip()}

    if isinstance(source, (list, tuple)):
        res: dict[str, str] = {}
        for item in source:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id") or item.get("image_name") or item.get("name") or "").strip()
            val = str(
                item.get("cxsmiles")
                or item.get("prediction")
                or item.get("annotation")
                or item.get("target")
                or item.get("cxsmiles_opt")
                or ""
            ).strip()
            if sid:
                res[sid] = val
        return res

    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    ext = path.suffix.lower()
    if ext == ".jsonl":
        return _load_jsonl(path)
    if ext in (".csv", ".tsv", ".txt"):
        return _load_csv(path)
    if ext == ".json":
        return _load_json(path)

    raise ValueError(f"Unsupported file format: {ext} for {path}")


__all__ = ["load_data", "_load_csv", "_load_jsonl", "_load_json"]
