# -*- coding: utf-8 -*-
"""Compatibility re-export for normal processing functions."""
from .texture_processing import (read_gray, read_rgb, write_gray, normalize_height, height_to_normal,
                                 convert_normal_convention, normalize_normal_map, merge_heights)
__all__ = ["read_gray", "read_rgb", "write_gray", "normalize_height", "height_to_normal",
           "convert_normal_convention", "normalize_normal_map", "merge_heights"]
