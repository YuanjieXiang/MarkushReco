import logging
import os
import warnings
from pathlib import Path
from typing import Dict, Any, List, Union, Optional

import cv2
import numpy as np
from PIL import Image

# 忽略警告和底层日志，保持控制台整洁
warnings.filterwarnings("ignore")
os.environ['GLOG_minloglevel'] = '2'

from .common import (
    BaseModel,
    BaseDocParsingModel,
    BaseTextRecognitionModel,
    ModelConfig,
)
from .registry import (
    register_model,
    register_doc_parsing_model,
    register_text_recognition_model,
)

logger = logging.getLogger(__name__)


def _clean_extra_params(extra_params: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """清洗 yaml 中的额外参数，纠正字符串表示的布尔值或 None。"""
    cleaned = {}
    for k, v in (extra_params or {}).items():
        if isinstance(v, str):
            low = v.strip().rstrip(",").lower()
            if low == "none":
                cleaned[k] = None
                continue
            if low == "true":
                cleaned[k] = True
                continue
            if low == "false":
                cleaned[k] = False
                continue
        cleaned[k] = v
    return cleaned


def _resolve_onnx_rec_paths(model_path: Optional[str] = None):
    """解析 MinerU ONNX 轻量文本识别模型和字典配置路径。"""
    candidates = []
    if model_path:
        candidates.append(Path(model_path))
    env_rec = os.environ.get("PPOCR_REC_PATH")
    if env_rec:
        candidates.append(Path(env_rec))

    for p in candidates:
        if p.is_file() and p.exists():
            yml_file = p.with_name("ch_PP-OCRv6_small_rec_inference.yml")
            if yml_file.exists():
                return str(p), str(yml_file)
        elif p.is_dir():
            onnx_f = p / "ch_PP-OCRv6_small_rec_infer.onnx"
            yml_f = p / "ch_PP-OCRv6_small_rec_inference.yml"
            if onnx_f.exists() and yml_f.exists():
                return str(onnx_f), str(yml_f)

    mineru_base = os.environ.get("MINERU_MODEL_DIR")
    if mineru_base:
        p_dir = Path(mineru_base) / "OCR" / "paddleocr"
        onnx_f = p_dir / "ch_PP-OCRv6_small_rec_infer.onnx"
        yml_f = p_dir / "ch_PP-OCRv6_small_rec_inference.yml"
        if onnx_f.exists() and yml_f.exists():
            return str(onnx_f), str(yml_f)

    default_dir = Path.home() / ".mineru" / "models" / "MinerU-4_models_onnx" / "OCR" / "paddleocr"
    onnx_file = default_dir / "ch_PP-OCRv6_small_rec_infer.onnx"
    yml_file = default_dir / "ch_PP-OCRv6_small_rec_inference.yml"
    if onnx_file.exists() and yml_file.exists():
        return str(onnx_file), str(yml_file)
    return None, None


# ═══════════════════════════════════════════════════════════════════════
# 0. 纯 ONNX 高性能文本行/切片识别引擎 (PP-OCRv6 ONNX, 759 FPS)
# ═══════════════════════════════════════════════════════════════════════

@register_text_recognition_model("onnx_rec", "ch_pp_ocrv6_rec", "mineru_rec")
class OnnxTextRecEngine(BaseTextRecognitionModel):
    """基于纯 ONNX Runtime 的 PP-OCRv6 轻量文本识别引擎。

    摆脱 Paddle 运行时依赖，提供 5-6 倍于原生 Paddle 的高吞吐量与更高精度的化学/英文切片识别。
    """

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self.model = None

    @classmethod
    def load_model(cls, config: ModelConfig) -> "OnnxTextRecEngine":
        instance = cls(config)
        from mineru.model.ocr.pp_ocr_v6_onnx import TextRecognizerONNX

        onnx_path, yml_path = _resolve_onnx_rec_paths(config.model_path)
        if not onnx_path or not yml_path:
            raise FileNotFoundError(
                f"未找到 PP-OCRv6 ONNX 识别模型。请确保已下载 MinerU 4.0 ONNX 权重: {onnx_path}"
            )

        device = config.device or "cuda"
        if device.startswith("gpu") or device.startswith("cuda"):
            rec_device = "cuda"
        else:
            rec_device = "cpu"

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

        # 统一转为非空 3 通道 BGR numpy ndarray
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
            elif mat.ndim == 3:
                if mat.shape[2] == 1:
                    mat = cv2.cvtColor(mat[:, :, 0], cv2.COLOR_GRAY2BGR)
                elif mat.shape[2] == 4:
                    mat = cv2.cvtColor(mat, cv2.COLOR_BGRA2BGR)
                elif mat.shape[2] == 3:
                    mat = np.ascontiguousarray(mat)
            else:
                mat = np.full((10, 10, 3), 255, dtype=np.uint8)

            is_empty_mask.append(False)
            np_imgs.append(mat)

        # 调用 TextRecognizerONNX 推理: returns ([(text, score), ...], elapsed)
        rec_res, elapsed = self.model(np_imgs)
        for i, is_empty in enumerate(is_empty_mask):
            if is_empty and i < len(rec_res):
                rec_res[i] = None

        results = []
        for orig_img, item in zip(images, rec_res):
            h, w = orig_img.shape[:2] if hasattr(orig_img, "shape") else (0, 0)
            clean_list = []
            if item:
                text, score = item
                if text:
                    clean_list.append({
                        "bbox": [0, 0, w, h],
                        "label": "text",
                        "content": text,
                        "score": float(score),
                    })
            results.append({
                "input_path": getattr(orig_img, "filename", "") if hasattr(orig_img, "filename") else "",
                "parsing_res_list": clean_list,
            })
        return results

    def release(self):
        if self.model is not None:
            self.model = None
        super().release()



# ═══════════════════════════════════════════════════════════════════════
# 3.5 MinerU 4.0 纯 ONNX 文档版面与结构解析引擎 (MinerU 4.0)
# ═══════════════════════════════════════════════════════════════════════

@register_doc_parsing_model("mineru", "mineru_basic", "mineru_doc_parsing")
class MinerUDocParsingEngine(BaseDocParsingModel):
    """基于 MinerU 4.0 的高性能文档解析引擎。

    使用 PP-DocLayoutV2 + SLANet-plus + PP-FormulaNet_plus-M 纯 ONNX 运行时，
    精准解耦表格与分子插图，消除 VLM 幻觉，大幅提升表格识别和化合物代号召回率。
    """

    def __init__(self, config: ModelConfig):
        super().__init__(config)
        self.tier = "basic"
        self.clean_latex = True

    @classmethod
    def load_model(cls, config: ModelConfig) -> "MinerUDocParsingEngine":
        instance = cls(config)
        # 强制配置小模型走 ONNX，避免加载 torch 版 pp_doclayoutv2
        os.environ["MINERU_MODEL_SMALL_BACKEND"] = "onnx"
        try:
            import mineru.config as cfg
            cfg.update_config_file({"model": {"small_backend": "onnx"}})
        except Exception:
            pass

        # 启用 MinerU 全面 GPU 加速 (通过 onnxruntime-gpu 与 CUDAExecutionProvider)
        try:
            import torch
            import onnxruntime as ort
            if torch.cuda.is_available() and "CUDAExecutionProvider" in ort.get_available_providers():
                os.environ["MINERU_TABLE_DEVICE"] = "cuda"
                import mineru.model.runtime.onnx as rto
                cuda_provider = (
                    "CUDAExecutionProvider",
                    {
                        "device_id": 0,
                        "cudnn_conv_algo_search": "HEURISTIC",
                        "do_copy_in_default_stream": True,
                        "arena_extend_strategy": "kSameAsRequested",
                    },
                )
                rto.ort_providers = lambda device=None: [
                    cuda_provider,
                    ("CPUExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"}),
                ]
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

        except Exception as e_gpu:
            logger.warning("MinerUDocParsingEngine: Failed to activate ONNX GPU providers (%s), using CPU.", e_gpu)

        cleaned_params = _clean_extra_params(config.extra_params)
        instance.tier = cleaned_params.get("tier", "basic")
        instance.clean_latex = cleaned_params.get("clean_latex", True)
        instance.is_ready = True
        logger.info("MinerUDocParsingEngine loaded (tier=%s, clean_latex=%s)", instance.tier, instance.clean_latex)
        return instance

    def _stringify_block_content(self, c_obj) -> str:
        """递归提取 content 字符串。"""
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
        """平整化 MinerU 输出的 LaTeX 公式标记，如 <eq>...</eq>。"""
        if not text:
            return ""
        import re
        text = re.sub(r"<eq>(.*?)</eq>", r" \1 ", text, flags=re.DOTALL)
        text = re.sub(r"\$\$(.*?)\$\$", r" \1 ", text, flags=re.DOTALL)
        text = re.sub(r"\$(.*?)\$", r" \1 ", text, flags=re.DOTALL)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def predict(self, images: List[Union[str, Image.Image, np.ndarray]], **kwargs) -> List[Dict[str, Any]]:
        super().predict(images)
        import mineru
        import tempfile

        # 默认使用 basic 模式，仅当显式传入 tier="standard" / "vlm" 时才启用 MinerU VLM
        req_tier = kwargs.get("tier") or os.environ.get("MINERU_TIER") or self.tier
        if str(req_tier).lower() in ("vlm", "standard"):
            active_tier = "standard"
        else:
            active_tier = "basic"
        clean_latex = kwargs.get("clean_latex", self.clean_latex)

        results = []
        for img_input in images:
            temp_path = None
            if isinstance(img_input, (str, Path)):
                file_path = str(img_input)
                if file_path.lower().endswith(".pdf"):
                    iw, ih = kwargs.get("target_size") or (1000, 1000)
                else:
                    img_mat = cv2.imread(file_path)
                    ih, iw = img_mat.shape[:2] if img_mat is not None else (kwargs.get("target_size") or (1000, 1000))[::-1]
            elif isinstance(img_input, Image.Image):
                iw, ih = img_input.size
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    temp_path = tf.name
                img_input.save(temp_path)
                file_path = temp_path
            elif isinstance(img_input, np.ndarray):
                ih, iw = img_input.shape[:2]
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    temp_path = tf.name
                cv2.imwrite(temp_path, img_input)
                file_path = temp_path
            else:
                raise ValueError(f"Unsupported image type: {type(img_input)}")

            try:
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
                    except Exception:
                        pass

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
                            import re
                            m_tbl = re.search(r"(<table[\s\S]*?</table>)", content_str, re.IGNORECASE)
                            if m_tbl:
                                raw_html = m_tbl.group(1)
                        item_dict["html"] = raw_html or content_str
                    clean_parsing_list.append(item_dict)

            results.append({
                "input_path": file_path if not temp_path else "",
                "parsing_res_list": clean_parsing_list,
                "markdown": getattr(parse_res, "markdown", ""),
            })
        return results

    def release(self):
        super().release()


# ═══════════════════════════════════════════════════════════════════════
# 4. 统一门面 facade (向下 100% 兼容原有 DocParsing 调用)
# ═══════════════════════════════════════════════════════════════════════

@register_model("doc_parsing", "doc_parsing_facade")
class DocParsing(BaseModel):
    """通用版面分析与 OCR 识别统一门面类 (Facade)。

    支持通过 config.model_name 动态分发到对应的专门引擎：
    - 'mineru'        -> MinerUDocParsingEngine (默认推荐，纯 ONNX 高效解析)
    - 'onnx_rec'      -> OnnxTextRecEngine (纯 ONNX 轻量切片文本识别)
    - 'paddle_ocr_vl' -> PaddleOCRVLEngine (BaseDocParsingModel, 兼容历史)
    - 'paddle_rec'    -> PaddleTextRecEngine (BaseTextRecognitionModel, 兼容历史)
    - 'paddle_ocr'    -> PaddleOCREngine (BaseDocParsingModel, 兼容历史)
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
            logger.warning(f"未知或未指定的 OCR 模型类型: {model_name}，自动使用默认 mineru 引擎")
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