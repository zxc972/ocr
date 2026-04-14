# -*- coding: utf-8 -*-
"""
ctc_char_boxes.py

Monkey-patches paddlex's ``cal_ocr_word_box`` so that when PaddleOCR is
invoked with ``return_word_box=True`` the result contains **per-character**
boxes for ``en&num`` tokens, not a single merged word-box.

Why
---
PP-OCRv5's CTC decoder already records, for every predicted character, the
column index (timestep) at which it was emitted - see
``CTCLabelDecode.get_word_info`` -> ``word_col_list``. The default
``cal_ocr_word_box`` keeps those columns per-char for Chinese text but
collapses the entire ``en&num`` token into ``[first_col, last_col]``,
throwing away the intermediate positions. That loses exactly the information
we need to crop individual alphanumeric characters (e.g. disambiguating
'0' vs 'O' or 'I' vs '1' in an SKU like "SXB6XL00O8IY6499").

This module replaces the function with a near-drop-in variant that preserves
per-char boxes for ``en&num``. Behaviour for ``cn`` state is unchanged.

Usage
-----
    import ctc_char_boxes  # side-effect: patches cal_ocr_word_box

    from paddleocr import PaddleOCR
    ocr = PaddleOCR(return_word_box=True, ...)
    res = ocr.predict(path)[0]
    # res["text_word"][i]          -> list of per-char tokens for line i
    # res["text_word_region"][i]   -> list of per-char box polygons for line i

Import this BEFORE constructing the PaddleOCR pipeline.
"""

from __future__ import annotations

import importlib
from typing import Any, List, Tuple

import numpy as np


def _is_vertical_text(box: np.ndarray) -> bool:
    width = box[:, 0].max() - box[:, 0].min()
    height = box[:, 1].max() - box[:, 1].min()
    return (height / max(width, 1e-6)) > 1.5


def _sort_boxes(boxes: List[Tuple], y_thresh: int = 10) -> List[Tuple]:
    if not boxes:
        return boxes
    arrs = [np.asarray(b) for b in boxes]
    centers = [a.mean(axis=0) for a in arrs]
    items = list(zip(boxes, centers))
    items.sort(key=lambda x: x[1][1])
    lines, current, last_y = [], [], None
    for box, c in items:
        if last_y is None or abs(c[1] - last_y) < y_thresh:
            current.append((box, c))
        else:
            lines.append(current)
            current = [(box, c)]
        last_y = c[1]
    if current:
        lines.append(current)
    out = []
    for line in lines:
        line.sort(key=lambda x: x[1][0])
        out.extend(b for b, _ in line)
    return out


def patched_cal_ocr_word_box(rec_str: str, box: np.ndarray, rec_word_info):
    """Per-character box variant of paddlex.cal_ocr_word_box.

    Each character's pixel span is ``[col_i * cell_size, col_{i+1} * cell_size]``
    where ``col_i`` is the CTC decoder column (timestep) at which that character
    was first emitted. This gives each character its *actual* width in the
    rectified text-line crop, not the single-timestep sliver that the naive
    ``[col_i, col_i + 1]`` interval produces.

    Why this matters: PaddleOCR's CTC decoder is invoked with
    ``is_remove_duplicate=True`` -> a wide glyph ("X") that the encoder
    emits across several consecutive timesteps is deduplicated to a single
    surviving column, which is the glyph's **left edge**. Its **right edge
    lives at the next character's column**. So
    ``next_col - col`` is the character's true timestep width.

    For the final character of a line we extend to ``col_num`` (end of the
    rectified strip).
    """
    col_num, word_list, word_col_list, state_list = rec_word_info
    is_vertical = _is_vertical_text(box)

    box_tl = box.tolist() if hasattr(box, "tolist") else list(box)
    bbox_x_start = box_tl[0][0]
    bbox_x_end = box_tl[1][0]
    bbox_y_start = box_tl[0][1]
    bbox_y_end = box_tl[2][1]

    if is_vertical:
        cell_size = (bbox_y_end - bbox_y_start) / max(col_num, 1)
        bbox_size = bbox_y_end - bbox_y_start
        bbox_start = bbox_y_start

        def create_box(start, end):
            return (
                (bbox_x_start, start), (bbox_x_start, end),
                (bbox_x_end, end), (bbox_x_end, start),
            )
    else:
        cell_size = (bbox_x_end - bbox_x_start) / max(col_num, 1)
        bbox_size = bbox_x_end - bbox_x_start
        bbox_start = bbox_x_start

        def create_box(start, end):
            return (
                (start, bbox_y_start), (end, bbox_y_start),
                (end, bbox_y_end), (start, bbox_y_end),
            )

    # Flatten all chars in CTC-emission order (each tuple keeps its state so
    # cn chars can still get the mean-char-size treatment for visuals).
    flat: List[Tuple[str, int, str]] = []  # (ch, col, state)
    for word, word_col, state in zip(word_list, word_col_list, state_list):
        for ch, col in zip(word, word_col):
            flat.append((ch, int(col), state))

    if not flat:
        return [], []

    # Sort by column to guarantee monotone reading order (defensive; the raw
    # list should already be monotone since CTC column indices are strictly
    # increasing after selection).
    flat.sort(key=lambda t: t[1])

    # Compute [col_i, col_{i+1}] intervals for full char widths
    word_box_list: List[Tuple] = []
    word_box_content_list: List[str] = []
    n = len(flat)

    # Precompute mean cn char span (for cn characters we still use a
    # centered avg-size window, because the CTC column for a single cn char
    # represents its *start* but cn glyphs are usually near-square and the
    # mean-size window tracks the font better than variable next-col gaps).
    cn_gaps: List[float] = []
    for i, (ch, col, state) in enumerate(flat):
        if state == "cn" and i + 1 < n:
            cn_gaps.append((flat[i + 1][1] - col) * cell_size)
    avg_cn_size = float(np.mean(cn_gaps)) if cn_gaps else (bbox_size / max(len(rec_str), 1))

    for i, (ch, col, state) in enumerate(flat):
        if state == "cn":
            # centered window of width avg_cn_size
            center = (col + 0.5) * cell_size
            cell_start = max(int(center - avg_cn_size / 2), 0) + bbox_start
            cell_end = min(int(center + avg_cn_size / 2), bbox_size) + bbox_start
        else:
            # en&num / symbol: [col_i, col_{i+1}] interval
            next_col = flat[i + 1][1] if i + 1 < n else col_num
            cell_start = bbox_start + int(col * cell_size)
            cell_end = bbox_start + int(next_col * cell_size)
        # clamp + guard against zero-width
        cell_start = max(int(bbox_start), cell_start)
        cell_end = min(int(bbox_start + bbox_size), cell_end)
        if cell_end <= cell_start:
            cell_end = cell_start + 1
        word_box_list.append(create_box(cell_start, cell_end))
        word_box_content_list.append(ch)

    return word_box_content_list, word_box_list


def _apply_patch() -> bool:
    """Patch cal_ocr_word_box everywhere it is referenced. Returns True on success."""
    target_names = [
        "paddlex.inference.pipelines.components.common.cal_ocr_word_box",
        "paddlex.inference.pipelines.components.common",
        "paddlex.inference.pipelines.components",
        "paddlex.inference.pipelines.ocr.pipeline",
    ]
    patched_any = False
    for name in target_names:
        try:
            m = importlib.import_module(name)
        except Exception:
            continue
        if hasattr(m, "cal_ocr_word_box"):
            setattr(m, "cal_ocr_word_box", patched_cal_ocr_word_box)
            patched_any = True
    return patched_any


PATCHED: bool = _apply_patch()

if not PATCHED:
    # Best-effort deferred patch: if paddlex isn't imported yet, set an
    # import hook so we apply the patch as soon as the relevant modules
    # show up.
    import sys
    import importlib.abc
    import importlib.util

    _TARGETS = {
        "paddlex.inference.pipelines.components.common.cal_ocr_word_box",
        "paddlex.inference.pipelines.components.common",
        "paddlex.inference.pipelines.components",
        "paddlex.inference.pipelines.ocr.pipeline",
    }

    class _PatchFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def __init__(self) -> None:
            self._busy = False

        def find_spec(self, fullname, path, target=None):
            if self._busy or fullname not in _TARGETS:
                return None
            return None  # don't actually intercept loading

    # Alternate: subscribe to sys.modules via a wrapper. Easiest robust
    # approach: re-attempt the patch from a finalizer that re-imports once.
    # We keep the module-level PATCHED flag; callers can call
    # ``ctc_char_boxes.ensure_patched()`` after importing paddleocr.


def ensure_patched() -> bool:
    """Re-apply the patch. Call this after importing paddleocr if the
    initial import-time patch missed (e.g. paddlex wasn't loaded yet)."""
    global PATCHED
    PATCHED = _apply_patch() or PATCHED
    return PATCHED


__all__ = ["patched_cal_ocr_word_box", "ensure_patched", "PATCHED"]
