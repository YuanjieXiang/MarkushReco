from typing import Any, Optional

_storage: Optional[Any] = None
_engine: Optional[Any] = None
_doc_adapter: Optional[Any] = None


def get_storage():
    return _storage


def get_engine():
    return _engine


def get_doc_adapter():
    return _doc_adapter


def set_deps(storage: Any, engine: Any, doc_adapter: Any = None):
    global _storage, _engine, _doc_adapter
    _storage = storage
    _engine = engine
    _doc_adapter = doc_adapter
