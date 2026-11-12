# -*- coding: utf-8 -*-
"""Static CSS and JavaScript asset bundle for MarkushReco Stage Gallery."""

from tools.stage_gallery.styles import GALLERY_CSS
from tools.stage_gallery.scripts import GALLERY_JS_TEMPLATE, get_gallery_js

GALLERY_JS = GALLERY_JS_TEMPLATE

__all__ = ["GALLERY_CSS", "GALLERY_JS", "GALLERY_JS_TEMPLATE", "get_gallery_js"]
