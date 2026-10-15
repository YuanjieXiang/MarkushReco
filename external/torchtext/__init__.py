# -*- coding: utf-8 -*-
"""Minimal ``torchtext`` compatibility shim (MarkushReco Linux runtime).

Why this file exists
--------------------
``OpenNMT-py==2.2.0`` is required by the vendored MolScribe transformer
(``external/molscribe/transformer/decoder.py`` calls
``MultiHeadedAttention.forward(..., layer_cache=..., step=...)``, an API that
was removed in OpenNMT-py 3.x).  OpenNMT-py 2.2.0 declares ``torchtext==0.5.0``
and its package entry point (``onmt/__init__.py``) eagerly imports
``onmt.inputters``, which in turn imports the legacy ``torchtext.data`` /
``torchtext.vocab`` APIs.  Those APIs were deleted from torchtext long ago and
no released torchtext build that still ships them can run on
Python 3.10 + PyTorch 2.x.

MolScribe inference never touches ``onmt.inputters`` (it only needs
``onmt.decoders`` / ``onmt.modules`` / ``onmt.utils``), so this shim provides
permissive placeholders for the legacy symbols purely to satisfy that unused
import chain.

This directory is importable because
``markushreco.core.utils.dependency_resolver`` prepends the repository
``external/`` folder to ``sys.path`` before ``molscribe`` (and therefore
``onmt``) is imported.
"""

from . import data, vocab

__version__ = "0.5.0+markushreco-compat"

__all__ = ["data", "vocab"]