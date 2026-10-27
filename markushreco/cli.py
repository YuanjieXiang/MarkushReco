# -*- coding: utf-8 -*-
"""Global Command-Line Interface (CLI) Dispatcher for MarkushReco."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import List, Optional

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def main_reco(args: Optional[List[str]] = None) -> int:
    """Entry point for single/batch molecular image Markush OCSR recognition."""
    if args is not None:
        sys.argv = [sys.argv[0]] + list(args)
    from pipeline_run import main as pipeline_main
    res = pipeline_main()
    return res if isinstance(res, int) else 0


def main_doc(args: Optional[List[str]] = None) -> int:
    """Entry point for full-page literature and patent document extraction."""
    if args is not None:
        sys.argv = [sys.argv[0]] + list(args)
    from run_document_pipeline import main as doc_main
    res = doc_main()
    return res if isinstance(res, int) else 0


def main_ui(args: Optional[List[str]] = None) -> int:
    """Entry point for the interactive review workbench web service."""
    if args is not None:
        sys.argv = [sys.argv[0]] + list(args)
    from tools.pipeline_annotator.run import main as annotator_main
    res = annotator_main()
    return res if isinstance(res, int) else 0


def main_eval(args: Optional[List[str]] = None) -> int:
    """Entry point for standard Markush graph and MCS benchmark evaluation."""
    if args is not None:
        sys.argv = [sys.argv[0]] + list(args)
    from tools.evaluate import main as eval_main
    res = eval_main()
    return res if isinstance(res, int) else 0


def main() -> int:
    """Top-level unified CLI router: markush <subcommand> [args...]."""
    parser = argparse.ArgumentParser(
        prog="markush",
        description="MarkushReco: State-of-the-Art Markush Structure Recognition and Patent Extraction Suite",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    subparsers.add_parser("reco", help="Run molecular OCSR inference on single image or directory")
    subparsers.add_parser("doc", help="Run full literature/patent page extraction pipeline")
    subparsers.add_parser("ui", help="Launch interactive full-stack review workbench")
    subparsers.add_parser("eval", help="Run standard Markush benchmark evaluation")

    if len(sys.argv) < 2:
        parser.print_help()
        return 0

    cmd = sys.argv[1]
    if cmd in ("-h", "--help"):
        parser.print_help()
        return 0

    sub_args = sys.argv[2:]

    if cmd in ("reco", "recognize"):
        return main_reco(sub_args)
    elif cmd in ("doc", "document"):
        return main_doc(sub_args)
    elif cmd in ("ui", "workbench"):
        return main_ui(sub_args)
    elif cmd in ("eval", "evaluate"):
        return main_eval(sub_args)
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
