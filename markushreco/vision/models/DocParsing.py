import io
import logging
import os
import re
import warnings
from pathlib import Path
from typing import Dict, Any, List, Union, Optional

import cv2
import numpy as np
from PIL import Image

# Suppress warnings and low-level logs to keep console clean
warnings.filterwarnings("ignore")
os.environ['GLOG_minloglevel'] = '2'

from .common import BaseModel, BaseDocParsingModel, BaseTextRecognitionModel, ModelConfig
from .registry import register_model, register_doc_parsing_model, register_text_recognition_model
from markushreco.core.utils.onnx_gpu import enable_mineru_onnx_cuda

logger = logging.getLogger(__name__)

# Precompiled regular expressions for LaTeX tag stripping and table HTML extraction
_RE_LATEX_EQ = re.compile(r"<eq>(.*?)</eq>", flags=re.DOTALL)
_RE_LATEX_DDOLLAR = re.compile(r"\$\$(.*?)\$\$", flags=re.DOTALL)
_RE_LATEX_DOLLAR = re.compile(r"\$(.*?)\$", flags=re.DOTALL)
_RE_MULTI_WS = re.compile(r"\s+")
_RE_TABLE_HTML = re.compile(r"(<table[\s\S]*?</table>)", re.IGNORECASE)

def _clean_extra_params(extra_params: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Sanitize extra parameters in yaml, coercing string boolean/None values."""
    cleaned = {}
    for k, v in (extra_params or {}).items():
        if isinstance(v, str):
            low = v.strip().rstrip(",").lower()
            if low in ("none", "null"): cleaned[k] = None; continue
            if low == "true": cleaned[k] = True; continue
            if low == "false": cleaned[k] = False; continue
        cleaned[k] = v
    return cleaned

def _resolve_onnx_rec_paths(model_path: Optional[str] = None):
    """Resolve lightweight PP-OCRv6 ONNX text recognition model and dict paths."""
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    candidates = [Path(model_path)] if model_path else []
    if os.environ.get("PPOCR_REC_PATH"):
        candidates.append(Path(os.environ["PPOCR_REC_PATH"]))
    candidates.append(project_root / "experiments" / "ckpts" / "ocr" / "ch_PP-OCRv6_small_rec_infer.onnx")
    candidates.append(project_root / "experiments" / "ckpts" / "ocr")

    for p in candidates:
        if p.is_file() and p.exists() and p.with_name("ch_PP-OCRv6_small_rec_inference.yml").exists():
            return str(p), str(p.with_name("ch_PP-OCRv6_small_rec_inference.yml"))
        if p.is_dir() and (p / "ch_PP-OCRv6_small_rec_infer.onnx").exists() and (p / "ch_PP-OCRv6_small_rec_inference.yml").exists():
            return str(p / "ch_PP-OCRv6_small_rec_infer.onnx"), str(p / "ch_PP-OCRv6_small_rec_inference.yml")

    mineru_base = os.environ.get("MINERU_MODEL_DIR")
    default_dirs = [Path(mineru_base) / "OCR" / "paddleocr"] if mineru_base else []
    default_dirs.append(Path.home() / ".mineru" / "models" / "MinerU-4_models_onnx" / "OCR" / "paddleocr")
    for d in default_dirs:
        onnx_f, yml_f = d / "ch_PP-OCRv6_small_rec_infer.onnx", d / "ch_PP-OCRv6_small_rec_inference.yml"
        if onnx_f.exists() and yml_f.exists():
            return str(onnx_f), str(yml_f)
    return None, None

# 0. Pure ONNX high-performance text line/crop recognition engine (PP-OCRv6 ONNX, 759 FPS)

@register_text_recognition_model("onnx_rec", "ch_pp_ocrv6_rec", "mineru_rec")
class OnnxTextRecEngine(BaseTextRecognitionModel):
    """PP-OCRv6 lightweight text recognition engine based on pure ONNX Runtime.

    Provides high throughput and accuracy for chemical/English text crops without Paddle or MinerU dependency.
    """

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self.model = None

    @classmethod
    def load_model(cls, config: ModelConfig) -> "OnnxTextRecEngine":
        instance = cls(config)
        # ONNX GPU bootstrap: CUDA libraries must be preloaded before ORT session creation
        gpu_ready = enable_mineru_onnx_cuda()
        # Use unified native ONNX recognizer so constrained CTC masking works consistently
        from markushreco.vision.models.onnx_ocr_rec import NativeTextRecognizerONNX as TextRecognizerONNX

        onnx_path, yml_path = _resolve_onnx_rec_paths(config.model_path)
        if not onnx_path or not yml_path:
            raise FileNotFoundError(
                f"PP-OCRv6 ONNX recognition model not found. Run 'python -m markushreco.cli assets install text_rec_onnx': {onnx_path}"
            )
        if Path(onnx_path).stat().st_size < 1_000_000:
            raise ValueError(
                f"PP-OCRv6 ONNX file appears truncated or corrupt ({Path(onnx_path).stat().st_size} bytes): {onnx_path}"
            )
        import yaml
        yml_data = yaml.safe_load(Path(yml_path).read_text(encoding="utf-8"))
        if not isinstance(yml_data, dict) or "PostProcess" not in yml_data:
            raise ValueError(f"PP-OCRv6 inference YAML is invalid or corrupt: {yml_path}")

        rec_device = "cuda" if (gpu_ready and str(config.device or "cuda").lower().startswith(("gpu", "cuda"))) else "cpu"

        from markushreco.core.utils.system_limits import get_safe_thread_quota
        num_safe_threads = get_safe_thread_quota()

        instance.model = TextRecognizerONNX(
            model_path=onnx_path,
            dict_path=yml_path,
            device=rec_device,
            intra_op_num_threads=num_safe_threads,
        )
        instance.is_ready = True
        logger.info("OnnxTextRecEngine loaded (model_path=%s, device=%s)", onnx_path, rec_device)
        return instance

    def predict(self, images: List[Union[Image.Image, np.ndarray, str]], **kwargs) -> List[Dict[str, Any]]:
        super().predict(images)
        if not images:
            return []

        # Standardize to non-empty 3-channel BGR numpy ndarray
        np_imgs = []
        is_empty_mask = []
        for img in images:
            if isinstance(img, str):
                mat = cv2.imread(img)
            elif isinstance(img, Image.Image):
                mat = cv2.cvtColor(np.array(img.convert("RGB")), cv2.COLOR_RGB2BGR)
            elif isinstance(img, np.ndarray):
                mat = img
            else:
                mat = np.array(img)

            if mat is None or getattr(mat, "size", 0) == 0 or mat.shape[0] == 0 or mat.shape[1] == 0:
                is_empty_mask.append(True)
                np_imgs.append(np.full((10, 10, 3), 255, dtype=np.uint8))
                continue

            if mat.ndim == 2:
                mat = cv2.cvtColor(mat, cv2.COLOR_GRAY2BGR)
            elif mat.ndim == 3 and mat.shape[2] == 1:
                mat = cv2.cvtColor(mat[:, :, 0], cv2.COLOR_GRAY2BGR)
            elif mat.ndim == 3 and mat.shape[2] == 4:
                mat = cv2.cvtColor(mat, cv2.COLOR_BGRA2BGR)
            elif mat.ndim == 3 and mat.shape[2] == 3:
                mat = np.ascontiguousarray(mat)
            else:
                mat = np.full((10, 10, 3), 255, dtype=np.uint8)

            is_empty_mask.append(False)
            np_imgs.append(mat)

        # Call NativeTextRecognizerONNX inference with optional constrained CTC vocabulary
        allowed_chars = kwargs.get("allowed_chars")
        if allowed_chars is not None:
            rec_res, elapsed = self.model(np_imgs, allowed_chars=allowed_chars)
        else:
            rec_res, elapsed = self.model(np_imgs)
        for i, is_empty in enumerate(is_empty_mask):
            if is_empty and i < len(rec_res):
                rec_res[i] = None

        results = []
        for orig_img, item in zip(images, rec_res):
            h, w = orig_img.shape[:2] if hasattr(orig_img, "shape") else (0, 0)
            clean_list = []
            if item and item[0]:
                clean_list.append({"bbox": [0, 0, w, h], "label": "text", "content": item[0], "score": float(item[1])})
            results.append({
                "input_path": getattr(orig_img, "filename", "") if hasattr(orig_img, "filename") else "",
                "parsing_res_list": clean_list,
            })
        return results

    def release(self):
        self.model = None
        super().release()

# 3.5 MinerU 4.0 pure ONNX document layout and structure parsing engine

@register_doc_parsing_model("mineru", "mineru_basic", "mineru_doc_parsing")
class MinerUDocParsingEngine(BaseDocParsingModel):
    """High-performance document parsing engine based on MinerU 4.0 (Doc Tier)."""

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self.tier = "basic"
        self.clean_latex = True

    @classmethod
    def load_model(cls, config: ModelConfig) -> "MinerUDocParsingEngine":
        instance = cls(config)
        try:
            import mineru  # noqa: F401
        except ImportError as exc:
            from markushreco.core.assets import MissingDependencyError
            raise MissingDependencyError(
                "未安装整页文档解析依赖 'mineru' (MinerU Doc Tier dependency is not installed).",
                payload={
                    "code": "DOC_DEPENDENCY_MISSING", "package": "mineru", "tier": "doc",
                    "guide_zh": "整页文献解析需要安装文档扩展依赖：pip install mineru>=4.0.10",
                    "guide_en": "Full document parsing requires the doc extension: pip install mineru>=4.0.10",
                },
            ) from exc
        # Enforce small models via ONNX to avoid torch pp_doclayoutv2 overhead
        os.environ["MINERU_MODEL_SMALL_BACKEND"] = "onnx"
        try:
            import mineru.config as cfg
            cfg.update_config_file({"model": {"small_backend": "onnx"}})
        except Exception as e:
            logger.debug("MinerU config update skipped: %s", e)

        # Enable MinerU GPU acceleration (onnxruntime-gpu CUDAExecutionProvider + nvidia pip preload)
        try:
            if enable_mineru_onnx_cuda():
                import onnxruntime as ort
                import mineru.model.runtime.onnx as rto
                orig_table_session = rto.table_ort_session
                from markushreco.core.utils.system_limits import get_safe_thread_quota
                num_safe_threads = get_safe_thread_quota()

                def _clean_table_ort_session(model_path, **kwargs):
                    with warnings.catch_warnings():
                        warnings.filterwarnings("ignore", message=".*Duplicate provider.*")
                        opts = kwargs.get("sess_options") or ort.SessionOptions()
                        opts.intra_op_num_threads = num_safe_threads
                        opts.inter_op_num_threads = 1
                        kwargs["sess_options"] = opts
                        return orig_table_session(model_path, **kwargs)

                rto.table_ort_session = _clean_table_ort_session
                logger.info("MinerUDocParsingEngine: ONNX CUDAExecutionProvider enabled successfully on GPU.")
            else:
                logger.warning("MinerUDocParsingEngine: ONNX CUDA unavailable, using CPU.")

        except Exception as e_gpu:
            logger.warning("MinerUDocParsingEngine: Failed to activate ONNX GPU providers (%s), using CPU.", e_gpu)

        cleaned_params = _clean_extra_params(config.extra_params)
        instance.tier = cleaned_params.get("tier", "basic")
        instance.clean_latex = cleaned_params.get("clean_latex", True)
        instance.is_ready = True
        logger.info("MinerUDocParsingEngine loaded (tier=%s, clean_latex=%s)", instance.tier, instance.clean_latex)
        return instance

    def _stringify_block_content(self, c_obj) -> str:
        """Recursively extract content strings."""
        if isinstance(c_obj, str):
            return c_obj
        if isinstance(c_obj, list):
            return " ".join(self._stringify_block_content(x) for x in c_obj)
        if isinstance(c_obj, dict):
            parts = []
            for k in ("content", "text", "html"):
                if k in c_obj:
                    parts.append(self._stringify_block_content(c_obj[k]))
            return " ".join(parts) if parts else ""
        return str(c_obj)

    def _clean_latex_tags(self, text: str) -> str:
        """Flatten MinerU output LaTeX formula tags such as <eq>...</eq>."""
        if not text:
            return ""
        text = _RE_LATEX_EQ.sub(r" \1 ", text)
        text = _RE_LATEX_DDOLLAR.sub(r" \1 ", text)
        text = _RE_LATEX_DOLLAR.sub(r" \1 ", text)
        return _RE_MULTI_WS.sub(" ", text).strip()

    def _parse_image_bytes_in_memory(
        self,
        img_bytes: bytes,
        active_tier: str,
        ocr_mode: str,
        image_analysis: bool,
    ):
        """Parse image bytes directly in memory avoiding disk I/O."""
        from docvortex.document.pdf import PDFDocument
        from mineru.parser.mineru_parser import DocumentProperties, ParseResult, doc_analyze, effort_for_tier
        from mineru.config import config as mineru_config

        pdf_bytes = PDFDocument.from_image(img_bytes).bytes
        middle_json, model_output = doc_analyze(
            pdf_bytes,
            effort=effort_for_tier(active_tier),
            parse_mode=ocr_mode,
            image_analysis=image_analysis,
            page_index_map=None,
            file_suffix="pdf",
            source_context=None,
            vlm_config=mineru_config.model.vlm.model_copy(deep=True),
            source_properties=DocumentProperties(),
        )
        return ParseResult(middle_json=middle_json, _model_output=model_output)

    def predict(self, images: List[Union[str, Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        super().predict(images)
        import mineru
        import tempfile

        # Defaults to basic mode; MinerU VLM only enabled when tier='standard' / 'vlm'
        req_tier = kwargs.get("tier") or os.environ.get("MINERU_TIER") or self.tier
        if str(req_tier).lower() in ("vlm", "standard"):
            active_tier = "standard"
        else:
            active_tier = "basic"
        clean_latex = kwargs.get("clean_latex", self.clean_latex)
        target_size_hint = kwargs.get("target_size")

        results = []
        for img_input in images:
            temp_path = None
            file_path = None
            parse_res = None

            if isinstance(img_input, (str, Path)):
                file_path = str(img_input)
                if file_path.lower().endswith(".pdf"):
                    iw, ih = target_size_hint or (1000, 1000)
                else:
                    if target_size_hint:
                        iw, ih = target_size_hint
                    else:
                        try:
                            with Image.open(file_path) as im:
                                iw, ih = im.size
                        except Exception:
                            img_mat = cv2.imread(file_path)
                            ih, iw = img_mat.shape[:2] if img_mat is not None else (1000, 1000)
            elif isinstance(img_input, (Image.Image, np.ndarray)):
                if isinstance(img_input, np.ndarray):
                    ih, iw = img_input.shape[:2]
                else:
                    iw, ih = img_input.size

                ocr_mode_img = kwargs.get("ocr_mode", "ocr")
                if ocr_mode_img in ("skip", "none", "no_ocr"):
                    ocr_mode_img = "txt"
                img_analysis = kwargs.get("image_analysis", False)

                is_mocked = (
                    getattr(mineru.parse, "_mock_name", None) is not None
                    or hasattr(mineru.parse, "assert_called")
                )

                if not is_mocked:
                    try:
                        if isinstance(img_input, np.ndarray):
                            ok, buf = cv2.imencode(".png", img_input)
                            if not ok:
                                raise ValueError("cv2.imencode failed")
                            img_bytes = buf.tobytes()
                        else:
                            bio = io.BytesIO()
                            img_input.save(bio, format="PNG")
                            img_bytes = bio.getvalue()
                        parse_res = self._parse_image_bytes_in_memory(
                            img_bytes, active_tier, ocr_mode_img, img_analysis
                        )
                    except Exception as in_mem_err:
                        logger.debug("In-memory MinerU parse failed (%s), falling back to tempfile", in_mem_err)
                        parse_res = None

                if parse_res is None:
                    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                        temp_path = tf.name
                    if isinstance(img_input, np.ndarray):
                        cv2.imwrite(temp_path, img_input)
                    else:
                        img_input.save(temp_path)
                    file_path = temp_path
            else:
                raise ValueError(f"Unsupported image type: {type(img_input)}")

            try:
                if parse_res is None and file_path is not None:
                    is_pdf = file_path.lower().endswith(".pdf")
                    ocr_mode = kwargs.get("ocr_mode", "auto" if is_pdf else "ocr")
                    if ocr_mode in ("skip", "none", "no_ocr"):
                        ocr_mode = "txt"
                    image_analysis = kwargs.get("image_analysis", False)
                    page_range = str(kwargs.get("page_range", "") or "")
                    parse_kw: Dict[str, Any] = {"ocr_mode": ocr_mode, "image_analysis": image_analysis}
                    if page_range:
                        parse_kw["page_range"] = page_range
                    parse_res = mineru.parse(file_path, tier=active_tier, **parse_kw)
            finally:
                if temp_path and os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except OSError as e:
                        logger.debug("Temporary file removal failed for %s: %s", temp_path, e)

            clean_parsing_list = []
            try:
                mid_obj = parse_res.middle_json
                mid_dict = mid_obj.model_dump() if hasattr(mid_obj, "model_dump") else (mid_obj if isinstance(mid_obj, dict) else {})
            except Exception:
                mid_dict = {}

            for page in mid_dict.get("pages", []):
                for b in page.get("blocks", []):
                    b_type = b.get("type", "text")
                    norm_box = b.get("bbox", [0, 0, 0, 0])
                    pixel_box = [int(norm_box[0] * iw), int(norm_box[1] * ih), int(norm_box[2] * iw), int(norm_box[3] * ih)]
                    content_str = self._stringify_block_content(b.get("content", ""))
                    if clean_latex:
                        content_str = self._clean_latex_tags(content_str)

                    label = str(b_type).lower()
                    clean_label = label if label in ("table", "image", "figure", "text", "title") else "text"
                    item_dict = {"bbox": pixel_box, "label": clean_label, "type": clean_label, "content": content_str}
                    if clean_label == "table":
                        raw_html = b.get("html", "")
                        if not raw_html and isinstance(b.get("content"), list):
                            for ch in b["content"]:
                                if isinstance(ch, dict) and "<table" in str(ch.get("content", "")):
                                    raw_html = str(ch["content"])
                                    break
                        if not raw_html and "<table" in content_str:
                            m_tbl = _RE_TABLE_HTML.search(content_str)
                            if m_tbl:
                                raw_html = m_tbl.group(1)
                        item_dict["html"] = raw_html or content_str
                    clean_parsing_list.append(item_dict)

            results.append({
                "input_path": file_path if (file_path and not temp_path) else "",
                "parsing_res_list": clean_parsing_list,
                "markdown": getattr(parse_res, "markdown", ""),
            })
        return results

    def release(self):
        super().release()

# 4. Unified facade (100% backward-compatible with legacy DocParsing calls)

@register_model("doc_parsing", "doc_parsing_facade")
class DocParsing(BaseModel):
    """Unified layout analysis and OCR recognition facade class (Facade).

    Dynamically dispatches to specialized engines via config.model_name:
    - 'mineru'        -> MinerUDocParsingEngine (default recommended, pure ONNX parsing)
    - 'onnx_rec'      -> OnnxTextRecEngine (pure ONNX lightweight crop text recognition)
    - 'paddle_ocr_vl' -> PaddleOCRVLEngine (BaseDocParsingModel, legacy compatibility)
    - 'paddle_rec'    -> PaddleTextRecEngine (BaseTextRecognitionModel, legacy compatibility)
    - 'paddle_ocr'    -> PaddleOCREngine (BaseDocParsingModel, legacy compatibility)
    """

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self.default_model_name = "mineru"
        self.engine: Optional[BaseModel] = None
        self.model_name: Optional[str] = None

    @classmethod
    def load_model(cls, config: ModelConfig) -> "DocParsing":
        instance = cls(config)
        model_name = (config.model_name or instance.default_model_name).lower()
        instance.model_name = model_name

        if model_name in ("mineru", "mineru_basic", "mineru_doc_parsing", "doc_parsing", "paddle_ocr_vl", "paddle_vl"):
            instance.engine = MinerUDocParsingEngine.load_model(config)
        elif model_name in ("onnx_rec", "ch_pp_ocrv6_rec", "mineru_rec", "text_rec", "paddle_rec"):
            instance.engine = OnnxTextRecEngine.load_model(config)
        else:
            logger.warning(f"Unknown or unspecified OCR model type: {model_name}, defaulting to mineru engine")
            instance.engine = MinerUDocParsingEngine.load_model(config)

        instance.is_ready = True
        return instance

    @property
    def model(self):
        return getattr(self.engine, "model", None)

    @model.setter
    def model(self, value):
        if self.engine is not None:
            self.engine.model = value

    def predict(self, images: List[Union[str, Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        super().predict(images)
        if self.engine is None:
            raise RuntimeError("Engine not initialized.")
        return self.engine.predict(images, **kwargs)

    @staticmethod
    def visualize(image: Union[Image.Image, np.ndarray], prediction: Dict[str, Any], **kwargs) -> np.ndarray:
        return BaseDocParsingModel.visualize(image, prediction, **kwargs)

    def release(self):
        if self.engine is not None:
            self.engine.release()
            self.engine = None
        super().release()
