"""Capability-based OCR service abstraction.

Stages depend on the DocumentRecognizer interface:
  - parse_document  -> doc_parsing (MinerU 4.0 Basic ONNX, high-level)
  - recognize_text  -> text_rec    (PP-OCRv6 ONNX, lightweight)
"""

from abc import ABC, abstractmethod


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
    """基于 MinerU 4.0 (纯 ONNX 小模型) + PP-OCRv6 ONNX 的轻量高性能文档识别器。"""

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
            # 无需 loader 时的独立直接调用
            from markushreco.vision.models.DocParsing import MinerUDocParsingEngine
            from markushreco.vision.models.common import ModelConfig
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
            from markushreco.vision.models.DocParsing import OnnxTextRecEngine
            from markushreco.vision.models.common import ModelConfig
            engine = OnnxTextRecEngine.load_model(ModelConfig(model_path="", model_name="onnx_rec", device="cuda"))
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
            except Exception:
                pass


def create_document_recognizer(model_loader=None, kind: str = "mineru") -> DocumentRecognizer:
    """统一文档识别器创建入口。默认为纯 ONNX MinerU 识别器。"""
    return MinerUDocumentRecognizer(model_loader)

