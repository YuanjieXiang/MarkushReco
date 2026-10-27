import itertools
import logging
import re
from typing import Dict, List, Optional, Set
from fastapi import APIRouter
from pydantic import BaseModel

from markushreco.api import assemble_compounds, cleanup_memory
from tools.pipeline_annotator.backend.adapters_impl.common import normalize_scaffold_cxsmiles
from tools.pipeline_annotator.backend.adapters_impl.compound import is_markush_scaffold
from tools.pipeline_annotator.backend.adapters_impl.markush_render import render_aligned_svg
from tools.pipeline_annotator.backend.deps import get_storage
from tools.pipeline_annotator.backend.schemas import StageName

router = APIRouter()
log = logging.getLogger(__name__)


class MarkushExpandRequest(BaseModel):
    session_id: Optional[str] = None
    task_id: Optional[str] = None
    core_smiles: Optional[str] = None
    substituents: Optional[Dict[str, List[str]]] = None
    limit: Optional[int] = 200
    mode: Optional[str] = "auto"  # "auto", "table_rows", "cartesian"


def _extract_table_data(doc_data: dict):
    """Extract explicit table rows and substituent sets from Stage 3 document OCR."""
    table_rows = []
    extracted_subs: Dict[str, Set[str]] = {}
    property_headers = []
    table_crop_path = ""

    if not doc_data or "regions" not in doc_data:
        return table_rows, extracted_subs, property_headers, table_crop_path

    for r in doc_data.get("regions", []):
        if r.get("category") == "table" and r.get("table_md"):
            if not table_crop_path and r.get("crop_path"):
                table_crop_path = r.get("crop_path")
            lines = [l.strip() for l in r["table_md"].split("\n") if l.strip().startswith("|")]
            if len(lines) < 3:
                continue

            header = [c.strip() for c in lines[0].split("|")[1:-1]]
            r_cols = {
                idx: col for idx, col in enumerate(header)
                if col.upper().startswith("R") or col.upper() in ("X", "Y", "Z", "AR", "HET")
            }
            non_r_cols = {idx: col for idx, col in enumerate(header) if idx not in r_cols and col}
            property_headers = [col for idx, col in sorted(non_r_cols.items()) if not any(
                k in col.lower() for k in ("no", "id", "compound", "example", "cmpd", "化合物", "序号", "编号")
            )]

            for row_line in lines[2:]:
                cells = [c.strip() for c in row_line.split("|")[1:-1]]
                if not any(cells):
                    continue

                r_vals = {}
                for c_idx, r_name in r_cols.items():
                    if c_idx < len(cells) and cells[c_idx]:
                        val = cells[c_idx]
                        r_vals[r_name] = val
                        extracted_subs.setdefault(r_name, set()).add(val)

                props = {}
                cid = None
                for c_idx, col_name in non_r_cols.items():
                    if c_idx < len(cells) and cells[c_idx]:
                        val = cells[c_idx]
                        if not cid and any(k in col_name.lower() for k in ("no", "id", "compound", "example", "cmpd", "化合物", "序号", "编号")):
                            cid = val
                        else:
                            props[col_name] = val

                if not cid:
                    cid = cells[0] if (len(cells) > 0 and 0 not in r_cols and cells[0]) else f"CMPD-{len(table_rows)+1:03d}"

                if r_vals:
                    table_rows.append({
                        "cmpd_id": cid,
                        "r_groups": r_vals,
                        "properties": props,
                        "row_idx": len(table_rows) + 1,
                    })

    return table_rows, extracted_subs, property_headers, table_crop_path


@router.post("/api/markush/expand")
def markush_expand_api(req: MarkushExpandRequest):
    try:
        from rdkit import Chem
        from rdkit.Chem import Descriptors, rdMolDescriptors
    except ImportError as e:
        return {"success": False, "error": f"RDKit is not installed: {e}", "compounds": [], "total": 0}

    core_smiles = req.core_smiles
    substituents = req.substituents or {}
    storage = None
    first_mol = None
    task_id = req.task_id if req else None

    try:
        storage = get_storage()
    except Exception:
        pass

    table_rows = []
    property_headers = []
    table_crop_path = ""

    if req.session_id and req.task_id and storage:
        task_id = req.task_id
        doc_data = (
            storage.load_stage_data(task_id, StageName.DOC_OCR.value, prefer_confirmed=True)
            or storage.load_stage_data(task_id, StageName.DOC.value, prefer_confirmed=True)
        )
        t_rows, extracted_subs, p_headers, t_crop = _extract_table_data(doc_data)
        table_rows = t_rows
        property_headers = p_headers
        table_crop_path = t_crop

        if extracted_subs and not substituents:
            substituents = {k: sorted(list(v)) for k, v in extracted_subs.items()}

        mol_data = storage.load_stage_data(task_id, StageName.MOL.value, prefer_confirmed=True)
        if mol_data and mol_data.get("molecules"):
            for m in mol_data["molecules"]:
                if m.get("is_scaffold") or m.get("role") == "scaffold" or is_markush_scaffold(m):
                    first_mol = m
                    break
            if not first_mol and extracted_subs:
                first_mol = mol_data["molecules"][0]
            if first_mol:
                core_smiles = first_mol.get("cxsmiles") or first_mol.get("smiles") or core_smiles

    if not core_smiles:
        return {
            "success": True, "compounds": [], "total": 0, "scaffold_info": None,
            "message": "No Markush core scaffold structure detected on current page (no R-group variable sites found).",
        }

    norm_core = normalize_scaffold_cxsmiles(core_smiles)
    core_mol = Chem.MolFromSmiles(norm_core) or Chem.MolFromSmiles(core_smiles) or Chem.MolFromSmarts(core_smiles)
    if core_mol is None:
        return {"success": False, "error": f"Invalid core SMILES: {core_smiles}", "compounds": [], "total": 0}

    core_svg = render_aligned_svg(core_smiles, core_mol=None, size=(220, 160))
    scaffold_info = {
        "core_id": first_mol.get("mol_id", "CORE_01") if first_mol else "CORE_01",
        "core_name": f"Core Scaffold ({first_mol.get('mol_id', 'CORE_01')})" if first_mol else "Core Scaffold",
        "core_smiles": core_smiles,
        "crop_path": first_mol.get("crop_path", "") if first_mol else "",
        "table_crop_path": table_crop_path,
        "svg": core_svg,
    }

    # Decide execution mode: table_rows (explicit rows) vs cartesian (combinatorial)
    selected_mode = req.mode or "cartesian"
    use_table_rows = (selected_mode == "table_rows" and len(table_rows) > 0)

    try:
        entries = []
        truncated = False
        total_combinations = len(table_rows)

        if use_table_rows and table_rows:
            effective_mode = "table_rows"
            max_limit = max(1, min(req.limit or 200, 1000))
            if len(table_rows) > max_limit:
                truncated = True
                entries = table_rows[:max_limit]
            else:
                entries = table_rows
        elif substituents:
            effective_mode = "cartesian"
            r_keys = sorted(substituents.keys(), key=lambda x: int(re.findall(r'\d+', x)[0]) if re.findall(r'\d+', x) else x)
            sub_val_lists = [substituents[k] for k in r_keys if substituents[k]]
            if not sub_val_lists or len(sub_val_lists) != len(r_keys):
                return {
                    "success": True, "compounds": [], "scaffolds": [scaffold_info],
                    "total": 0, "total_combinations": 0, "truncated": False, "mode": effective_mode
                }
            total_combinations = 1
            for lst in sub_val_lists:
                total_combinations *= len(lst)
            max_limit = max(1, min(req.limit or 200, 1000))
            truncated = total_combinations > max_limit
            combo_gen = itertools.product(*sub_val_lists)
            combos = list(itertools.islice(combo_gen, max_limit))
            for idx, combo in enumerate(combos):
                cid = f"CMPD-{idx+1:03d}"
                r_vals = {k: str(v) for k, v in zip(r_keys, combo)}
                entries.append({"cmpd_id": cid, "r_groups": r_vals, "properties": {}, "row_idx": idx + 1})
        else:
            effective_mode = "real_compounds"
            c_data = storage.load_stage_data(task_id, StageName.COMPOUND.value, prefer_confirmed=True) if storage and task_id else None
            real_derivs = []
            if c_data:
                for ms in c_data.get("markush_systems", []):
                    if ms.get("derivatives"):
                        real_derivs.extend(ms["derivatives"])
            if real_derivs:
                return {
                    "success": True,
                    "compounds": real_derivs,
                    "scaffolds": [scaffold_info],
                    "total": len(real_derivs),
                    "total_combinations": len(real_derivs),
                    "truncated": False,
                    "mode": effective_mode,
                }
            return {
                "success": True,
                "compounds": [],
                "scaffolds": [scaffold_info],
                "total": 0,
                "total_combinations": 0,
                "truncated": False,
                "mode": effective_mode,
                "message": "Current page contains no substituent table; displaying extracted discrete structures.",
            }

        assembled_list = assemble_compounds(
            norm_core,
            entries,
            generate_svg=False,  # We generate aligned/highlighted SVG below
        )

        compounds = []
        for orig_entry, item in zip(entries, assembled_list):
            cid = item.get("cmpd_id") or orig_entry.get("cmpd_id", "")
            smi = item.get("smiles", "")
            mw = item.get("molecular_weight")
            formula = item.get("molecular_formula", "")
            r_vals = item.get("r_groups", {}) or orig_entry.get("r_groups", {})
            props = orig_entry.get("properties", {})
            row_idx = orig_entry.get("row_idx")

            inchikey = ""
            svg = ""
            if smi:
                try:
                    mol = Chem.MolFromSmiles(smi)
                    if mol:
                        if not any(a.GetSymbol() == '*' for a in mol.GetAtoms()):
                            try:
                                inchikey = Chem.MolToInchiKey(mol) or ""
                            except Exception:
                                inchikey = ""
                        svg = render_aligned_svg(mol, core_mol=core_mol, size=(220, 160))
                except Exception as e:
                    log.debug("SVG/InChIKey render failed for %s: %s", cid, e)

            compounds.append({
                "id": cid, "cmpd_id": cid, "smiles": smi, "expanded_smiles": smi,
                "inchikey": inchikey, "formula": formula, "mw": round(float(mw), 2) if mw else 0.0,
                "r_groups": r_vals, "properties": props, "row_idx": row_idx,
                "svg": svg, "svg_2d": svg, "valid": item.get("valid", True),
            })

        warning_msg = (
            f"Total compounds exceed interactive limit ({total_combinations}). Displaying first {len(compounds)} compounds."
            if truncated else None
        )

        return {
            "success": True, "compounds": compounds, "scaffolds": [scaffold_info],
            "total": len(compounds), "total_combinations": total_combinations,
            "truncated": truncated, "mode": effective_mode, "has_table_rows": len(table_rows) > 0,
            "property_headers": property_headers, "warning": warning_msg,
        }
    except Exception as e:
        log.exception(f"Markush expansion failed: {e}")
        return {"success": False, "error": str(e), "compounds": [], "scaffolds": [scaffold_info], "total": 0}
    finally:
        cleanup_memory()


class MarkushExtractStructuredRequest(BaseModel):
    task_id: Optional[str] = None
    region_id: Optional[int] = None
    category: str = "table"
    content: Optional[object] = None
    text: Optional[str] = None
    table_md: Optional[str] = None
    table_html: Optional[str] = None
    rows: Optional[List[List[str]]] = None
    linked_mol_id: Optional[str] = None
    scaffold_cxsmiles: Optional[str] = None
    r_symbols: Optional[List[str]] = None
    use_llm: bool = False


@router.post("/api/markush/extract-structured")
def extract_structured_markush_api(req: MarkushExtractStructuredRequest):
    """Extract structured Markush derivative entries (compound_id -> r_groups/repeat counts) via rule or LLM."""
    from markushreco.api import extract_substituents
    from markushreco.substituent_extraction.schemas import SubstituentTableEntry
    from tools.pipeline_annotator.backend.adapters_impl.compound import (
        extract_scaffold_variation_symbols,
        parse_label_r_definitions,
    )
    from tools.pipeline_annotator.backend.adapters_impl.markush_render import extract_repeating_units

    scaffold_cx = (req.scaffold_cxsmiles or "").strip()
    r_symbols: List[str] = list(req.r_symbols or [])
    try:
        storage = get_storage()
        if req.task_id and req.linked_mol_id and storage:
            mol_data = storage.load_stage_data(req.task_id, StageName.MOL.value, prefer_confirmed=True) or {}
            target_mid = req.linked_mol_id.strip().upper()
            for idx_m, m in enumerate(mol_data.get("molecules", [])):
                mid = (m.get("mol_id") or f"MOL_{idx_m:02d}").upper()
                if mid == target_mid:
                    if not scaffold_cx:
                        scaffold_cx = (m.get("cxsmiles") or m.get("smiles") or "").strip()
                    for ru in extract_repeating_units(m, scaffold_cx):
                        sub = (ru.get("subscript") or "").strip()
                        if sub and re.match(r"^[A-Za-z]\d*$", sub) and sub not in r_symbols:
                            r_symbols.append(sub)
                    break
    except Exception as e_ctx:
        log.debug("extract-structured context lookup warning: %s", e_ctx)

    if scaffold_cx:
        for sym in extract_scaffold_variation_symbols(scaffold_cx):
            if sym not in r_symbols:
                r_symbols.append(sym)

    target = req.content
    if target is None:
        if req.category == "table":
            target = req.rows if (isinstance(req.rows, list) and len(req.rows) >= 2) else (req.table_md or req.table_html or "")
        else:
            target = req.text or ""
    if target is None or (isinstance(target, str) and not target.strip()):
        return {"success": True, "strategy": "llm" if req.use_llm else "rule", "r_groups": r_symbols, "r_groups_detected": r_symbols, "entries": []}

    if req.use_llm:
        from markushreco.substituent_extraction.llm.factory import create_llm_client
        client = create_llm_client()
        if client is None or not getattr(client, "api_key", ""):
            return {
                "success": False,
                "error_code": "MISSING_API_KEY",
                "error": "未检测到有效的大模型 API 密钥 (OPENAI_API_KEY / DEEPSEEK_API_KEY / GEMINI_API_KEY)",
                "suggestion": "1. 请在系统设置或服务器环境变量中配置对应的大模型 API Key；\n2. 若无需大模型推理，可直接使用内置化学规则抽取。",
                "details": "Client creation returned None or empty api_key.",
                "r_groups": r_symbols, "r_groups_detected": r_symbols, "entries": [],
            }

    strategy = "llm_only" if req.use_llm else "rule_only"
    norm_scaf = normalize_scaffold_cxsmiles(scaffold_cx) if scaffold_cx else ""
    try:
        res = extract_substituents(
            target,
            scaffold_cxsmiles=norm_scaf or scaffold_cx,
            r_symbols=r_symbols or None,
            strategy=strategy,
        )
        entries_list = list(res.entries) if res and res.entries else []
        if not entries_list and req.category == "text" and isinstance(target, str):
            d_id, inline_r = parse_label_r_definitions(target)
            if inline_r:
                entries_list.append(SubstituentTableEntry(compound_id=d_id or "Deriv_01", r_groups=inline_r))

        r_keys = list(res.r_groups_detected) if (res and res.r_groups_detected) else []
        prop_keys = list(getattr(res, "properties_detected", [])) if res else []
        seen_keys = set(r_keys)
        seen_props = set(prop_keys)
        out_entries = []
        for ent in entries_list:
            norm_rg = ent.normalized_r_groups()
            for k in norm_rg.keys():
                if k not in seen_keys:
                    seen_keys.add(k)
                    r_keys.append(k)
            props_dict = dict(getattr(ent, "properties", {}) or {})
            for pk in props_dict.keys():
                if pk not in seen_props:
                    seen_props.add(pk)
                    prop_keys.append(pk)
            out_entries.append({
                "compound_id": str(ent.compound_id),
                "r_groups": norm_rg,
                "properties": props_dict,
                "notes": ent.notes or "",
            })
        if not r_keys and r_symbols:
            r_keys = list(r_symbols)

        return {
            "success": True,
            "strategy": "llm" if req.use_llm else "rule",
            "r_groups": r_keys,
            "r_groups_detected": r_keys,
            "properties": prop_keys,
            "properties_detected": prop_keys,
            "entries": out_entries,
            "corrected_scaffold": getattr(res, "corrected_scaffold", None) if res else None,
        }
    except Exception as e:
        log.warning("extract_structured_markush_api failed: %s", e)
        err_str = str(e)
        err_lower = err_str.lower()
        if any(w in err_lower for w in ["connect", "network", "unreachable", "timed out", "timeout", "proxy", "getaddrinfo", "dns"]):
            code = "NETWORK_ERROR"
            suggestion = "外网连接失败或超时。请检查服务器网络连通性、DNS 域名解析或 HTTP/HTTPS 代理配置。"
        elif any(w in err_lower for w in ["401", "unauthorized", "invalid api key", "authentication", "api_key"]):
            code = "AUTH_ERROR"
            suggestion = "API 密钥无效或未通过验证，请在系统设置中核查密钥是否有效或账户额度是否用尽。"
        elif "429" in err_lower or "rate limit" in err_lower:
            code = "RATE_LIMIT_ERROR"
            suggestion = "大模型调用频率超限或配额耗尽，请稍后再试。"
        else:
            code = "LLM_INFERENCE_ERROR"
            suggestion = "大模型服务调用异常，请检查模型名称与后端配置。"

        return {
            "success": False,
            "error_code": code,
            "error": f"大模型提取失败: {err_str}",
            "suggestion": suggestion,
            "details": f"{type(e).__name__}: {err_str}",
            "r_groups": r_symbols,
            "r_groups_detected": r_symbols,
            "entries": [],
        }

