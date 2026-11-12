# -*- coding: utf-8 -*-
"""MarkushReco Command Line Interface Dispatcher."""

from __future__ import annotations

import sys
from typing import List, Optional

from markushreco.cli.assets import register_assets_parser


def main_reco():
    from pipeline_run import main as _main
    return _main()


def main_doc():
    from run_document_pipeline import main as _main
    return _main()


def main_ui():
    from tools.pipeline_annotator.run import main as _main
    return _main()


def main_eval():
    from tools.evaluate import main as _main
    return _main()


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(
        prog="markush",
        description="MarkushReco: Intelligent Markush Structure Recognition Framework",
    )
    subparsers = parser.add_subparsers(dest="command")

    p_reco = subparsers.add_parser("reco", help="Run single-image or batch molecule OCSR inference")
    p_reco.set_defaults(func=lambda args: main_reco())

    p_doc = subparsers.add_parser("doc", help="Run full-page patent/literature document extraction")
    p_doc.set_defaults(func=lambda args: main_doc())

    p_ui = subparsers.add_parser("ui", help="Launch interactive pipeline annotator workbench")
    p_ui.set_defaults(func=lambda args: main_ui())

    p_eval = subparsers.add_parser("eval", help="Evaluate Markush predictions against ground truth")
    p_eval.set_defaults(func=lambda args: main_eval())

    register_assets_parser(subparsers)

    args_list = sys.argv[1:] if argv is None else argv
    if not args_list:
        parser.print_help()
        return 0

    if args_list[0] in ("-h", "--help"):
        parser.print_help()
        return 0

    known_cmds = {"reco", "doc", "ui", "eval", "assets"}
    if args_list[0] not in known_cmds:
        parser.print_help()
        return 1

    args = parser.parse_args(args_list)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1

    res = args.func(args)
    return res or 0


__all__ = ["main", "main_reco", "main_doc", "main_ui", "main_eval"]
