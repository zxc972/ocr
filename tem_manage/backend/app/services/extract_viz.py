"""箱贴抽取结果可视化：标准图 + 匹配 OCR 区域半透明掩码 + 完整字段列表。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

_PROJECT_ROOT = Path(__file__).resolve().parents[4]

# 项目内字体放在首位，保证服务器换实例后仍能显示中文。
_CJK_FONT_CANDIDATES = (
    str(_PROJECT_ROOT / "deploy" / "fonts" / "wqy-zenhei.ttc"),
    "/usr/share/fonts/google-droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/google-droid/DroidSansFallback.ttf",
    "/usr/share/fonts/truetype/droid/DroidSansFallback.ttf",
    "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
)


def _font(size: int) -> ImageFont.FreeTypeFont:
    for fp in _CJK_FONT_CANDIDATES:
        try:
            import os

            if os.path.exists(fp):
                return ImageFont.truetype(fp, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _field_entries(fields: Dict[str, Any]) -> List[Tuple[str, str]]:
    """最终抽取字段列表（保留全部非空值，与 JSON 展示一致）。"""
    out: List[Tuple[str, str]] = []
    for key, val in fields.items():
        s = "" if val is None else str(val).strip()
        if s:
            out.append((str(key), s))
    return out


def _score_ocr_match(val: str, line: Dict[str, Any]) -> float:
    t = (line.get("text") or "").strip()
    if not t:
        return -1.0
    val_lower = val.lower()
    t_lower = t.lower()
    if val_lower == t_lower:
        return 10.0
    if val_lower not in t_lower:
        return -1.0
    score = len(val_lower) / max(len(t_lower), 1)
    if val_lower.isdigit():
        if re.search(r"(?<!\d)" + re.escape(val_lower) + r"(?!\d)", t_lower):
            score += 2.0
    else:
        if re.search(r"(^|[\s:：\-])" + re.escape(val_lower) + r"($|[\s])", t_lower):
            score += 1.0
    return score


def _match_fields_to_ocr(
    entries: Sequence[Tuple[str, str]],
    ocr_lines: List[Dict[str, Any]],
) -> List[Tuple[str, str, Optional[int], Optional[Dict[str, Any]]]]:
    """
    为每个抽取字段匹配一条 OCR 行（每条 OCR 最多匹配一次，按分数贪心分配）。
    """
    pairs: List[Tuple[float, int, int]] = []
    for fi, (_, val) in enumerate(entries):
        for oi, line in enumerate(ocr_lines):
            sc = _score_ocr_match(val, line)
            if sc >= 0:
                pairs.append((sc, fi, oi))
    pairs.sort(key=lambda x: (-x[0], x[1], x[2]))

    field_line: Dict[int, int] = {}
    used_ocr: set[int] = set()
    for _sc, fi, oi in pairs:
        if fi in field_line or oi in used_ocr:
            continue
        field_line[fi] = oi
        used_ocr.add(oi)

    result: List[Tuple[str, str, Optional[int], Optional[Dict[str, Any]]]] = []
    for fi, (key, val) in enumerate(entries):
        oi = field_line.get(fi)
        if oi is None:
            result.append((key, val, None, None))
        else:
            result.append((key, val, oi, ocr_lines[oi]))
    return result


def _scale_poly(
    poly: Any,
    sx: float,
    sy: float,
) -> Optional[np.ndarray]:
    try:
        arr = np.asarray(poly, dtype=np.float32).reshape(-1, 2)
    except (TypeError, ValueError):
        return None
    if arr.shape[0] < 3:
        return None
    arr[:, 0] *= sx
    arr[:, 1] *= sy
    return arr.astype(np.int32)


def _draw_mask_from_line(
    overlay: np.ndarray,
    line: Dict[str, Any],
    sx: float,
    sy: float,
    color_bgr: Tuple[int, int, int],
) -> bool:
    poly = line.get("polygon")
    pts = _scale_poly(poly, sx, sy) if poly else None
    if pts is not None:
        cv2.fillPoly(overlay, [pts], color_bgr)
        cv2.polylines(overlay, [pts], True, color_bgr, 2)
        return True

    cn = line.get("center_norm") or {}
    try:
        cx = float(cn.get("x", 0.5)) * overlay.shape[1]
        cy = float(cn.get("y", 0.5)) * overlay.shape[0]
    except (TypeError, ValueError):
        return False
    text = line.get("text") or ""
    bw = max(48, int(len(str(text)) * 11 * sx))
    bh = max(28, int(36 * sy))
    x1 = max(0, int(cx - bw / 2))
    y1 = max(0, int(cy - bh / 2))
    x2 = min(overlay.shape[1] - 1, int(cx + bw / 2))
    y2 = min(overlay.shape[0] - 1, int(cy + bh / 2))
    cv2.rectangle(overlay, (x1, y1), (x2, y2), color_bgr, -1)
    cv2.rectangle(overlay, (x1, y1), (x2, y2), color_bgr, 2)
    return True


def create_extract_field_mask_viz(
    std_img: np.ndarray,
    fields: Dict[str, Any],
    ocr_lines: List[Dict[str, Any]],
    *,
    elapsed_time: float = 0.0,
    matched_type: Optional[str] = None,
) -> Tuple[np.ndarray, Dict[str, Any]]:
    """
    简化可视化：标准图 + 半透明掩码标出已匹配 OCR 区域；右侧列出全部抽取字段。

    Returns:
        (bgr_image, stats)  stats 含 field_count / mask_count 供自检。
    """
    if std_img is None or std_img.size == 0:
        std_img = np.ones((600, 800, 3), dtype=np.uint8) * 255

    entries = _field_entries(fields)
    assignments = _match_fields_to_ocr(entries, ocr_lines)

    target_h = 900
    h0, w0 = std_img.shape[:2]
    new_w = max(1, int(w0 * (target_h / max(h0, 1))))
    sx = new_w / max(w0, 1)
    sy = target_h / max(h0, 1)
    ann = cv2.resize(std_img, (new_w, target_h))

    colors_rgb = [
        (220, 60, 60),
        (40, 160, 80),
        (50, 100, 220),
        (230, 140, 40),
        (150, 60, 180),
        (40, 150, 150),
        (200, 100, 100),
        (120, 120, 40),
    ]

    overlay = ann.copy()
    mask_count = 0
    for idx, (_key, _val, _oi, line) in enumerate(assignments):
        if line is None:
            continue
        rgb = colors_rgb[idx % len(colors_rgb)]
        bgr = (rgb[2], rgb[1], rgb[0])
        if _draw_mask_from_line(overlay, line, sx, sy, bgr):
            mask_count += 1

    blended = cv2.addWeighted(overlay, 0.52, ann, 0.48, 0)

    legend_w = 300
    panel_h = target_h
    panel = np.ones((panel_h, legend_w, 3), dtype=np.uint8) * 248
    pil = Image.fromarray(cv2.cvtColor(panel, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(pil)
    title_f = _font(22)
    row_f = _font(17)
    small_f = _font(15)

    draw.text((12, 12), "抽取字段", font=title_f, fill=(0, 0, 0))
    sub = f"共 {len(entries)} 项 · 已定位 {mask_count} · {elapsed_time:.1f}s"
    if matched_type:
        sub += f" · {matched_type}"
    draw.text((12, 40), sub, font=small_f, fill=(90, 90, 90))
    draw.line([(12, 62), (legend_w - 12, 62)], fill=(200, 200, 200), width=1)

    y = 72
    line_h = 34
    for idx, (key, val, _oi, line) in enumerate(assignments):
        rgb = colors_rgb[idx % len(colors_rgb)]
        tag = "●" if line is not None else "○"
        label = f"{tag}[{idx + 1}] {key}"
        draw.text((12, y), label, font=row_f, fill=rgb)
        val_show = val if len(val) <= 36 else val[:33] + "..."
        draw.text((24, y + 18), val_show, font=small_f, fill=(60, 60, 60))
        y += line_h
        if y > panel_h - 28:
            draw.text((12, y), "…", font=row_f, fill=(120, 120, 120))
            break

    panel_bgr = cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)
    out = cv2.hconcat([blended, panel_bgr])
    cv2.line(out, (new_w, 0), (new_w, panel_h), (180, 180, 180), 2)

    stats = {
        "field_count": len(entries),
        "mask_count": mask_count,
        "legend_rows": len(assignments),
    }
    return out, stats
