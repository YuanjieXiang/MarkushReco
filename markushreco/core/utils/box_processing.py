"""Mask and bounding box processing utilities."""
from typing import List, Optional, Tuple

import cv2
import numpy as np


def convert_mask_to_polygon(mask: np.ndarray) -> List[List[int]]:
    """Extract simplified polygon of the largest contour from binary mask."""
    mask_uint8 = (mask.astype(np.uint8) * 255)
    contours, _ = cv2.findContours(mask_uint8, mode=cv2.RETR_EXTERNAL, method=cv2.CHAIN_APPROX_SIMPLE)
    polygon: List[List[int]] = []
    if len(contours) > 0:
        largest_contour = max(contours, key=cv2.contourArea)
        epsilon = 0.01 * cv2.arcLength(largest_contour, closed=True)
        approx = cv2.approxPolyDP(largest_contour, epsilon, closed=True)
        polygon = approx.squeeze().tolist()
    return polygon


def convert_mask_to_box(mask: np.ndarray) -> Optional[Tuple[int, int, int, int]]:
    """Binary mask to bounding box (xmin, ymin, xmax, ymax); returns None if no foreground."""
    coords = np.argwhere(mask)
    if coords.size == 0:
        return None
    y_min, x_min = coords.min(axis=0)
    y_max, x_max = coords.max(axis=0)
    return int(x_min), int(y_min), int(x_max), int(y_max)


__all__ = [
    "convert_mask_to_polygon",
    "convert_mask_to_box",
]
