"""GPU memory management facade for Pipeline Annotator.

Re-exports unified VRAM watermarked cleanup, dynamic batch sizing, and image resolution
clamping from markushreco.api.lifecycle so CLI pipelines, gallery builders, and the
interactive workbench share a single implementation.
"""

from markushreco.api.lifecycle import (
    clamp_image_resolution,
    clean_gpu_memory,
    cleanup_memory,
    get_dynamic_batch_size,
    get_free_vram_bytes,
    smart_clean_gpu_memory,
)

__all__ = [
    "clean_gpu_memory",
    "cleanup_memory",
    "smart_clean_gpu_memory",
    "get_free_vram_bytes",
    "get_dynamic_batch_size",
    "clamp_image_resolution",
]
