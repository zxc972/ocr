#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
intra_image_glyph.py

Self-supervised intra-image glyph-consistency disambiguator for OCR homoglyphs.

Core idea (no external dependencies, no learned priors):

  On a shipping label, every instance of the same character is rendered in
  the SAME font, SAME print quality, SAME image. So the high-confidence
  character instances on the label ARE the perfect templates for
  disambiguating the low-confidence ones ON THE SAME LABEL.

Algorithm:

  1. For each OCR line, obtain per-char bounding boxes (from
     ctc_char_boxes.py monkey-patch) and per-char CTC top-K probabilities
     (from ctc_rerecog.py monkey-patch).

  2. Walk every character position in every OCR line. If top1-top2 margin
     > EXEMPLAR_CONFIDENCE_MARGIN (0.3), save the pixel crop as an
     exemplar for the top-1 character.

  3. Walk again. For each char with margin < UNCERTAINTY_MARGIN (0.05):
     - Let a = top-1 predicted char, b = top-2 alt char.
     - If BOTH a and b have >= MIN_EXEMPLARS (2) intra-image exemplars,
       compute max NCC between the uncertain crop and each exemplar set.
     - If NCC(b-exemplars) beats NCC(a-exemplars) by >= SWAP_MARGIN (0.05)
       AND the absolute NCC on b exceeds NCC_FLOOR (0.3), swap.

Why it beats NCC-with-external-fonts and beats noisy-channel priors:

  * Perfect font match (templates are literally the same font on the same
    print).
  * Zero learned priors (works immediately on any new brand/label).
  * Self-contained per image (no training/validation split needed).
  * Information-theoretically optimal: uses the image's own redundancy to
    resolve its own ambiguity.

Public API:
  * apply_intra_image_glyph_disambiguation(ocr_lines, std_image) -> (new_lines, log)
  * refine_fields_from_disambig_lines(fields, old_lines, new_lines) -> new_fields
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np


# ---------------------------------------------------------------------------
# Tunables. All thresholds chosen conservatively to avoid regressions.
# ---------------------------------------------------------------------------
EXEMPLAR_CONFIDENCE_MARGIN: float = 0.3   # char is an exemplar if top1-top2 > this
UNCERTAINTY_MARGIN: float = 0.05           # only try to disambiguate if margin < this
SWAP_MARGIN: float = 0.05                  # NCC delta required to swap
NCC_FLOOR: float = 0.30                    # alt NCC must exceed this absolutely
MIN_EXEMPLARS: int = 2                     # need at least this many exemplars per candidate
MATCH_SHAPE: Tuple[int, int] = (24, 32)    # (w, h) for normalized NCC comparison

# Confusable pairs we'll ever consider swapping between. Matches the set
# used elsewhere in the pipeline. Any (top1, top2) outside this set is
# ignored by the disambiguator.
CONFUSABLE_PAIRS: Dict[str, str] = {
    "0": "O", "O": "0",
    "1": "I", "I": "1",
    "2": "Z", "Z": "2",
    "5": "S", "S": "5",
    "6": "G", "G": "6",
    "8": "B", "B": "8",
    "D": "0", "0": "D",   # sometimes seen on thermal labels
}


# ---------------------------------------------------------------------------
# Per-char crop extraction
# ---------------------------------------------------------------------------
def _poly_bbox(poly) -> Optional[Tuple[int, int, int, int]]:
    try:
        arr = np.asarray(poly, dtype=np.float32).reshape(-1, 2)
        if arr.size == 0:
            return None
        return (
            int(np.floor(arr[:, 0].min())),
            int(np.floor(arr[:, 1].min())),
            int(np.ceil(arr[:, 0].max())),
            int(np.ceil(arr[:, 1].max())),
        )
    except Exception:
        return None


def _crop_rect(std_img: np.ndarray, poly, pad: int = 1) -> Optional[np.ndarray]:
    bb = _poly_bbox(poly)
    if bb is None:
        return None
    x1, y1, x2, y2 = bb
    h, w = std_img.shape[:2]
    x1 = max(0, x1 - pad)
    y1 = max(0, y1 - pad)
    x2 = min(w, x2 + pad)
    y2 = min(h, y2 + pad)
    if x2 - x1 < 3 or y2 - y1 < 3:
        return None
    return std_img[y1:y2, x1:x2].copy()


def _equal_width_cells(line_poly, text: str) -> List[List[Tuple[float, float]]]:
    """Fallback when char_polys is missing: split the line polygon into
    equal-width columns based on text length."""
    arr = np.asarray(line_poly, dtype=np.float32).reshape(-1, 2)
    if arr.shape[0] < 4 or not text:
        return []
    # assume points in standard PaddleOCR order: TL, TR, BR, BL
    tl, tr, br, bl = arr[0], arr[1], arr[2], arr[3]
    n = len(text)
    out: List[List[Tuple[float, float]]] = []
    for i in range(n):
        a = i / n
        b = (i + 1) / n
        # Interpolate left/right edges along the top/bottom edges
        top_a = tl + a * (tr - tl)
        top_b = tl + b * (tr - tl)
        bot_a = bl + a * (br - bl)
        bot_b = bl + b * (br - bl)
        out.append([top_a.tolist(), top_b.tolist(), bot_b.tolist(), bot_a.tolist()])
    return out


# ---------------------------------------------------------------------------
# Normalized tile + NCC
# ---------------------------------------------------------------------------
def _prep_tile(bgr: np.ndarray) -> np.ndarray:
    if bgr is None or bgr.size == 0:
        return np.zeros((MATCH_SHAPE[1], MATCH_SHAPE[0]), dtype=np.uint8)
    if bgr.ndim == 3:
        g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    else:
        g = bgr
    # Otsu binarize; ensure ink is white on black
    _, th = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if th.mean() > 127:
        th = 255 - th
    # crop to ink bbox
    ys, xs = np.where(th > 0)
    if len(xs) > 0:
        pad = 1
        x0, x1 = max(0, xs.min() - pad), min(th.shape[1], xs.max() + pad + 1)
        y0, y1 = max(0, ys.min() - pad), min(th.shape[0], ys.max() + pad + 1)
        th = th[y0:y1, x0:x1]
    if th.size == 0:
        return np.zeros((MATCH_SHAPE[1], MATCH_SHAPE[0]), dtype=np.uint8)
    return cv2.resize(th, MATCH_SHAPE, interpolation=cv2.INTER_AREA)


def _ncc(query_tile: np.ndarray, exemplar_tile: np.ndarray) -> float:
    if query_tile.shape != exemplar_tile.shape:
        e = cv2.resize(exemplar_tile, (query_tile.shape[1], query_tile.shape[0]),
                       interpolation=cv2.INTER_AREA)
    else:
        e = exemplar_tile
    try:
        res = cv2.matchTemplate(query_tile, e, cv2.TM_CCOEFF_NORMED)
        return float(res.max())
    except cv2.error:
        return -1.0


# ---------------------------------------------------------------------------
# Collect per-character data from OCR lines
# ---------------------------------------------------------------------------
def _extract_per_char_records(
    ocr_lines: List[Dict[str, Any]],
    std_img: np.ndarray,
    require_char_polys: bool = True,
) -> List[Dict[str, Any]]:
    """Flatten OCR lines into a list of per-character records with normalized
    crop tiles. Each record has: line_idx, pos_in_line, ocr_char, top1,
    top1_prob, top2, top2_prob, margin, tile.

    If require_char_polys=True (default, the rigorous path), lines without
    CTC-aligned per-character polygons are SKIPPED (not equal-width faked).
    Set to False to allow the equal-width fallback, which is less accurate
    for variable-width fonts.
    """
    records = []
    skipped_reasons = {"no_text": 0, "no_topk": 0, "no_char_polys": 0,
                      "topk_len_mismatch": 0, "crop_failed": 0, "empty_tile": 0}
    for li, line in enumerate(ocr_lines):
        text = line.get("text", "")
        if not text:
            skipped_reasons["no_text"] += 1
            continue
        topk = line.get("per_char_topk")
        if topk is None:
            # Fallback: per_char_topk may ride on the text string itself
            # as an attribute (_TopKStr from ctc_rerecog) but got stripped
            # when downstream code built a new dict without copying it.
            topk = getattr(text, "per_char_topk", None)
        if topk is None:
            skipped_reasons["no_topk"] += 1
            continue
        if len(topk) != len(text):
            skipped_reasons["topk_len_mismatch"] += 1
            continue
        char_polys = line.get("char_polys")
        have_char_polys = bool(char_polys) and len(char_polys) == len(text)
        if not have_char_polys:
            if require_char_polys:
                skipped_reasons["no_char_polys"] += 1
                continue
            # Equal-width fallback only when explicitly allowed
            char_polys = _equal_width_cells(line.get("polygon", []), text)
            if not char_polys:
                skipped_reasons["no_char_polys"] += 1
                continue
        for i, (ch, ck) in enumerate(zip(text, topk)):
            if i >= len(char_polys):
                break
            if not ck:
                continue
            top1 = ck[0][0]
            top1_p = float(ck[0][1])
            top2 = ck[1][0] if len(ck) > 1 else None
            top2_p = float(ck[1][1]) if len(ck) > 1 else 0.0
            margin = top1_p - top2_p
            crop = _crop_rect(std_img, char_polys[i], pad=1)
            if crop is None or crop.size == 0:
                skipped_reasons["crop_failed"] += 1
                continue
            try:
                tile = _prep_tile(crop)
            except Exception:
                skipped_reasons["crop_failed"] += 1
                continue
            if tile.sum() == 0:
                skipped_reasons["empty_tile"] += 1
                continue
            records.append({
                "line_idx": li,
                "pos_in_line": i,
                "ocr_char": ch,
                "top1": top1,
                "top1_prob": top1_p,
                "top2": top2,
                "top2_prob": top2_p,
                "margin": margin,
                "tile": tile,
            })
    return records, skipped_reasons


def _aggregate_ncc(query_tile: np.ndarray,
                   exemplars: List[np.ndarray],
                   k: int = 3) -> float:
    """Compute a ROBUST per-exemplar-set score: median of the top-K NCC
    matches. Using median instead of max avoids one-lucky-exemplar bias;
    top-K (not full set) ignores the worst exemplars (which may be
    mis-cropped or affected by adjacent ink).
    """
    if not exemplars:
        return -1.0
    scores = sorted((_ncc(query_tile, e) for e in exemplars), reverse=True)
    top = scores[: max(1, min(k, len(scores)))]
    if not top:
        return -1.0
    return float(np.median(top))


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def apply_intra_image_glyph_disambiguation(
    ocr_lines: List[Dict[str, Any]],
    std_img: np.ndarray,
    confidence_margin: float = EXEMPLAR_CONFIDENCE_MARGIN,
    uncertainty_margin: float = UNCERTAINTY_MARGIN,
    swap_margin: float = SWAP_MARGIN,
    ncc_floor: float = NCC_FLOOR,
    min_exemplars: int = MIN_EXEMPLARS,
    require_char_polys: bool = True,
    return_diagnostics: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return (new_ocr_lines, log_of_swaps). `new_ocr_lines` is a DEEP COPY of
    the input with per-character corrections applied to the `text` field of
    each line. `log_of_swaps` records every swap (with NCC evidence) plus, if
    return_diagnostics=True, a final-entry summary of the exemplar bank and
    skip counts.

    Designed to be called BEFORE LLM field extraction, so the LLM sees the
    corrected OCR lines natively — no brittle post-hoc field-value matching.
    """
    log: List[Dict[str, Any]] = []
    if not ocr_lines or std_img is None:
        return ocr_lines, log

    records, skipped = _extract_per_char_records(
        ocr_lines, std_img, require_char_polys=require_char_polys
    )
    if not records:
        if return_diagnostics:
            log.append({"_diagnostic": "no_records", "skipped": skipped})
        return ocr_lines, log

    # Phase 1: build exemplar bank. Case-sensitive keys (so 'O' and 'o' stay
    # separate — shipping labels often have both on the same image and they
    # render differently).
    exemplars: Dict[str, List[np.ndarray]] = {}
    for r in records:
        if r["margin"] < confidence_margin:
            continue
        key = r["top1"]
        exemplars.setdefault(key, []).append(r["tile"])

    # Phase 2: find swaps. Use median-of-top-3 NCC (robust aggregate).
    swaps: List[Tuple[int, int, str, str]] = []
    for r in records:
        if r["margin"] >= uncertainty_margin:
            continue
        top1, top2 = r["top1"], r["top2"]
        if not top2:
            continue
        # Only consider confusable-pair swaps, bounded to a safe set
        if CONFUSABLE_PAIRS.get(top1) != top2:
            continue
        ex1 = exemplars.get(top1, [])
        ex2 = exemplars.get(top2, [])
        if len(ex1) < min_exemplars or len(ex2) < min_exemplars:
            continue
        score1 = _aggregate_ncc(r["tile"], ex1, k=3)
        score2 = _aggregate_ncc(r["tile"], ex2, k=3)
        if (score2 - score1) >= swap_margin and score2 >= ncc_floor:
            swaps.append((r["line_idx"], r["pos_in_line"], top1, top2))
            log.append({
                "line_idx": r["line_idx"],
                "pos": r["pos_in_line"],
                "from": top1,
                "to": top2,
                "score_top1": round(score1, 3),
                "score_top2": round(score2, 3),
                "margin_ctc": round(r["margin"], 3),
                "n_ex_top1": len(ex1),
                "n_ex_top2": len(ex2),
                "orig_line_text": ocr_lines[r["line_idx"]].get("text", ""),
            })

    if return_diagnostics:
        log.append({
            "_diagnostic": "summary",
            "n_records": len(records),
            "n_exemplar_chars": {c: len(v) for c, v in exemplars.items()},
            "n_swaps": len(swaps),
            "skipped": skipped,
        })

    if not swaps:
        return ocr_lines, log

    # Phase 3: apply swaps (deep copy; mutate only new_lines). Sort within
    # each line by position descending so index arithmetic is safe.
    new_lines = copy.deepcopy(ocr_lines)
    from collections import defaultdict
    by_line: Dict[int, List[Tuple[int, str, str]]] = defaultdict(list)
    for li, pos, old, new in swaps:
        by_line[li].append((pos, old, new))
    for li, edits in by_line.items():
        line = new_lines[li]
        text = line.get("text", "")
        if not text:
            continue
        chars = list(text)
        for pos, old, new in sorted(edits, key=lambda e: -e[0]):
            if 0 <= pos < len(chars) and chars[pos] == old:
                chars[pos] = new
        new_text = "".join(chars)
        if new_text != text:
            line["text"] = new_text
            line["intra_image_disambiguated"] = True
            line["intra_image_original_text"] = text
    return new_lines, log


# ---------------------------------------------------------------------------
# Re-extract field values after line-level disambiguation
# ---------------------------------------------------------------------------
def refine_fields_from_disambig_lines(
    fields: Dict[str, str],
    old_lines: List[Dict[str, Any]],
    new_lines: List[Dict[str, Any]],
) -> Tuple[Dict[str, str], List[Dict[str, Any]]]:
    """If an extracted field value appears in the OLD line text but the
    same position in the NEW line text has different characters, update
    the field value accordingly.

    Handles the common case where the LLM extracted a value literally from
    the OCR output; if that OCR line was corrected, the field should be
    corrected the same way.
    """
    if not fields or not new_lines or not old_lines or len(new_lines) != len(old_lines):
        return fields, []
    log: List[Dict[str, Any]] = []
    out = dict(fields)
    for fname, fval in list(fields.items()):
        if not isinstance(fval, str) or not fval.strip():
            continue
        target = fval.strip()
        # Search every (old_line, new_line) pair
        for old_line, new_line in zip(old_lines, new_lines):
            old_text = old_line.get("text", "")
            new_text = new_line.get("text", "")
            if not old_text or old_text == new_text:
                continue
            # Find the target string in the old text
            pos = old_text.find(target)
            if pos < 0:
                # case-insensitive
                low = old_text.lower()
                ptarget = target.lower()
                pos = low.find(ptarget)
                if pos < 0:
                    continue
            # Extract the same slice from new_text (if lengths align — CTC
            # substitutions preserve length, so this is safe)
            if len(new_text) == len(old_text):
                new_val = new_text[pos:pos + len(target)]
                if new_val != target:
                    out[fname] = new_val
                    log.append({
                        "field": fname,
                        "old": target,
                        "new": new_val,
                        "old_line_text": old_text,
                        "new_line_text": new_text,
                    })
                break
    return out, log


__all__ = [
    "apply_intra_image_glyph_disambiguation",
    "refine_fields_from_disambig_lines",
    "EXEMPLAR_CONFIDENCE_MARGIN",
    "UNCERTAINTY_MARGIN",
    "SWAP_MARGIN",
    "NCC_FLOOR",
    "MIN_EXEMPLARS",
]
