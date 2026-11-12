"""Capability-based OCR service abstraction.

Stages depend on the DocumentRecognizer interface:
  - parse_document  -> doc_parsing (MinerU 4.0 Basic ONNX, high-level)
  - recognize_text  -> text_rec    (PP-OCRv6 ONNX, lightweight)
"""

from abc import ABC, abstractmethod
import logging
logger = logging.getLogger(__name__)


class DocumentRecognizer(ABC):
    """OCR service interface. Same interface, model tier chosen by config."""

    @abstractmethod
    def parse_document(self, image, **kwargs) -> list[dict]:
        """Full-page layout + text + tables -> parsing_res_list (high-level)."""

    @abstractmethod
    def recognize_text(self, image) -> list[str]:
        """Plain text lines (lightweight) — molecule labels/subscripts."""

    @abstractmethod
    def release(self) -> None:
        """Release underlying OCR/VLM model resources and GPU memory."""
        pass


class MinerUDocumentRecognizer(DocumentRecognizer):
    """Lightweight high-performance document recognizer based on MinerU 4.0 (pure ONNX) + PP-OCRv6 ONNX."""

    def __init__(self, model_loader=None):
        self._loader = model_loader

    def parse_document(self, image, **kwargs) -> list[dict]:
        if self._loader is not None:
            model = self._loader.get_doc_parsing()
            results = model.predict([image], **kwargs) if kwargs else model.predict([image])
            if not results:
                return []
            return results[0].get("parsing_res_list", [])
        else:
            # Direct standalone invocation without loader
            from markushreco.core.assets import ensure_asset_for_model
            from markushreco.vision.models.DocParsing import MinerUDocParsingEngine
            from markushreco.vision.models.common import ModelConfig
            ensure_asset_for_model("doc_parsing")
            engine = MinerUDocParsingEngine.load_model(ModelConfig(model_path="", model_name="mineru", device="cuda"))
            res = engine.predict([image], **kwargs) if kwargs else engine.predict([image])
            return res[0].get("parsing_res_list", []) if res else []

    def recognize_text(self, image) -> list[str]:
        if self._loader is not None:
            model = self._loader.get_text_rec()
            results = model.predict([image])
            if not results:
                return []
            return [
                r.get("content", "")
                for r in results[0].get("parsing_res_list", [])
                if r.get("content")
            ]
        else:
            from markushreco.core.assets import ensure_asset_for_model
            from markushreco.vision.models.DocParsing import OnnxTextRecEngine
            from markushreco.vision.models.common import ModelConfig
            resolved_dir = ensure_asset_for_model("text_rec")
            engine = OnnxTextRecEngine.load_model(ModelConfig(model_path=str(resolved_dir), model_name="onnx_rec", device="cuda"))
            res = engine.predict([image])
            return [
                r.get("content", "")
                for r in res[0].get("parsing_res_list", [])
                if r.get("content")
            ] if res else []

    def release(self) -> None:
        if self._loader is not None:
            try:
                from markushreco.vision.models import ModelType
                self._loader.unload_model(ModelType.DOC_PARSING)
                self._loader.unload_model(ModelType.TEXT_REC)
            except Exception as e:
                logger.debug("Model unload failed: %s", e)


def create_document_recognizer(model_loader=None, kind: str = "mineru") -> DocumentRecognizer:
    """Unified document recognizer factory. Defaults to pure ONNX MinerU recognizer."""
    return MinerUDocumentRecognizer(model_loader)

