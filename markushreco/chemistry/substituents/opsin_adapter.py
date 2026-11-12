# -*- coding: utf-8 -*-
"""Resident In-Process High-Performance OPSIN Engine.

Relies on project-bundled external/opsin/opsin-cli.jar, running an in-process JVM
and NameToStructure instance via JPype, providing sub-millisecond in-memory
IUPAC-to-SMILES resolution.
"""

import logging
import threading
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

OPSIN_DEFAULT_VERSION = "2.9.0"
OPSIN_MIN_JAR_BYTES = 1_000_000
OPSIN_RELEASE_URL = (
    f"https://github.com/dan2097/opsin/releases/download/{OPSIN_DEFAULT_VERSION}/"
    f"opsin-cli-{OPSIN_DEFAULT_VERSION}-jar-with-dependencies.jar"
)


def _find_opsin_jar() -> Path:
    """Resolve OPSIN JAR path: check base.yaml first, then environment variables, then project repository path."""
    try:
        from markushreco.core.config import settings
        if hasattr(settings, "external_tools") and settings.external_tools.opsin_jar_path:
            cand = settings.resolve_path(settings.external_tools.opsin_jar_path)
            if cand.is_file():
                return cand
    except (KeyError, AttributeError, OSError) as e:
        logger.debug("Could not resolve opsin_jar_path from settings: %s", e)
    except Exception as e:
        logger.debug("Unexpected error locating opsin_jar_path: %s", e)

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


def _is_valid_opsin_jar(jar_path: Path) -> bool:
    """Verify OPSIN JAR exists, exceeds minimum byte size, and opens cleanly as a ZIP/JAR."""
    return jar_path.is_file() and jar_path.stat().st_size >= OPSIN_MIN_JAR_BYTES and zipfile.is_zipfile(jar_path)


def ensure_opsin_jar(target_path: Optional[Path] = None, force_download: bool = False) -> Optional[Path]:
    """Ensure OPSIN JAR is present and valid locally; downloads from GitHub release if missing/corrupt."""
    dest = target_path or OPSIN_JAR_PATH
    if not force_download and _is_valid_opsin_jar(dest):
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    temp_dest = dest.with_suffix(".tmp")
    logger.info("Valid OPSIN JAR not found at %s. Downloading OPSIN %s from %s...", dest, OPSIN_DEFAULT_VERSION, OPSIN_RELEASE_URL)
    try:
        import urllib.request
        req = urllib.request.Request(
            OPSIN_RELEASE_URL,
            headers={"User-Agent": "MarkushReco-DependencyResolver"},
        )
        total_size = 0
        downloaded = 0
        with urllib.request.urlopen(req, timeout=120) as resp, open(temp_dest, "wb") as out_f:
            total_size = int(resp.headers.get("Content-Length") or 0)
            chunk_size = 1024 * 128
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                out_f.write(chunk)
                downloaded += len(chunk)
        if downloaded <= 0 or (total_size > 0 and downloaded != total_size):
            raise IOError(f"Incomplete OPSIN JAR download: {downloaded} of {total_size} bytes")
        if not _is_valid_opsin_jar(temp_dest):
            raise IOError(f"Downloaded OPSIN JAR failed ZIP/size validation ({downloaded} bytes)")
        temp_dest.replace(dest)
        logger.info("Successfully downloaded OPSIN %s to %s", OPSIN_DEFAULT_VERSION, dest)
        return dest
    except Exception as e:
        logger.warning("Failed to auto-download valid OPSIN JAR from %s: %s", OPSIN_RELEASE_URL, e)
        if temp_dest.exists():
            try:
                temp_dest.unlink()
            except OSError:
                pass
        return None

# Global singleton engine reference and concurrency lock
_RESIDENT_ENGINE: Optional["ResidentOpsinEngine"] = None
_ENGINE_LOCK = threading.Lock()


class ResidentOpsinEngine:
    """JPype-based in-process resident OPSIN engine."""

    def __init__(self, jar_path: Path):
        self.jar_path = str(jar_path)
        self._nts = None
        self._cfg = None
        self._is_ready = False
        self._initialize()

    def _initialize(self):
        jar_file = Path(self.jar_path)
        if not _is_valid_opsin_jar(jar_file):
            downloaded = ensure_opsin_jar(jar_file)
            if not downloaded or not _is_valid_opsin_jar(downloaded):
                raise RuntimeError(
                    f"OPSIN JAR missing or corrupt at '{self.jar_path}' and auto-download failed."
                )

        import jpype
        import jpype.imports

        if not jpype.isJVMStarted():
            logger.info("Starting resident JVM for OPSIN (JAR: %s)...", self.jar_path)
            jvm_path = jpype.getDefaultJVMPath()

            # Suppress benign null-pointer signal reports from Windows JVM HotSpot under faulthandler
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
                    except Exception as e:
                        logger.debug("Failed to re-enable faulthandler: %s", e)

            # Acquire NameToStructure instance and configure parser settings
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
        """Parse IUPAC chemical name in memory, returning SMILES or empty string on failure."""
        if not self._is_ready or not self._nts:
            return ""

        try:
            import jpype
            is_attached = False
            try:
                is_attached = jpype.java.lang.Thread.isAttached()
            except Exception:
                is_attached = jpype.isThreadAttachedToJVM()
            if not is_attached:
                try:
                    jpype.java.lang.Thread.attachAsDaemon()
                except Exception:
                    jpype.attachThreadToJVM()

            res = self._nts.parseChemicalName(iupac_name, self._cfg)
            if res and str(res.getStatus()) == "SUCCESS":
                smi = res.getSmiles()
                return str(smi) if smi is not None else ""
            return ""
        except Exception as e:
            logger.debug("Resident OPSIN parse failed for '%s': %s", iupac_name, e)
            return ""


def get_resident_engine() -> Optional[ResidentOpsinEngine]:
    """Acquire or lazily initialize the resident OPSIN engine singleton with double-checked locking."""
    global _RESIDENT_ENGINE
    if _RESIDENT_ENGINE is None:
        with _ENGINE_LOCK:
            if _RESIDENT_ENGINE is None:
                _RESIDENT_ENGINE = ResidentOpsinEngine(OPSIN_JAR_PATH)
    return _RESIDENT_ENGINE if (_RESIDENT_ENGINE and _RESIDENT_ENGINE.is_ready) else None


@lru_cache(maxsize=16384)
def convert_iupac_with_resident_opsin(iupac_name: str) -> str:
    """Resolve IUPAC name using resident engine with in-memory caching."""
    engine = get_resident_engine()
    if engine is None:
        raise RuntimeError("Resident OPSIN engine is not initialized.")
    return engine.parse_to_smiles(iupac_name)


if __name__ == "__main__":
    jar = ensure_opsin_jar()
    print(f"OPSIN JAR ready at: {jar}")
