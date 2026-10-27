"""Image processing utilities."""
from typing import List

import numpy as np


def crop_masks(image: np.ndarray, masks: np.ndarray) -> List[np.ndarray]:
    """Batch crop instances per (H, W, C) mask, returning bounding images with white background."""
    cropped_images: List[np.ndarray] = []
    for i in range(masks.shape[-1]):
        mask = masks[:, :, i]
        coords = np.where(mask > 0)
        if coords[0].size == 0 or coords[1].size == 0:
            continue
        y_min, y_max = coords[0].min(), coords[0].max()
        x_min, x_max = coords[1].min(), coords[1].max()

        cropped_white_bg = np.full_like(image[y_min:y_max + 1, x_min:x_max + 1], 255)
        cropped_mask = mask[y_min:y_max + 1, x_min:x_max + 1]
        cropped_image = image[y_min:y_max + 1, x_min:x_max + 1].copy()

        for c in range(3):
            cropped_white_bg[:, :, c] = np.where(cropped_mask > 0, cropped_image[:, :, c], 255)
        cropped_images.append(cropped_white_bg)
    return cropped_images


def remove_masks(image: np.ndarray, masks: np.ndarray) -> np.ndarray:
    """Return image with mask regions set to white."""
    combined_mask = np.any(masks > 0, axis=-1)
    combined_mask = combined_mask.astype(np.uint8) * 255
    fill_value = 255 if image.ndim == 2 else [255, 255, 255]
    result = image.copy()
    result[combined_mask.astype(bool)] = fill_value
    return result
