"""CXSMILES 可视化对比工具

参考自 MarkushGrapher 的 `display_markush` / `display_eval_sample` 实现，
用于将"识别预测"与"真值(GT)"两条 CXSMILES 字符串渲染为分子结构图后并排展示，
帮助用户在肉眼难以分辨字符差异时通过图像直接比较结构差异。

主要 API:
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

from markushreco.chemistry.serialization.cxsmiles_tokenizer import CXSMILESTokenizer

RDLogger.DisableLog("rdApp.*")


# ------------------------------------------------------------------------------
# 字体: 用 FontProperties 显式挂到每个 Text，避免被全局 rcParams 篡改后再次出现方块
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
    return FontProperties()  # 兜底, 不一定包含 CJK 字形


_CJK_FP = _resolve_cjk_fontproperties()
_CJK_FP_BOLD = FontProperties(fname=_CJK_FP.get_file(), weight="bold") \
    if _CJK_FP.get_file() else FontProperties(weight="bold")

# 同步设置 rcParams 让没有显式传 fontproperties 的文本也能落到 CJK 字体
plt.rcParams["font.sans-serif"] = [_CJK_FP.get_name()] + _CJK_FONT_CANDIDATES
plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["axes.unicode_minus"] = False


_TOKENIZER = CXSMILESTokenizer()


def _safe_parse_molecule(cxsmiles):
    """宽松地把 CXSMILES 解析为 RDKit Mol，失败返回 None"""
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
            except Exception:
                pass
        return mol
    except Exception:
        return None


def _drop_invalid_sections(cxsmiles, mol):
    """剔除那些原子下标越界的 m: / Sg: 段，避免 DrawMoleculeWithHighlights 触发 segfault。"""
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
    """将单条 CXSMILES 字符串渲染为分子结构图

    高亮约定:
        - m: 段同色 (atom_connector 与对应环原子)
        - Sg 段同色 (并在键上注释 Sg:label)
        - R 基团 ([*]) 临时替换为碳并保留 atomLabel 注释

    解析失败时返回带提示文字的占位图，便于在网格中保持布局对齐。
    """
    placeholder = Image.new("RGB", image_size, (245, 245, 245))
    if not cxsmiles:
        return _annotate_placeholder(placeholder, "<empty CXSMILES>")

    mol = _safe_parse_molecule(cxsmiles)
    if mol is None:
        return _annotate_placeholder(placeholder, "RDKit 无法解析此 CXSMILES")

    cxsmiles = _drop_invalid_sections(cxsmiles, mol)
    mol = _safe_parse_molecule(cxsmiles)
    if mol is None:
        return _annotate_placeholder(placeholder, "清理后仍无法解析")

    # 临时把 * 改为 C，让 R 基团 atomLabel 可以正常绘制
    for atom in mol.GetAtoms():
        if atom.GetSymbol() == "*":
            atom.SetAtomicNum(6)

    if show_atom_indices:
        for atom in mol.GetAtoms():
            atom.SetProp("atomNote", str(atom.GetIdx()))

    palette = [(c[0], c[1], c[2], alpha) for c in colormaps["Accent"].colors]
    color_idx = 0
    highlights = defaultdict(list)

    # m: 段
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

    # Sg 段 (使用 RDKit 自身解析的 SubstanceGroups)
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
        return _annotate_placeholder(placeholder, f"绘图失败: {exc}")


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
    """尝试调用项目内 eval_utils 计算关键指标；失败时返回空 dict。

    eval_utils.compute_markush_prediction_quality 会打印大量调试信息，
    在 Windows 默认 GBK 终端下还会出现乱码，此处统一吞掉。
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
    """判定一条预测是否"错"。默认采用最严格的 cxsmi_equality。

    Args:
        criterion: 可选 'cxsmi_equality' / 'string_equality' / 'inchi_equality' /
                   'tanimoto1' 等 compute_markush_prediction_quality 输出键。
                   特别地, 当无法解析或字符串解析失败时也算作 incorrect。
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
        # eval_utils 对某些键 (r/m/sg) 在 GT 不含该结构时返回 None,
        # 但 cxsmi_equality 应该总有值; 这里保守地视为 incorrect 以便人工核查。
        return True
    return not bool(val)


def compare_cxsmiles_pair(gt_cxsmiles, pred_cxsmiles, title="", image_size=(700, 700),
                          compute_scores=True, max_chars_per_line=90):
    """生成 GT vs 预测的并排对比图。返回 matplotlib Figure。"""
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
        info_lines.append(f"样本: {title}")

    info_lines.append("GT CXSMILES:")
    info_lines.extend(wrap(gt_cxsmiles or "<空>", max_chars_per_line))
    info_lines.append("")
    info_lines.append("Pred CXSMILES:")
    info_lines.extend(wrap(pred_cxsmiles or "<空>", max_chars_per_line))

    if compute_scores:
        info_lines.append("")
        scores = _try_compute_scores(gt_cxsmiles, pred_cxsmiles)
        info_lines.append("评估指标: " + ", ".join(
            f"{k}={v}" for k, v in scores.items()
        ))

    ax_text.text(0.01, 0.98, "\n".join(info_lines),
                 ha="left", va="top", fontsize=11,
                 fontproperties=_CJK_FP, parse_math=False)
    ax_text.axis("off")

    fig.tight_layout()
    return fig


def _load_csv(path):
    """读取 image_name / cxsmiles 两列 CSV 为 dict，兼容 BOM 与列名大小写。"""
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
            raise ValueError(f"CSV {path} 缺少 image_name 或 cxsmiles 列, 表头: {header}")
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
    """批量生成 GT vs 预测的对比图，保存到 output_dir。

    Args:
        gt_csv:        含 image_name / cxsmiles 的真值 CSV 路径
        pred_csv:      含 image_name / cxsmiles 的预测 CSV 路径
        output_dir:    输出目录，会自动创建
        max_samples:   最多导出多少个样本，None 表示全部命中的样本
        only_mismatches:  True 时只导出 CXSMILES 字符串不相等的样本 (粗筛)
        only_incorrect:   True 时调用 eval_utils 做语义比较，只导出"识别错误"的样本
                          (默认基于 cxsmi_equality, 比 only_mismatches 更严格、更贴近"识别错")
        incorrect_criterion: only_incorrect=True 时的判错依据键名
        image_size:    单侧渲染分辨率
        compute_scores: 是否调用 eval_utils 计算指标并写在图上
        filename_prefix: 输出文件名前缀
        verbose:        是否打印进度

    Returns:
        dict: 包含统计信息与输出文件列表。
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
                print(f"  [{i}/{total}] 已扫描, 当前正确 {skipped_correct}, 错误待画 {len(saved)}")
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
