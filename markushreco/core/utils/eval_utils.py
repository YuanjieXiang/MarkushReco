import logging
import os
import copy
import math
from collections import defaultdict
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from rdkit import Chem, DataStructs
from rdkit.Chem import rdFMCS, rdmolfiles
from rdkit.Chem.Draw import rdMolDraw2D
from markushreco.chemistry.serialization.cxsmiles_tokenizer import CXSMILESTokenizer

log = logging.getLogger(__name__)

# 定义全局宽松的 Sanitize 选项（关闭化合价检查，允许异常伪原子）
RELAXED_SANITIZE_OPTS = (
        Chem.SanitizeFlags.SANITIZE_ALL
        ^ Chem.SanitizeFlags.SANITIZE_KEKULIZE
        ^ Chem.SanitizeFlags.SANITIZE_FINDRADICALS
        ^ Chem.SanitizeFlags.SANITIZE_PROPERTIES
)


# ==========================================
# 提取自 markushgrapher 的核心辅助函数
# ==========================================
def robust_mol_from_smiles(smiles, remove_stereo=False, kekulize=True):
    """替代原有的 get_molecule_from_smiles"""
    parser_params = Chem.SmilesParserParams()
    parser_params.strictCXSMILES = False
    parser_params.sanitize = False
    parser_params.removeHs = False
    mol = Chem.MolFromSmiles(smiles, parser_params)
    if mol is None: return None

    try:
        Chem.SanitizeMol(mol, sanitizeOps=RELAXED_SANITIZE_OPTS)
        if kekulize:
            Chem.Kekulize(mol, clearAromaticFlags=True)
    except Exception:
        pass

    if remove_stereo:
        try:
            # 关键修复：关闭 RemoveHs 内置的强制化合价检查
            mol = Chem.RemoveHs(mol, sanitize=False)
        except Exception:
            # 如果脱氢依然失败，保留原分子结构以保证程序继续运行
            pass

    return mol

def replace_wildcards(cxsmiles, remove_stereo=True):
    """将通配符 * 替换为碳原子以进行基础指纹计算"""
    parser_params = Chem.SmilesParserParams()
    parser_params.sanitize = False
    parser_params.strictCXSMILES = False
    parser_params.removeHs = False
    m = Chem.MolFromSmiles(cxsmiles, parser_params)
    if m is None: return cxsmiles

    try:
        Chem.SanitizeMol(m, sanitizeOps=RELAXED_SANITIZE_OPTS)
    except (RuntimeError, ValueError) as e:
        log.debug("SanitizeMol relaxed failed in replace_wildcards: %s", e)
        m = Chem.MolFromSmiles(cxsmiles, parser_params)

    for atom in m.GetAtoms():
        if atom.GetAtomicNum() == 0:
            atom.SetAtomicNum(6)
            atom.SetIsotope(0)

    smiles = Chem.MolToSmiles(m)
    m2 = robust_mol_from_smiles(smiles, remove_stereo)
    if m2 is None:
        m = Chem.MolFromSmiles(cxsmiles, parser_params)
        smiles = Chem.MolToSmiles(m)
    return smiles


def compute_tanimoto_only(predicted_smiles, gt_smiles, remove_stereo=True):
    """提取的简化版分子质量计算 (仅计算 Tanimoto)"""
    if not predicted_smiles or not gt_smiles: return 0.0

    pred_mol = robust_mol_from_smiles(predicted_smiles, remove_stereo=remove_stereo, kekulize=True)
    gt_mol = robust_mol_from_smiles(gt_smiles, remove_stereo=remove_stereo, kekulize=True)

    if pred_mol is None or gt_mol is None: return 0.0

    # 关键修复：删除了这里的 if remove_stereo: Chem.RemoveHs(mol) 冗余代码
    # 因为 robust_mol_from_smiles 中已经安全地处理过脱氢了

    try:
        for bond in gt_mol.GetBonds(): bond.SetStereo(Chem.rdchem.BondStereo.STEREONONE)
        for bond in pred_mol.GetBonds(): bond.SetStereo(Chem.rdchem.BondStereo.STEREONONE)

        # 关键修复：将 PrepareMolForDrawing 移入 try 块内
        # 因为准备绘图的过程中 RDKit 也会进行芳香性及化合价的微调，可能会触发异常
        gt_mol = rdMolDraw2D.PrepareMolForDrawing(gt_mol, addChiralHs=False)
        pred_mol = rdMolDraw2D.PrepareMolForDrawing(pred_mol, addChiralHs=False)

        return DataStructs.FingerprintSimilarity(Chem.RDKFingerprint(gt_mol), Chem.RDKFingerprint(pred_mol))
    except Exception:
        # 如果预处理或指纹计算中由于极端不合法结构引发错误，直接返回相似度 0.0
        return 0.0


# ==========================================
# 核心 Markush 评估主逻辑 (逐片段处理)
# ==========================================

def compute_markush_prediction_quality(predicted_smiles, gt_smiles, remove_stereo=True):
    scores = {
        "tanimoto": 0.0,
        "valid": False,
        "r_labels": [], "m_sections": [], "sg_sections": [],
        "r": 0.0, "m": 0.0, "sg": 0.0,
        "num_fragments_gt": 0, "num_fragments_pred": 0,
        "num_fragments_equal": False,
        "cxsmi_equality": False,
    }
    if not predicted_smiles or not isinstance(predicted_smiles, str): return scores

    parser_params = Chem.SmilesParserParams()
    parser_params.strictCXSMILES = False
    parser_params.sanitize = False
    parser_params.removeHs = False

    predicted_molecule = Chem.MolFromSmiles(predicted_smiles, parser_params)
    gt_molecule = Chem.MolFromSmiles(gt_smiles, parser_params)
    if predicted_molecule is None or gt_molecule is None: return scores

    scores["valid"] = True

    gt_fragments_indices = Chem.GetMolFrags(gt_molecule)
    predicted_fragments_indices = Chem.GetMolFrags(predicted_molecule)
    scores["num_fragments_gt"] = len(gt_fragments_indices)
    scores["num_fragments_pred"] = len(predicted_fragments_indices)
    scores["num_fragments_equal"] = (scores["num_fragments_gt"] == scores["num_fragments_pred"])

    gt_rgroups = {}
    for i, atom in enumerate(gt_molecule.GetAtoms()):
        if atom.HasProp("atomLabel"): gt_rgroups[i] = atom.GetProp("atomLabel")

    for i, atom in enumerate(predicted_molecule.GetAtoms()):
        if atom.HasProp("atomLabel"): atom.SetAtomicNum(6)
    for i, atom in enumerate(gt_molecule.GetAtoms()):
        if atom.HasProp("atomLabel"): atom.SetAtomicNum(6)

    try:
        Chem.SanitizeMol(predicted_molecule, sanitizeOps=RELAXED_SANITIZE_OPTS)
        Chem.SanitizeMol(gt_molecule, sanitizeOps=RELAXED_SANITIZE_OPTS)
    except Exception as e:
        print(f"Warning: Aromatization sanitization failed: {e}")

    for i, atom in enumerate(predicted_molecule.GetAtoms()):
        if atom.HasProp("atomLabel"): atom.SetAtomicNum(0)
    for i, atom in enumerate(gt_molecule.GetAtoms()):
        if atom.HasProp("atomLabel"): atom.SetAtomicNum(0)

    predicted_fragments = []
    for f_idx in predicted_fragments_indices:
        f_mol = Chem.MolFromSmiles(rdmolfiles.MolFragmentToSmiles(predicted_molecule, atomsToUse=f_idx), parser_params)
        try:
            Chem.SanitizeMol(f_mol, sanitizeOps=RELAXED_SANITIZE_OPTS)
        except (RuntimeError, ValueError) as e:
            log.debug("SanitizeMol failed on predicted fragment: %s", e)
        predicted_fragments.append(f_mol)

    gt_fragments = []
    for f_idx in gt_fragments_indices:
        f_mol = Chem.MolFromSmiles(rdmolfiles.MolFragmentToSmiles(gt_molecule, atomsToUse=f_idx), parser_params)
        try:
            Chem.SanitizeMol(f_mol, sanitizeOps=RELAXED_SANITIZE_OPTS)
        except (RuntimeError, ValueError) as e:
            log.debug("SanitizeMol failed on gt fragment: %s", e)
        gt_fragments.append(f_mol)

    if not gt_fragments: return scores

    core_gt_idx = max(enumerate(gt_fragments), key=lambda m: m[1].GetNumAtoms())[0]
    core_backbone_size = gt_fragments[core_gt_idx].GetNumAtoms()
    fragments_total_size = sum(f.GetNumAtoms() for f in gt_fragments if f.GetNumAtoms() != core_backbone_size)

    fragments_mapping = defaultdict(list)
    fragments_indices_mapping = defaultdict(list)

    pred_frags_curr = copy.deepcopy(predicted_fragments)
    pred_frags_idx_curr = copy.deepcopy(predicted_fragments_indices)

    core_tanimoto = 0.0
    frag_tanimotos = []

    # 5. 逐个片段进行映射和 Tanimoto 计算
    for i_gt, gt_frag in enumerate(gt_fragments):
        if len(pred_frags_curr) == 0:
            selected_indices = []
        else:
            nb_atoms_found = []
            for pred_frag in pred_frags_curr:
                mcs = rdFMCS.FindMCS([pred_frag, gt_frag], timeout=5)
                nb_atoms_found.append(mcs.numAtoms)

            selected_indices = [i for i, j in enumerate(nb_atoms_found) if j == max(nb_atoms_found)]

            # 利用 R 基团进一步筛选最优匹配片段
            if len(selected_indices) > 1:
                remove_indices = []
                for r_idx, r_label in gt_rgroups.items():
                    if r_idx not in gt_fragments_indices[i_gt]: continue
                    for s_idx in selected_indices:
                        matched = False
                        for p_idx in pred_frags_idx_curr[s_idx]:
                            p_atom = predicted_molecule.GetAtomWithIdx(p_idx)
                            if p_atom.HasProp("atomLabel") and p_atom.GetProp("atomLabel").lower() == r_label.lower():
                                matched = True
                        if not matched: remove_indices.append(s_idx)
                selected_indices = [s for s in selected_indices if s not in remove_indices]
                if not selected_indices:
                    selected_indices = [np.argmin([len(pred_frags_idx_curr[s]) for s in
                                                   [i for i, j in enumerate(nb_atoms_found) if
                                                    j == max(nb_atoms_found)]])]

        sel_idx = selected_indices[0] if selected_indices else None

        pred_frag_smi = Chem.MolToSmiles(pred_frags_curr[sel_idx]) if sel_idx is not None else ""
        gt_frag_smi = Chem.MolToSmiles(gt_frag)

        pred_frag_smi_rep = replace_wildcards(pred_frag_smi, remove_stereo)
        gt_frag_smi_rep = replace_wildcards(gt_frag_smi, remove_stereo)

        frag_score = compute_tanimoto_only(pred_frag_smi_rep, gt_frag_smi_rep, remove_stereo)

        if gt_frag.GetNumAtoms() == core_backbone_size:
            core_tanimoto = frag_score
        else:
            frag_tanimotos.append(frag_score)

        if sel_idx is not None:
            fragments_mapping[i_gt].append(pred_frags_curr[sel_idx])
            fragments_indices_mapping[i_gt].append(pred_frags_idx_curr[sel_idx])

            pred_frags_curr = [f for i, f in enumerate(pred_frags_curr) if i != sel_idx]
            pred_frags_idx_curr = [f for i, f in enumerate(pred_frags_idx_curr) if i != sel_idx]

    # 加权计算总 Tanimoto
    frag_t_reduced = np.mean(frag_tanimotos) if frag_tanimotos else 0.0
    total_size = fragments_total_size + core_backbone_size
    if total_size > 0:
        scores["tanimoto"] = np.round(
            (frag_t_reduced * fragments_total_size + core_tanimoto * core_backbone_size) / total_size, 3)

    # 6. 生成全局原子映射字典 gt_to_pred_indices_mapping
    gt_to_pred_indices_mapping = defaultdict(list)
    for i_gt, gt_frag in enumerate(gt_fragments):
        for pred_frag, p_indices in zip(fragments_mapping.get(i_gt, []), fragments_indices_mapping.get(i_gt, [])):
            mcs = rdFMCS.FindMCS([pred_frag, gt_frag], timeout=3)
            if not mcs.smartsString: continue
            mcs_mol = Chem.MolFromSmarts(mcs.smartsString)
            if not mcs_mol: continue

            try:
                Chem.SanitizeMol(gt_frag, sanitizeOps=RELAXED_SANITIZE_OPTS)
                Chem.SanitizeMol(pred_frag, sanitizeOps=RELAXED_SANITIZE_OPTS)
            except (RuntimeError, ValueError) as e:
                log.debug("SanitizeMol failed during MCS mapping: %s", e)

            gt_matches = gt_frag.GetSubstructMatches(mcs_mol, uniquify=False, maxMatches=32)
            pred_matches = pred_frag.GetSubstructMatches(mcs_mol, uniquify=False, maxMatches=32)

            gt_f_indices = gt_fragments_indices[i_gt]
            for gt_m in gt_matches:
                for pred_m in pred_matches:
                    for local_p, local_g in zip(pred_m, gt_m):
                        if local_g < len(gt_f_indices) and local_p < len(p_indices):
                            m_g = gt_f_indices[local_g]
                            m_p = p_indices[local_p]
                            if m_p not in gt_to_pred_indices_mapping[m_g]:
                                gt_to_pred_indices_mapping[m_g].append(m_p)

    # 7. 测试 R 基团
    gt_map_r = copy.deepcopy(gt_to_pred_indices_mapping)
    for i, r_label in gt_rgroups.items():
        correct = False
        if i in gt_map_r:
            for j in gt_map_r[i]:
                r_atom = predicted_molecule.GetAtomWithIdx(j)
                if r_atom.HasProp("atomLabel") and r_atom.GetProp("atomLabel").lower() == r_label.lower():
                    correct = True
                    gt_map_r = {k: [idx for idx in v if idx != j] for k, v in gt_map_r.items()}
                    break
        scores["r_labels"].append(correct)

    # 8. 测试 m-sections (多中心附着点)
    tokenizer = CXSMILESTokenizer()

    def get_m_sections(smi):
        sec_list = []
        if len(smi.split("|")) > 1:
            for s in tokenizer.parse_sections(smi.split("|")[1]):
                if s.startswith("m:"):
                    m_sec = tokenizer.parse_m_section(s)
                    sec_list.append(
                        {"ring_atoms": [int(idx) for idx in m_sec[2:] if idx != "."], "atom_connector": int(m_sec[1])})
        return sec_list

    m_sec_gt = get_m_sections(gt_smiles)
    m_sec_pred = get_m_sections(predicted_smiles)

    gt_map_m = copy.deepcopy(gt_to_pred_indices_mapping)
    for m_gt in m_sec_gt:
        correct = False
        for m_pred in m_sec_pred:
            conn_ok = (m_gt["atom_connector"] in gt_map_m) and (
                        m_pred["atom_connector"] in gt_map_m[m_gt["atom_connector"]])
            rings_ok = all(any(p in m_pred["ring_atoms"] for p in gt_map_m.get(g, [])) for g in m_gt["ring_atoms"])
            if conn_ok and rings_ok:
                correct = True
                gt_map_m = {k: [idx for idx in v if idx != m_pred["atom_connector"]] for k, v in gt_map_m.items()}
                break
        scores["m_sections"].append(correct)

    # 9. 测试 Sg-sections (聚合物或物质组)
    gt_map_sg = copy.deepcopy(gt_to_pred_indices_mapping)
    gt_sgroups = Chem.rdchem.GetMolSubstanceGroups(gt_molecule)
    pred_sgroups = Chem.rdchem.GetMolSubstanceGroups(predicted_molecule)

    # === 调试信息已移除以保证批量评估稳定 ===
    # print(f"GT SGroups 数量: {len(gt_sgroups)} | Pred SGroups 数量: {len(pred_sgroups)}")
    # =================================================

    for gt_sg in gt_sgroups:
        correct = False
        # 正确提取 GT 原子索引列表
        gt_atoms = list(gt_sg.GetAtoms())
        gt_label = gt_sg.GetProp("LABEL") if gt_sg.HasProp("LABEL") else None

        for pred_sg in pred_sgroups:
            # 转换为集合方便后续做 `in` 判断
            pred_atoms = set(list(pred_sg.GetAtoms()))
            pred_label = pred_sg.GetProp("LABEL") if pred_sg.HasProp("LABEL") else None

            # 匹配条件 1: Sg 包含的原子数量必须一致，且 LABEL (如 'm', 'n') 必须一致
            if len(pred_atoms) == len(gt_atoms) and pred_label == gt_label:

                # 匹配条件 2: 检查底层 MCS 原子映射
                # 对于 GT Sg 中的每一个原子 g，它在 pred 中的映射池 gt_map_sg.get(g, []) 中
                # 是否有至少一个原子 p 存在于 pred_atoms 中？
                if all(any(p in pred_atoms for p in gt_map_sg.get(g, [])) for g in gt_atoms):
                    correct = True
                    # 匹配成功后，从全局映射中剔除这部分已匹配的预测原子，防止一个 Pred Sg 被匹配多次
                    gt_map_sg = {k: [idx for idx in v if idx not in pred_atoms] for k, v in gt_map_sg.items()}
                    break

        scores["sg_sections"].append(correct)

    # 10. 汇总计算
    scores["r"] = np.round(np.mean(scores["r_labels"]), 3) if scores["r_labels"] else (None if not gt_rgroups else 0.0)
    scores["m"] = np.round(np.mean(scores["m_sections"]), 3) if scores["m_sections"] else (
        None if not m_sec_gt else 0.0)
    scores["sg"] = np.round(np.mean(scores["sg_sections"]), 3) if scores["sg_sections"] else (
        None if not gt_sgroups else 0.0)

    if (((scores["r"] == 1.0) or (scores["r"] is None)) and
            ((scores["m"] == 1.0) or (scores["m"] is None)) and
            ((scores["sg"] == 1.0) or (scores["sg"] is None)) and
            scores["num_fragments_equal"] and
            (scores["tanimoto"] >= 0.99)):
        scores["cxsmi_equality"] = True

    return scores


# ==========================================
# 您的评估与数据处理框架 (保持不变，已接入新逻辑)
# ==========================================

def calculate_average_metrics(results_list):
    summary = {}
    total_samples = len(results_list)
    if total_samples == 0: return summary

    summary['valid_rate'] = np.mean([r['valid'] for r in results_list])
    summary['num_fragments_equal_rate'] = np.mean([r['num_fragments_equal'] for r in results_list])
    summary['cxsmi_equality_rate'] = np.mean([r['cxsmi_equality'] for r in results_list])
    summary['tanimoto_avg'] = np.mean([r['tanimoto'] for r in results_list])

    for key in ['r', 'm', 'sg']:
        valid_vals = [r[key] for r in results_list if r[key] is not None]
        summary[f'{key}_avg'] = np.mean(valid_vals) if valid_vals else 0.0

    return summary


def plot_metrics_comparison(summary1, summary2, model1_name, model2_name, output_path="metrics_comparison.png"):
    labels = ['Valid Rate', 'Tanimoto Avg', 'Fragments Equal', 'R-group Avg', 'M-section Avg', 'Sg-section Avg',
              'Overall Exact']
    y1 = [summary1['valid_rate'], summary1['tanimoto_avg'], summary1['num_fragments_equal_rate'], summary1['r_avg'],
          summary1['m_avg'], summary1['sg_avg'], summary1['cxsmi_equality_rate']]
    y2 = [summary2['valid_rate'], summary2['tanimoto_avg'], summary2['num_fragments_equal_rate'], summary2['r_avg'],
          summary2['m_avg'], summary2['sg_avg'], summary2['cxsmi_equality_rate']]

    x = np.arange(len(labels))
    width = 0.35

    fig, ax = plt.subplots(figsize=(12, 6))
    rects1 = ax.bar(x - width / 2, y1, width, label=model1_name, color='#1f77b4')
    rects2 = ax.bar(x + width / 2, y2, width, label=model2_name, color='#ff7f0e')

    ax.set_ylabel('Scores (0.0 - 1.0)')
    ax.set_title('Markush Core Metrics Comparison')
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=15)
    ax.legend()
    ax.set_ylim(0, 1.1)

    ax.bar_label(rects1, fmt='%.3f', padding=3)
    ax.bar_label(rects2, fmt='%.3f', padding=3)

    fig.tight_layout()
    plt.savefig(output_path, dpi=300)
    print(f"\n[+] 指标对比图已保存至: {output_path}")


def evaluate_models(gt_file, pred1_file, pred2_file):
    print("正在加载数据...")
    gt_file = gt_file if gt_file.endswith('.csv') else f"{gt_file}.csv"
    pred1_file = pred1_file if pred1_file.endswith('.csv') else f"{pred1_file}.csv"
    pred2_file = pred2_file if pred2_file.endswith('.csv') else f"{pred2_file}.csv"

    df_gt = pd.read_csv(gt_file)[['image_name', 'cxsmiles']].rename(columns={'cxsmiles': 'gt_smiles'})
    df_pred1 = pd.read_csv(pred1_file)[['image_name', 'cxsmiles']].rename(columns={'cxsmiles': 'pred1_smiles'})
    df_pred2 = pd.read_csv(pred2_file)[['image_name', 'cxsmiles']].rename(columns={'cxsmiles': 'pred2_smiles'})

    df = pd.merge(df_gt, df_pred1, on='image_name', how='inner')
    df = pd.merge(df, df_pred2, on='image_name', how='inner')

    print(f"数据合并完毕，共需评估 {len(df)} 张图像。")

    model1_results = []
    model2_results = []
    detailed_records = []

    for idx, row in df.iterrows():
        image_name = row['image_name']
        gt_smi = row['gt_smiles']
        pred1_smi = row['pred1_smiles']
        pred2_smi = row['pred2_smiles']

        # 使用提取的官方核心评估函数
        res1 = compute_markush_prediction_quality(pred1_smi, gt_smi)
        res2 = compute_markush_prediction_quality(pred2_smi, gt_smi)

        model1_results.append(res1)
        model2_results.append(res2)

        record = {'image_name': image_name, 'gt_smiles': gt_smi, 'pred1_smiles': pred1_smi, 'pred2_smiles': pred2_smi}
        for k, v in res1.items(): record[f'm1_{k}'] = v
        for k, v in res2.items(): record[f'm2_{k}'] = v
        detailed_records.append(record)

    df_details = pd.DataFrame(detailed_records)
    df_details.to_csv(os.path.join(save_dir, "detailed_evaluation_results.csv"), index=False)
    print(f"\n[+] 详细对比结果已保存至: {save_dir} detailed_evaluation_results.csv")

    summary1 = calculate_average_metrics(model1_results)
    summary2 = calculate_average_metrics(model2_results)

    df_summary = pd.DataFrame([summary1, summary2], index=['MarkushReco_USPTO_Results', 'MarkushGrapher_USPTO_Output'])
    df_summary.to_csv(os.path.join(save_dir, "summary_metrics.csv"))
    print(f"[+] 汇总指标结果已保存至: {save_dir} summary_metrics.csv")
    print("\n==== 汇总指标概览 ====")
    print(df_summary.T)

    plot_metrics_comparison(summary1, summary2, model1_name="MarkushReco", model2_name="MarkushGrapher",
                            output_path=os.path.join(save_dir, "metrics_comparison_bar.png"))


if __name__ == "__main__":
    from pathlib import Path
    repo_root = next((p for p in Path(__file__).resolve().parents if (p / "markushreco").is_dir()), Path(__file__).resolve().parents[3])
    base_dir = str(repo_root / "experiments")
    save_dir = os.path.join(base_dir, r"run\eval")
    os.makedirs(save_dir, exist_ok=True)
    GT_CSV, PRED1_CSV, PRED2_CSV = (
        os.path.join(base_dir, "uspto_markush_gt.csv"),
        os.path.join(base_dir, r"run\markushreco_uspto_output.csv"),
        os.path.join(base_dir, r"run\markushgrapher_uspto_output.csv"),
    )
    if os.path.exists(GT_CSV) and os.path.exists(PRED1_CSV) and os.path.exists(PRED2_CSV):
        evaluate_models(GT_CSV, PRED1_CSV, PRED2_CSV)
    else:
        print("错误: 找不到指定的 CSV 文件，请检查运行目录下是否存在这三个文件。")