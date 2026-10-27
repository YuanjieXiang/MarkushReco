# -*- coding: utf-8 -*-
"""Chemical Table & Substituent Extraction Engine.

Hybrid architecture:
  1. Fast Path: RuleSubstituentExtractor (sub-millisecond deterministic extraction)
  2. Fallback Path: LLM extraction for complex, noisy, or low-confidence documents
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, List, Optional, Union

from markushreco.substituent_extraction.llm.base import BaseLLMClient, LLMError
from markushreco.substituent_extraction.llm.factory import create_llm_client
from markushreco.substituent_extraction.preprocessor import ChemicalTextTablePreprocessor
from markushreco.substituent_extraction.rules import RuleSubstituentExtractor
from markushreco.substituent_extraction.schemas import SubstituentExtractionResult, SubstituentTableEntry
from markushreco.vision.document.schema import Compound, StructuredTable

log = logging.getLogger(__name__)

_PROMPT_DIR = Path(__file__).resolve().parent / "llm" / "prompts"


def _heal_cxsmiles_syntax(cxsmiles: str, target_r_symbols: Optional[List[str]] = None) -> str:
    """Heal common OCR and syntax corruptions in ChemAxon CXSMILES extension blocks."""
    if not cxsmiles or "|" not in cxsmiles:
        return cxsmiles
    import re
    cxsmiles = re.sub(r"(?<=[|,])Sg:m:", "m:", cxsmiles)
    cxsmiles = re.sub(r"Sg:n1(?=[:|,])", "Sg:n", cxsmiles)
    cxsmiles = re.sub(r",+\|", "|", cxsmiles)

    if target_r_symbols:
        for sym in target_r_symbols:
            s_up = sym.upper()
            if s_up == "R8":
                cxsmiles = re.sub(r'(?<=[$|;])Rg(?=[;$|])', 'R8', cxsmiles)
            elif s_up == "R1":
                cxsmiles = re.sub(r'(?<=[$|;])Rl(?=[;$|])', 'R1', cxsmiles)
    return cxsmiles


def _validate_and_heal_scaffold(
    original_scaffold: Optional[str],
    candidate_scaffold: Optional[str],
) -> Optional[str]:
    """Validate candidate CXSMILES against the original scaffold graph."""
    if not candidate_scaffold:
        return _heal_cxsmiles_syntax(original_scaffold) if original_scaffold else None

    healed_cand = _heal_cxsmiles_syntax(candidate_scaffold.strip())
    try:
        from rdkit import Chem
        params = Chem.SmilesParserParams()
        params.sanitize = False
        params.removeHs = False
        params.strictCXSMILES = False

        mol_cand = Chem.MolFromSmiles(healed_cand, params)
        if mol_cand is None:
            return _heal_cxsmiles_syntax(original_scaffold) if original_scaffold else None

        if original_scaffold:
            mol_orig = Chem.MolFromSmiles(original_scaffold, params)
            if mol_orig is not None:
                if mol_orig.GetNumAtoms() == mol_cand.GetNumAtoms():
                    return healed_cand

                orig_base = original_scaffold.split("|")[0].strip()
                cand_base = healed_cand.split("|")[0].strip()
                if orig_base.replace("*", "") == cand_base.replace("*", "") and "|" in healed_cand:
                    cand_ext = healed_cand.split("|")[1].strip()
                    spliced = f"{orig_base} |{cand_ext}|"
                    mol_spliced = Chem.MolFromSmiles(spliced, params)
                    if mol_spliced is not None and mol_spliced.GetNumAtoms() == mol_orig.GetNumAtoms():
                        return spliced
                return _heal_cxsmiles_syntax(original_scaffold)

        return healed_cand
    except Exception as e:
        log.debug("Scaffold validation fallback (%s)", e)
        return _heal_cxsmiles_syntax(original_scaffold) if original_scaffold else None


class SubstituentExtractor:
    """Hybrid Chemical Substituent Extractor (Rule First + LLM Fallback)."""

    def __init__(
        self,
        client: Optional[BaseLLMClient] = None,
        preprocessor: Optional[ChemicalTextTablePreprocessor] = None,
        prompt_dir: Optional[Union[str, Path]] = None,
        strategy: str = "rule_only",  # "rule_only" default in test phase | "hybrid" | "llm_only"
        rule_min_confidence: float = 0.85,
    ):
        import os
        use_llm_env = os.environ.get("MARKUSH_USE_LLM", "0").lower() in ("1", "true", "yes")
        if not use_llm_env and client is None and strategy not in ("llm_only",):
            strategy = "rule_only"

        self.strategy = strategy
        self.client = client if client is not None else (create_llm_client() if strategy != "rule_only" else None)
        self.preprocessor = preprocessor or ChemicalTextTablePreprocessor()
        self.rule_extractor = RuleSubstituentExtractor(preprocessor=self.preprocessor)
        self.prompt_dir = Path(prompt_dir) if prompt_dir else _PROMPT_DIR
        self.rule_min_confidence = rule_min_confidence

    def _render_template(self, template: str, **kwargs: Any) -> str:
        rendered = template
        for k, v in kwargs.items():
            rendered = rendered.replace(f"{{{k}}}", str(v) if v is not None else "")
        return rendered

    def extract_from_text(
        self,
        text: str,
        scaffold_cxsmiles: Optional[str] = None,
        r_symbols: Optional[List[str]] = None,
    ) -> SubstituentExtractionResult:
        """Extract structured substituents from free text or footnote lines."""
        if not text or not text.strip():
            return SubstituentExtractionResult()

        # Tier 1: Try Rule Extraction Fast-Path
        if self.strategy in ("hybrid", "rule_only"):
            rule_res, conf, reason = self.rule_extractor.extract_from_text(
                text=text,
                expected_r_symbols=r_symbols,
                scaffold_cxsmiles=scaffold_cxsmiles,
            )
            if conf >= self.rule_min_confidence and rule_res.entries:
                log.info("[SubstituentExtractor] Rule fast-path success: %s", reason)
                if scaffold_cxsmiles:
                    rule_res.scaffold_context = scaffold_cxsmiles
                    rule_res.corrected_scaffold = _heal_cxsmiles_syntax(
                        scaffold_cxsmiles,
                        target_r_symbols=r_symbols or rule_res.r_groups_detected,
                    )
                self._normalize_result_keys(rule_res)
                return rule_res

            log.info("[SubstituentExtractor] Rule confidence insufficient (%.2f < %.2f: %s). Falling back.",
                     conf, self.rule_min_confidence, reason)
            if self.strategy == "rule_only":
                return rule_res

        # Tier 2: LLM Fallback Path
        cleaned_text = self.preprocessor.clean_text(text)
        if self.client is not None and self.strategy in ("hybrid", "llm_only"):
            try:
                template = self._get_template("compound_extraction.txt")
                prompt = self._render_template(
                    template,
                    scaffold_cxsmiles=scaffold_cxsmiles or "N/A",
                    scaffold_context=f"Scaffold CXSMILES: {scaffold_cxsmiles}" if scaffold_cxsmiles else "",
                    r_symbols=", ".join(r_symbols) if r_symbols else "auto-detect",
                    expected_r_symbols=f"Expected R-groups: {', '.join(r_symbols)}" if r_symbols else "",
                    text_content=cleaned_text,
                    content=cleaned_text,
                )

                result = self.client.generate_structured(
                    prompt=prompt,
                    response_schema=SubstituentExtractionResult,
                    system_instruction="You are an expert chemical data extraction engine. Output pure JSON.",
                )
                if scaffold_cxsmiles:
                    result.scaffold_context = scaffold_cxsmiles
                    result.corrected_scaffold = _validate_and_heal_scaffold(
                        original_scaffold=scaffold_cxsmiles,
                        candidate_scaffold=result.corrected_scaffold,
                    )
                self._normalize_result_keys(result)
                if result.entries:
                    log.info("[SubstituentExtractor] LLM fallback succeeded (%d entries).", len(result.entries))
                    return result
            except Exception as e:
                log.warning("[SubstituentExtractor] LLM fallback failed: %s", e)
                if self.strategy == "llm_only":
                    raise e

        # Fallback to rule result if LLM unavailable or errored
        rule_res, _, _ = self.rule_extractor.extract_from_text(text, r_symbols, scaffold_cxsmiles)
        if scaffold_cxsmiles:
            rule_res.scaffold_context = scaffold_cxsmiles
            rule_res.corrected_scaffold = _heal_cxsmiles_syntax(
                scaffold_cxsmiles,
                target_r_symbols=r_symbols or rule_res.r_groups_detected,
            )
        self._normalize_result_keys(rule_res)
        return rule_res

    def extract_from_table(
        self,
        rows: List[List[str]],
        scaffold_cxsmiles: Optional[str] = None,
        r_symbols: Optional[List[str]] = None,
    ) -> SubstituentExtractionResult:
        """Extract structured substituents from 2D table cell grid."""
        if not rows:
            return SubstituentExtractionResult()

        # Tier 1: Try Rule Extraction Fast-Path
        if self.strategy in ("hybrid", "rule_only"):
            rule_res, conf, reason = self.rule_extractor.extract_from_table(
                rows=rows,
                expected_r_symbols=r_symbols,
                scaffold_cxsmiles=scaffold_cxsmiles,
            )
            if conf >= self.rule_min_confidence and rule_res.entries:
                log.info("[SubstituentExtractor] Table rule fast-path success: %s", reason)
                if scaffold_cxsmiles:
                    rule_res.scaffold_context = scaffold_cxsmiles
                    rule_res.corrected_scaffold = _heal_cxsmiles_syntax(
                        scaffold_cxsmiles,
                        target_r_symbols=r_symbols or rule_res.r_groups_detected,
                    )
                self._normalize_result_keys(rule_res)
                return rule_res

            log.info("[SubstituentExtractor] Table rule confidence insufficient (%.2f < %.2f: %s). Falling back.",
                     conf, self.rule_min_confidence, reason)
            if self.strategy == "rule_only":
                return rule_res

        # Tier 2: LLM Fallback Path
        cleaned_rows = self.preprocessor.clean_table(rows)
        table_tsv = "\n".join("\t".join(cell for cell in row) for row in cleaned_rows)

        if self.client is not None and self.strategy in ("hybrid", "llm_only"):
            try:
                template = self._get_template("compound_extraction.txt")
                prompt = self._render_template(
                    template,
                    scaffold_cxsmiles=scaffold_cxsmiles or "N/A",
                    scaffold_context=f"Scaffold CXSMILES: {scaffold_cxsmiles}" if scaffold_cxsmiles else "",
                    r_symbols=", ".join(r_symbols) if r_symbols else "auto-detect",
                    expected_r_symbols=f"Expected R-groups: {', '.join(r_symbols)}" if r_symbols else "",
                    table_content=table_tsv,
                    content=table_tsv,
                )

                result = self.client.generate_structured(
                    prompt=prompt,
                    response_schema=SubstituentExtractionResult,
                    system_instruction="You are an expert chemical table extraction engine. Output pure JSON.",
                )
                if scaffold_cxsmiles:
                    result.scaffold_context = scaffold_cxsmiles
                    result.corrected_scaffold = _validate_and_heal_scaffold(
                        original_scaffold=scaffold_cxsmiles,
                        candidate_scaffold=result.corrected_scaffold,
                    )
                self._normalize_result_keys(result)
                if result.entries:
                    log.info("[SubstituentExtractor] Table LLM fallback succeeded (%d entries).", len(result.entries))
                    return result
            except Exception as e:
                log.warning("[SubstituentExtractor] Table LLM fallback failed: %s", e)
                if self.strategy == "llm_only":
                    raise e

        # Fallback to rule result
        rule_res, _, _ = self.rule_extractor.extract_from_table(rows, r_symbols, scaffold_cxsmiles)
        if scaffold_cxsmiles:
            rule_res.scaffold_context = scaffold_cxsmiles
            rule_res.corrected_scaffold = _heal_cxsmiles_syntax(scaffold_cxsmiles)
        self._normalize_result_keys(rule_res)
        return rule_res

    def extract_from_structured_table(
        self,
        table: StructuredTable,
        scaffold_cxsmiles: Optional[str] = None,
        r_symbols: Optional[List[str]] = None,
    ) -> SubstituentExtractionResult:
        """Extract structured substituents directly from a StructuredTable object."""
        return self.extract_from_table(
            rows=table.rows,
            scaffold_cxsmiles=scaffold_cxsmiles,
            r_symbols=r_symbols,
        )

    def extract_to_compounds(
        self,
        content: Union[str, List[List[str]], StructuredTable],
        scaffold_cxsmiles: str = "",
        r_symbols: Optional[List[str]] = None,
    ) -> List[Compound]:
        """Directly parse table/text and return domain Compound objects."""
        if isinstance(content, StructuredTable):
            result = self.extract_from_structured_table(content, scaffold_cxsmiles, r_symbols)
        elif isinstance(content, list):
            result = self.extract_from_table(content, scaffold_cxsmiles, r_symbols)
        else:
            result = self.extract_from_text(str(content), scaffold_cxsmiles, r_symbols)

        effective_scaffold = result.corrected_scaffold or scaffold_cxsmiles
        return result.to_compounds(scaffold_smiles=effective_scaffold)

    def _get_template(self, filename: str) -> str:
        path = self.prompt_dir / filename
        if path.exists():
            return path.read_text(encoding="utf-8")
        return ""

    def _fallback_parse_table(
        self,
        text: str,
        r_symbols: Optional[List[str]] = None,
    ) -> SubstituentExtractionResult:
        """Compatibility helper routing to rule_extractor."""
        res, _, _ = self.rule_extractor.extract_from_text(text, expected_r_symbols=r_symbols)
        self._normalize_result_keys(res)
        return res

    def _normalize_result_keys(self, result: SubstituentExtractionResult) -> None:
        all_r = set()
        for entry in result.entries:
            entry.r_groups = entry.normalized_r_groups()
            all_r.update(entry.r_groups.keys())
        if not result.r_groups_detected and all_r:
            result.r_groups_detected = sorted(list(all_r))
