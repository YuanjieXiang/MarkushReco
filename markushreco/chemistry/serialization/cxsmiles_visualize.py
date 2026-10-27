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
import sys
from collections import defaultdict
from textwrap import wrap

import matplotlib.gridspec as gridspec
import matplotlib.pyplot as plt
from matplotlib import colormaps, font_manager
from matplotlib.font_manager import FontProperties
from PIL import Image, ImageOps
from rdkit import Chem, RDLogger
from rdkit.Chem.Draw import rdMolDraw2D
import logging
logger = logging.getLogger(__name__)

from markushreco.chemistry.serialization.cxsmiles_tokenizer import CXSMILESTokenizer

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


_TOKENIZER = CXSMILESTokenizer()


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


def _drop_invalid_sections(cxsmiles, mol):
    """Prune out-of-bounds m: and Sg: sections to avoid segfaults in DrawMoleculeWithHighlights."""
    if "|" not in cxsmiles:
        return cxsmiles
    body = cxsmiles.split("|")[1]
    n_atoms = mol.GetNumAtoms()
    cleaned = cxsmiles
    for section in _TOKENIZER.parse_sections(body):
        section_ok = True
        if section.startswith("m:"):
            ms = _TOKENIZER.parse_m_section(section)
            indices = [ms[1]] + [idx for idx in ms[2:] if idx != "."]
            for idx in indices:
                try:
                    if int(idx) not in range(n_atoms):
                        section_ok = False
                        break
                except (TypeError, ValueError):
                    section_ok = False
                    break
        elif len(section) >= 2 and section[:2] == "Sg":
            sg = _TOKENIZER.parse_sg_section(section)
            for idx in sg[2:]:
                if idx in (",", "<atom_list_end>"):
                    if idx == "<atom_list_end>":
                        break
                    continue
                try:
                    if int(idx) not in range(n_atoms):
                        section_ok = False
                        break
                except (TypeError, ValueError):
                    section_ok = False
                    break
        if not section_ok:
            cleaned = cleaned.replace(section, "")
    return cleaned


def render_cxsmiles_to_image(cxsmiles, image_size=(700, 700), alpha=0.55,
                             show_atom_indices=True):
    """Render a single CXSMILES string into a 2D molecular depiction.

    Highlight conventions:
        - m: section colored uniformly (atom connector and candidate ring atoms)
        - Sg section colored uniformly (with Sg:label annotated on bonds)
        - R-groups ([*]) temporarily replaced with carbon while preserving atomLabel

    Returns placeholder image with diagnostic text on failure to keep grid aligned.
    """
    placeholder = Image.new("RGB", image_size, (245, 245, 245))
    if not cxsmiles:
        return _annotate_placeholder(placeholder, "<empty CXSMILES>")

    mol = _safe_parse_molecule(cxsmiles)
    if mol is None:
        return _annotate_placeholder(placeholder, "RDKit failed to parse CXSMILES")

    cxsmiles = _drop_invalid_sections(cxsmiles, mol)
    mol = _safe_parse_molecule(cxsmiles)
    if mol is None:
        return _annotate_placeholder(placeholder, "Parsing failed after cleaning")

    # Temporarily convert * to C so R-group atomLabel renders cleanly
    for atom in mol.GetAtoms():
        if atom.GetSymbol() == "*":
            atom.SetAtomicNum(6)

    if show_atom_indices:
        for atom in mol.GetAtoms():
            atom.SetProp("atomNote", str(atom.GetIdx()))

    palette = [(c[0], c[1], c[2], alpha) for c in colormaps["Accent"].colors]
    color_idx = 0
    highlights = defaultdict(list)

    # m: section
    if "|" in cxsmiles:
        for section in _TOKENIZER.parse_sections(cxsmiles.split("|")[1]):
            if not section.startswith("m:"):
                continue
            ms = _TOKENIZER.parse_m_section(section)
            connector = int(ms[1])
            ring_atoms = [int(idx) for idx in ms[2:] if idx != "."]
            color = palette[color_idx % len(palette)]
            highlights[connector].append(color)
            for r in ring_atoms:
                highlights[r].append(color)
            color_idx += 1

    # Sg section (using RDKit parsed SubstanceGroups)
    for sgroup in Chem.rdchem.GetMolSubstanceGroups(mol):
        color = palette[color_idx % len(palette)]
        for atom_idx in sgroup.GetAtoms():
            highlights[int(atom_idx)].append(color)
        sg_label = sgroup.GetProp("LABEL") if sgroup.HasProp("LABEL") else ""
        for bond_idx in sgroup.GetBonds():
            bond = mol.GetBondWithIdx(int(bond_idx))
            existing = bond.GetProp("bondNote") if bond.HasProp("bondNote") else ""
            bond.SetProp("bondNote", (existing + f" Sg:{sg_label}").strip())
        color_idx += 1

    try:
        drawer = rdMolDraw2D.MolDraw2DCairo(image_size[0], image_size[1])
        drawer.DrawMoleculeWithHighlights(mol, "", dict(highlights), {}, {}, {})
        drawer.FinishDrawing()
        png_bytes = drawer.GetDrawingText()
        img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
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
