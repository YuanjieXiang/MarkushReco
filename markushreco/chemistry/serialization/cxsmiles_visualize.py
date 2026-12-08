"""CXSMILES Visual Comparison Tool

Renders predicted and ground-truth (GT) CXSMILES molecules side-by-side
for visual structural comparison and disparity diagnosis.
Enables direct structural verification when string diffs are non-trivial.

Primary APIs:
    - render_cxsmiles_to_image(cxsmiles, ...) -> PIL.Image
    - compare_cxsmiles_pair(gt, pred, ...) -> matplotlib.figure.Figure
    - batch_compare_from_csv(gt_csv, pred_csv, output_dir, ...) -> dict
"""

import contextlib
import csv
import io
import os
from textwrap import wrap

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.font_manager import FontProperties
from PIL import Image, ImageOps
from rdkit import Chem, RDLogger
import logging
logger = logging.getLogger(__name__)

from markushreco.chemistry.visualization import normalize_to_visual_ir, render_2d_structure

RDLogger.DisableLog("rdApp.*")


# ------------------------------------------------------------------------------
# Font: bind FontProperties explicitly to text nodes
# ------------------------------------------------------------------------------
_CJK_FONT_CANDIDATES = [
    "Microsoft YaHei",
    "SimHei",
    "SimSun",
    "DengXian",
    "Arial Unicode MS",
    "Noto Sans CJK SC",
]


def _resolve_cjk_fontproperties():
    for name in _CJK_FONT_CANDIDATES:
        try:
            path = font_manager.findfont(name, fallback_to_default=False)
            if path and os.path.exists(path):
                return FontProperties(fname=path)
        except Exception:
            continue
    return FontProperties()  # Fallback font properties


_CJK_FP = _resolve_cjk_fontproperties()
_CJK_FP_BOLD = FontProperties(fname=_CJK_FP.get_file(), weight="bold") \
    if _CJK_FP.get_file() else FontProperties(weight="bold")

# Set rcParams fallback font
plt.rcParams["font.sans-serif"] = [_CJK_FP.get_name()] + _CJK_FONT_CANDIDATES
plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["axes.unicode_minus"] = False


def _safe_parse_molecule(cxsmiles):
    """Permissively parse CXSMILES into RDKit Mol; returns None on failure."""
    if not cxsmiles or not isinstance(cxsmiles, str):
        return None
    params = Chem.SmilesParserParams()
    params.strictCXSMILES = False
    params.sanitize = False
    params.removeHs = False
    try:
        mol = Chem.MolFromSmiles(cxsmiles, params)
        if mol is not None:
            try:
                mol.UpdatePropertyCache(strict=False)
            except Exception as e:
                logger.debug("mol.UpdatePropertyCache failed: %s", e)
        return mol
    except Exception:
        return None


def render_cxsmiles_to_image(cxsmiles, image_size=(700, 700), alpha=0.55,
                             show_atom_indices=True):
    """Render a CXSMILES string into a 2D PIL Image via unified ``render_2d_structure``."""
    placeholder = Image.new("RGB", image_size, (245, 245, 245))
    if not cxsmiles or not isinstance(cxsmiles, str) or not cxsmiles.strip():
        return _annotate_placeholder(placeholder, "<empty CXSMILES>")

    try:
        ir = normalize_to_visual_ir(cxsmiles, mode="standard_2d", is_gt=True)
        if ir.mol is None:
            return _annotate_placeholder(placeholder, "RDKit failed to parse CXSMILES")
        img = render_2d_structure(
            ir,
            mode="standard_2d",
            size=image_size,
            show_atom_indices=show_atom_indices,
            output_format="pil",
        )
        return ImageOps.contain(img, image_size)
    except Exception as exc:
        return _annotate_placeholder(placeholder, f"Rendering failed: {exc}")


def _annotate_placeholder(image, msg):
    from PIL import ImageDraw, ImageFont
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    draw.text((20, image.height // 2 - 12), msg, fill=(180, 30, 30), font=font)
    return image


def _try_compute_scores(gt, pred):
    """Compute key metrics using internal eval_utils; returns empty dict on failure.

    compute_markush_prediction_quality outputs diagnostic info,
    suppressed here to avoid encoding issues.
    """
    try:
        from markushreco.core.utils.eval_utils import compute_markush_prediction_quality
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            scores = compute_markush_prediction_quality(pred, gt, remove_stereo=True)
        return {
            "cxsmi_equality": scores.get("cxsmi_equality"),
            "num_fragments_equal": scores.get("num_fragments_equal"),
            "tanimoto": scores.get("tanimoto"),
            "r": scores.get("r"),
            "m": scores.get("m"),
            "sg": scores.get("sg"),
            "valid": scores.get("valid"),
            "string_equality": gt == pred,
        }
    except Exception as exc:
        return {"error": str(exc), "string_equality": gt == pred}


def is_prediction_incorrect(gt, pred, criterion="cxsmi_equality"):
    """Determine whether a prediction is incorrect (defaulting to strict cxsmi_equality).

    Args:
        criterion: 'cxsmi_equality' / 'string_equality' / 'inchi_equality' /
                   'tanimoto1' and other compute_markush_prediction_quality output keys.
                   Failures in parsing are treated as incorrect.
    """
    if not pred:
        return True
    if criterion == "string_equality":
        return gt != pred
    scores = _try_compute_scores(gt, pred)
    if "error" in scores:
        return True
    val = scores.get(criterion)
    if val is None:
        # eval_utils returns None for certain keys when GT lacks that structure,
        # treated conservatively as incorrect for human verification.
        return True
    return not bool(val)


def compare_cxsmiles_pair(gt_cxsmiles, pred_cxsmiles, title="", image_size=(700, 700),
                          compute_scores=True, max_chars_per_line=90):
    """Generate side-by-side comparison figure for GT vs prediction; returns matplotlib Figure."""
    gt_img = render_cxsmiles_to_image(gt_cxsmiles, image_size=image_size)
    pred_img = render_cxsmiles_to_image(pred_cxsmiles, image_size=image_size)

    fig = plt.figure(figsize=(16, 10))
    gs = gridspec.GridSpec(2, 2, height_ratios=[3, 1])

    ax_gt = fig.add_subplot(gs[0, 0])
    ax_pred = fig.add_subplot(gs[0, 1])
    ax_text = fig.add_subplot(gs[1, :])

    ax_gt.imshow(gt_img)
    ax_gt.set_title("Ground Truth (GT)", fontsize=14, color="#1b5e20",
                    fontproperties=_CJK_FP_BOLD)
    ax_gt.axis("off")

    ax_pred.imshow(pred_img)
    ax_pred.set_title("Prediction", fontsize=14, color="#0d47a1",
                      fontproperties=_CJK_FP_BOLD)
    ax_pred.axis("off")

    info_lines = []
    if title:
        info_lines.append(f"Sample: {title}")

    info_lines.append("GT CXSMILES:")
    info_lines.extend(wrap(gt_cxsmiles or "<empty>", max_chars_per_line))
    info_lines.append("")
    info_lines.append("Pred CXSMILES:")
    info_lines.extend(wrap(pred_cxsmiles or "<empty>", max_chars_per_line))

    if compute_scores:
        info_lines.append("")
        scores = _try_compute_scores(gt_cxsmiles, pred_cxsmiles)
        info_lines.append("Evaluation Metrics: " + ", ".join(
            f"{k}={v}" for k, v in scores.items()
        ))

    ax_text.text(0.01, 0.98, "\n".join(info_lines),
                 ha="left", va="top", fontsize=11,
                 fontproperties=_CJK_FP, parse_math=False)
    ax_text.axis("off")

    fig.tight_layout()
    return fig


def _load_csv(path):
    """Load CSV with image_name and cxsmiles columns into dict; handles BOM and case-insensitivity."""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    data = {}
    with open(path, "r", encoding="utf-8-sig", errors="ignore", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            return data
        header_norm = [h.strip().lower() for h in header]
        if "image_name" not in header_norm or "cxsmiles" not in header_norm:
            raise ValueError(f"CSV {path} missing 'image_name' or 'cxsmiles' column, header: {header}")
        i_name = header_norm.index("image_name")
        i_cx = header_norm.index("cxsmiles")
        for row in reader:
            if not row or len(row) <= max(i_name, i_cx):
                continue
            name = row[i_name].strip()
            if name:
                data[name] = row[i_cx].strip()
    return data


def batch_compare_from_csv(gt_csv, pred_csv, output_dir,
                           max_samples=None, only_mismatches=False,
                           only_incorrect=False,
                           incorrect_criterion="cxsmi_equality",
                           image_size=(700, 700), compute_scores=True,
                           filename_prefix="cmp", verbose=True):
    """Batch generate GT vs prediction comparison figures, saved to output_dir.

    Args:
        gt_csv:        Path to ground truth CSV containing image_name / cxsmiles
        pred_csv:      Path to prediction CSV containing image_name / cxsmiles
        output_dir:    Output directory, created automatically
        max_samples:   Maximum samples to export; None exports all matching samples
        only_mismatches: Export only samples with mismatched CXSMILES strings
        only_incorrect:  Call eval_utils for semantic comparison, exporting only incorrect samples
                          (defaults to cxsmi_equality for semantic error identification)
        incorrect_criterion: Criterion key when only_incorrect=True
        image_size:    Single-side rendering resolution
        compute_scores: Whether to compute eval_utils metrics and annotate on figure
        filename_prefix: Output filename prefix
        verbose:        Whether to print progress

    Returns:
        dict: Dictionary containing summary statistics and output file list.
    """
    os.makedirs(output_dir, exist_ok=True)

    gt = _load_csv(gt_csv)
    pred = _load_csv(pred_csv)
    common = sorted(set(gt.keys()) & set(pred.keys()))

    saved = []
    skipped_equal_string = 0
    skipped_correct = 0
    total = len(common)
    for i, name in enumerate(common, 1):
        gt_s = gt[name]
        pred_s = pred[name]

        if only_mismatches and gt_s == pred_s:
            skipped_equal_string += 1
            continue

        if only_incorrect and not is_prediction_incorrect(
            gt_s, pred_s, criterion=incorrect_criterion
        ):
            skipped_correct += 1
            if verbose and i % 10 == 0:
                print(f"  [{i}/{total}] Scanned, currently correct {skipped_correct}, incorrect queued {len(saved)}")
            continue

        fig = compare_cxsmiles_pair(
            gt_s, pred_s, title=name, image_size=image_size,
            compute_scores=compute_scores,
        )
        safe_name = name.replace(os.sep, "_").replace("/", "_").rsplit(".", 1)[0]
        out_path = os.path.join(output_dir, f"{filename_prefix}_{safe_name}.png")
        fig.savefig(out_path, dpi=150, bbox_inches="tight")
        plt.close(fig)
        saved.append(out_path)

        if verbose:
            print(f"  [{i}/{total}] saved {os.path.basename(out_path)}")

        if max_samples is not None and len(saved) >= max_samples:
            break

    return {
        "num_common_samples": total,
        "num_saved": len(saved),
        "num_skipped_string_equal": skipped_equal_string,
        "num_skipped_correct": skipped_correct,
        "incorrect_criterion": incorrect_criterion if only_incorrect else None,
        "output_dir": output_dir,
        "saved_files": saved,
    }
