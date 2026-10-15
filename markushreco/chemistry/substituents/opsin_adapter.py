# -*- coding: utf-8 -*-
"""驻留式 JVM OPSIN 高性能引擎 (Resident In-Process OPSIN Engine).

直接依托项目工程内固定的 external/opsin/opsin-cli.jar，
通过 JPype 在主进程内常驻运行 JVM 与 NameToStructure 实例，
提供 0.5ms 级高性能纯内存 IUPAC-to-SMILES 解析。
"""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

def _find_opsin_jar() -> Path:
    """解析 OPSIN JAR 路径：优先读取 base.yaml 配置，其次环境变量，最后探测项目路径。"""
    try:
        from markushreco.core.config import settings
        if hasattr(settings, "external_tools") and settings.external_tools.opsin_jar_path:
            cand = settings.resolve_path(settings.external_tools.opsin_jar_path)
            if cand.is_file():
                return cand
    except Exception:
        pass

    import os
    env_jar = os.environ.get("OPSIN_JAR_PATH")
    if env_jar:
        cand = Path(env_jar).expanduser().resolve()
        if cand.is_file():
            return cand

    cur = Path(__file__).resolve()
    for parent in cur.parents:
        cand = parent / "external" / "opsin" / "opsin-cli.jar"
        if cand.exists():
            return cand
    return (cur.parents[3] / "external" / "opsin" / "opsin-cli.jar").resolve()


OPSIN_JAR_PATH = _find_opsin_jar()

# 全局单例引擎引用
_RESIDENT_ENGINE: Optional["ResidentOpsinEngine"] = None


class ResidentOpsinEngine:
    """基于 JPype 的常驻进程内 OPSIN 引擎。"""

    def __init__(self, jar_path: Path):
        self.jar_path = str(jar_path)
        self._nts = None
        self._cfg = None
        self._is_ready = False
        self._initialize()

    def _initialize(self):
        if not Path(self.jar_path).is_file():
            logger.error("OPSIN JAR not found at fixed path: %s", self.jar_path)
            return

        import jpype
        import jpype.imports

        if not jpype.isJVMStarted():
            logger.info("Starting resident JVM for OPSIN (JAR: %s)...", self.jar_path)
            jvm_path = jpype.getDefaultJVMPath()

            # 屏蔽 Windows 平台 hot-spot 内部空指针检查信号对 faulthandler 的误报
            try:
                import faulthandler
                was_enabled = faulthandler.is_enabled()
                if was_enabled:
                    faulthandler.disable()
            except Exception:
                was_enabled = False

            try:
                jpype.startJVM(
                    jvm_path,
                    "-Xrs",
                    classpath=[self.jar_path],
                    convertStrings=True,
                )
            finally:
                if was_enabled:
                    try:
                        faulthandler.enable()
                    except Exception:
                        pass

        # 获取 NameToStructure 实例并配置
        nts_cls = jpype.JClass("uk.ac.cam.ch.wwmm.opsin.NameToStructure")
        self._nts = nts_cls.getInstance()

        cfg_cls = jpype.JClass("uk.ac.cam.ch.wwmm.opsin.NameToStructureConfig")
        self._cfg = cfg_cls()
        self._cfg.setAllowRadicals(True)
        self._cfg.setInterpretAcidsWithoutTheWordAcid(True)
        self._cfg.setOutputRadicalsAsWildCardAtoms(True)

        self._is_ready = True
        logger.info("Resident OPSIN engine initialized successfully.")

    @property
    def is_ready(self) -> bool:
        return self._is_ready

    def parse_to_smiles(self, iupac_name: str) -> str:
        """内存直接解析 IUPAC 名，返回 SMILES 或空字符串。"""
        if not self._is_ready or not self._nts:
            return ""

        try:
            res = self._nts.parseChemicalName(iupac_name, self._cfg)
            if res and str(res.getStatus()) == "SUCCESS":
                smi = res.getSmiles()
                return str(smi) if smi is not None else ""
            return ""
        except Exception as e:
            logger.debug("Resident OPSIN parse failed for '%s': %s", iupac_name, e)
            return ""


def get_resident_engine() -> Optional[ResidentOpsinEngine]:
    """获取或延迟初始化常驻 OPSIN 引擎单例。"""
    global _RESIDENT_ENGINE
    if _RESIDENT_ENGINE is None:
        _RESIDENT_ENGINE = ResidentOpsinEngine(OPSIN_JAR_PATH)
    return _RESIDENT_ENGINE if _RESIDENT_ENGINE.is_ready else None


@lru_cache(maxsize=16384)
def convert_iupac_with_resident_opsin(iupac_name: str) -> str:
    """使用常驻引擎解析并附带内存缓存。"""
    engine = get_resident_engine()
    if engine is not None:
        return engine.parse_to_smiles(iupac_name)
    return ""
