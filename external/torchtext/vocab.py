# -*- coding: utf-8 -*-
"""Permissive placeholder for the removed ``torchtext.vocab`` API.

Only used to satisfy ``onmt.inputters`` imports inside OpenNMT-py 2.2.0; no
MarkushReco inference path instantiates these objects.
"""


def __getattr__(name):
    """Return a throwaway class for any legacy ``torchtext.vocab`` symbol."""
    return type(name, (object,), {"__module__": __name__})