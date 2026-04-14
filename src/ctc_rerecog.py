# -*- coding: utf-8 -*-
"""
ctc_rerecog.py

Monkey-patch paddlex CTCLabelDecode.__call__ so each recognized text string
additionally carries per-character top-K (character, probability) info as an
attribute `.per_char_topk`. Downstream consumers (match1.py, intra_image_glyph.py)
read this attribute to reason about individual character confidences.

The original `(texts, scores)` return shape is preserved exactly; the
per-char data rides on a `_TopKStr` string subclass so the PaddleX pipeline
sees no structural change.

Public API:
    ensure_patched() -> bool        # idempotent; re-apply the patch
    TOPK                            # tracked top-K width (default 2)
"""
from __future__ import annotations

import importlib
import os
from typing import Any, Dict, List, Tuple

import numpy as np


# Top-K to track per CTC timestep. 2 is sufficient for any downstream
# homoglyph disambiguation decision ("is top2 a confusable?").
TOPK: int = int(os.environ.get("CTC_RERECOG_TOPK", "2"))


# ---------------------------------------------------------------------------
# str subclass that carries per-char top-K as an instance attribute.
# PaddleX's OCR pipeline appends these strings into res["rec_texts"] without
# coercing to plain str, so the attribute survives end-to-end.
# ---------------------------------------------------------------------------
class _TopKStr(str):
    pass


def _compute_per_char_topk(
    pred_b: np.ndarray,
    character: List[str],
    ignored_tokens: List[int],
    topk: int = 2,
) -> List[List[Tuple[str, float]]]:
    """Reproduce CTC's blank+duplicate collapse, then for each SURVIVING
    timestep return the top-K (char, prob) pairs from the softmax row.

    pred_b: (T, C) per-frame softmax probabilities for one batch row.
    character: vocabulary list (character[idx] -> char).
    ignored_tokens: indices of CTC blank (or other ignored labels).
    """
    argmax_idx = np.argmax(pred_b, axis=-1)
    # Build selection: keep timestep i if argmax[i] != argmax[i-1] (CTC dedup)
    # AND argmax[i] is not in ignored_tokens.
    T = pred_b.shape[0]
    sel = np.ones(T, dtype=bool)
    if T > 1:
        sel[1:] = argmax_idx[1:] != argmax_idx[:-1]
    for tok in ignored_tokens:
        sel &= argmax_idx != tok
    survived_rows = pred_b[sel]
    per_char: List[List[Tuple[str, float]]] = []
    for row in survived_rows:
        # Partial sort for top-K
        k = max(1, min(topk, row.shape[0]))
        idx_unsorted = np.argpartition(-row, k - 1)[:k]
        # Order within the top-K by descending probability
        idx_sorted = idx_unsorted[np.argsort(-row[idx_unsorted])]
        entry: List[Tuple[str, float]] = []
        for j in idx_sorted:
            ch_idx = int(j)
            if 0 <= ch_idx < len(character):
                entry.append((character[ch_idx], float(row[ch_idx])))
        per_char.append(entry)
    return per_char


def _make_patched_ctc_call(orig_call):
    """Wrap the original CTCLabelDecode.__call__, tacking per-char top-K
    onto each returned text string. Preserves the (texts, scores) interface."""

    def patched_call(self, pred, return_word_box=False, **kwargs):
        texts, scores = orig_call(self, pred, return_word_box=return_word_box, **kwargs)
        try:
            preds = np.array(pred[0])
            if preds.ndim != 3:
                return texts, scores
            ignored = self.get_ignored_tokens()
            character = self.character
            B = preds.shape[0]
            for b in range(B):
                try:
                    topk_chars = _compute_per_char_topk(
                        preds[b], character, ignored, topk=TOPK
                    )
                except Exception:
                    topk_chars = []
                entry = texts[b]
                if isinstance(entry, tuple):
                    s = _TopKStr(entry[0])
                    s.per_char_topk = topk_chars
                    texts[b] = (s,) + entry[1:]
                else:
                    s = _TopKStr(entry)
                    s.per_char_topk = topk_chars
                    texts[b] = s
        except Exception:
            # Defensive: if the top-K computation fails for any reason, leave
            # the original (texts, scores) untouched so the pipeline is
            # unaffected. Downstream consumers fall back to CTC top-1.
            pass
        return texts, scores

    return patched_call


_PATCH_STATE: Dict[str, Any] = {"applied": False, "orig": None}


def _apply_patch() -> bool:
    """Patch CTCLabelDecode.__call__. Idempotent."""
    try:
        mod = importlib.import_module(
            "paddlex.inference.models.text_recognition.processors"
        )
    except Exception:
        return False
    cls = getattr(mod, "CTCLabelDecode", None)
    if cls is None:
        return False
    if _PATCH_STATE["applied"]:
        return True
    _PATCH_STATE["orig"] = cls.__call__
    cls.__call__ = _make_patched_ctc_call(cls.__call__)
    _PATCH_STATE["applied"] = True
    return True


def ensure_patched() -> bool:
    """(Re-)apply the CTC top-K patch. Call after `import paddleocr` /
    `import paddlex` if the import-time apply returned False."""
    return _apply_patch() or _PATCH_STATE["applied"]


# Apply on import. If paddlex hasn't been loaded yet (e.g. this module is
# imported before paddleocr), _apply_patch() returns False and the caller
# must invoke ensure_patched() after importing paddleocr.
_apply_patch()


__all__ = ["ensure_patched", "TOPK"]
