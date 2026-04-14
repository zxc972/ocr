#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Main extraction runner for the shipping-label OCR pipeline.

Pipeline stages per image:
  1. YOLO label detection + perspective correction (standard image)
  2. PP-OCRv5 server_rec with return_word_box=True
     + CTC per-char top-K monkey-patch (ctc_rerecog.py)
     + CTC per-char bbox monkey-patch (ctc_char_boxes.py)
  3. Self-supervised intra-image glyph disambiguation (intra_image_glyph.py):
     uses high-confidence chars on the SAME image as exemplars to fix
     low-confidence homoglyph predictions (0/O, Z/2, I/1, ...)
  4. LLM field extraction against the templates (Qwen / DeepSeek)
  5. Per-image JSON result + three-panel mosaic visualization

All classification is auto (LLM picks matched_type). No brand hardcoding,
no learned priors, no GT dependency.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

# The CTC monkey-patches (per-char top-K + per-char bbox) are applied on
# import. match1.py imports them as well; we import here too so they're
# guaranteed in place before paddleocr loads.
try:
    import ctc_rerecog    # noqa: F401  (monkey-patches paddlex CTCLabelDecode)
    import ctc_char_boxes # noqa: F401  (monkey-patches paddlex cal_ocr_word_box)
except Exception as _e:
    print(f"[runner] CTC monkey-patch import failed: {_e}")

from extract_llm import (
    XiangtieInformationExtractor,
    run_ocr_pipeline,
    extract_fields,
    load_all_templates,
    LLM_API_KEY,
    QWEN_API_KEY,
    DEEPSEEK_API_KEY,
    QWEN_API_BASE,
    QWEN_MODEL,
)
from intra_image_glyph import apply_intra_image_glyph_disambiguation


# ---------------------------------------------------------------------------
# Font helper (CJK-capable)
# ---------------------------------------------------------------------------
_CJK_FONT_CANDIDATES = (
    "/usr/share/fonts/google-droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/google-droid/DroidSansFallback.ttf",
    "/usr/share/fonts/truetype/droid/DroidSansFallback.ttf",
    "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
)


def get_default_font(size: int = 24) -> ImageFont.FreeTypeFont:
    for fp in _CJK_FONT_CANDIDATES:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except OSError:
                continue
    for fp in ("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
               "/usr/share/fonts/dejavu/DejaVuSans.ttf"):
        if os.path.exists(fp):
            return ImageFont.truetype(fp, size)
    return ImageFont.load_default()


def find_ocr_box_by_value(extracted_val: str, ocr_lines: list) -> Optional[dict]:
    if not extracted_val:
        return None
    val_str = str(extracted_val).strip()
    if not val_str:
        return None
    val_lower = val_str.lower()
    best_match, best_score = None, -1
    for line in ocr_lines:
        t = line.get("text", "").strip()
        if not t:
            continue
        t_lower = t.lower()
        if val_lower == t_lower:
            return line
        if val_lower in t_lower:
            score = len(val_lower) / max(len(t_lower), 1)
            if val_lower.isdigit():
                pattern = r"(?<!\d)" + re.escape(val_lower) + r"(?!\d)"
                if re.search(pattern, t_lower):
                    score += 2.0
            else:
                pattern = r"(^|[\s:：\-])" + re.escape(val_lower) + r"($|[\s])"
                if re.search(pattern, t_lower):
                    score += 1.0
            if score > best_score:
                best_score, best_match = score, line
    return best_match if best_score >= 0 else None


def create_list_style_mosaic(
    original_img_path: str,
    std_img: np.ndarray,
    fields: dict,
    ocr_lines: list,
    elapsed_time: float,
    matched_type: Optional[str] = None,
    accuracy_tag: str = "",
    disambig_swaps: Optional[List[Dict[str, Any]]] = None,
) -> np.ndarray:
    target_h = 900
    orig_img = cv2.imread(original_img_path)
    if orig_img is None:
        orig_img = np.ones((target_h, target_h, 3), np.uint8) * 255
    orig_h, orig_w = orig_img.shape[:2]
    new_orig_w = int(orig_w * (target_h / orig_h))
    orig_resized = cv2.resize(orig_img, (new_orig_w, target_h))

    ann_img = std_img.copy() if std_img is not None else orig_img.copy()
    ann_h, ann_w = ann_img.shape[:2]
    new_ann_w = int(ann_w * (target_h / ann_h))
    ann_resized = cv2.resize(ann_img, (new_ann_w, target_h))

    panel_w = 520
    panel = np.ones((target_h, panel_w, 3), dtype=np.uint8) * 250

    std_pil = Image.fromarray(cv2.cvtColor(ann_resized, cv2.COLOR_BGR2RGB))
    panel_pil = Image.fromarray(cv2.cvtColor(panel, cv2.COLOR_BGR2RGB))
    std_draw = ImageDraw.Draw(std_pil, "RGBA")
    panel_draw = ImageDraw.Draw(panel_pil, "RGBA")

    title_font = get_default_font(28)
    list_font = get_default_font(22)
    tag_font = get_default_font(20)
    small_font = get_default_font(17)

    colors = [
        (220, 20, 60), (0, 150, 0), (0, 50, 255), (255, 140, 0),
        (139, 0, 139), (0, 128, 128), (205, 92, 92), (100, 100, 0),
    ]

    panel_draw.text((20, 20), "【信息抽取结果】", font=title_font, fill=(0, 0, 0, 255))
    subtitle = f"耗时: {elapsed_time:.2f}s"
    if matched_type:
        subtitle += f"   模板: {matched_type}"
    panel_draw.text((20, 60), subtitle, font=small_font, fill=(100, 100, 100, 255))
    if accuracy_tag:
        tag_color = (200, 0, 0, 255) if "BAD" in accuracy_tag else (0, 128, 0, 255)
        panel_draw.text((20, 82), accuracy_tag, font=small_font, fill=tag_color)
    if disambig_swaps:
        n_real = sum(1 for s in disambig_swaps if "from" in s and "to" in s)
        if n_real:
            panel_draw.text(
                (20, 104),
                f"intra-image glyph swaps: {n_real}",
                font=small_font, fill=(0, 0, 200, 255)
            )
    panel_draw.line([(20, 128), (panel_w - 20, 128)], fill=(200, 200, 200, 255), width=2)

    y_offset = 140
    idx = 1
    for key, val in fields.items():
        if not val:
            continue
        color = colors[(idx - 1) % len(colors)]
        matched_line = find_ocr_box_by_value(val, ocr_lines)
        list_text = f"[{idx}] {key}: {val}"
        if matched_line and "center_norm" in matched_line:
            cy_norm = matched_line["center_norm"].get("y", 0.5)
            cx_norm = matched_line["center_norm"].get("x", 0.5)
            cx = int(cx_norm * new_ann_w)
            cy = int(cy_norm * target_h)
            line_text = matched_line.get("text", "")
            est_width = max(60, len(line_text) * 18)
            est_height = 40
            x1 = max(0, cx - est_width // 2)
            y1 = max(0, cy - est_height // 2)
            x2 = min(new_ann_w, cx + est_width // 2)
            y2 = min(target_h, cy + est_height // 2)
            std_draw.rectangle([(x1, y1), (x2, y2)],
                               fill=color + (60,), outline=color + (255,), width=2)
            r = 14
            std_draw.ellipse([(x1 - r, cy - r), (x1 + r, cy + r)],
                             fill=color + (255,), outline=(255, 255, 255, 255), width=2)
            num_str = str(idx)
            l, t, rr, b = tag_font.getbbox(num_str)
            tw, th = rr - l, b - t
            std_draw.text((x1 - tw / 2, cy - th / 2 - 2), num_str,
                          font=tag_font, fill=(255, 255, 255, 255))
            panel_draw.text((20, y_offset), list_text, font=list_font,
                            fill=color + (255,))
        else:
            panel_draw.text((20, y_offset),
                            f"[?] {key}: {val} (未匹配定位)",
                            font=list_font, fill=(150, 150, 150, 255))
        y_offset += 40
        idx += 1
        if y_offset > target_h - 50:
            break

    ann_final = cv2.cvtColor(np.array(std_pil), cv2.COLOR_RGB2BGR)
    panel_final = cv2.cvtColor(np.array(panel_pil), cv2.COLOR_RGB2BGR)
    orig_pil = Image.fromarray(cv2.cvtColor(orig_resized, cv2.COLOR_BGR2RGB))
    ImageDraw.Draw(orig_pil, "RGBA").text(
        (20, 20), "【实拍原图】", font=title_font, fill=(255, 0, 0, 255)
    )
    orig_final = cv2.cvtColor(np.array(orig_pil), cv2.COLOR_RGB2BGR)
    mosaic = cv2.hconcat([orig_final, ann_final, panel_final])
    cv2.line(mosaic, (new_orig_w, 0), (new_orig_w, target_h), (150, 150, 150), 2)
    cv2.line(mosaic, (new_orig_w + new_ann_w, 0),
             (new_orig_w + new_ann_w, target_h), (150, 150, 150), 2)
    return mosaic


def _normalize(s: Any) -> str:
    return re.sub(r"\s+", "", str(s).strip()).upper()


def evaluate_fields(extracted: Dict[str, str], gt: Dict[str, str]):
    ext = {k: str(v).strip() for k, v in extracted.items() if str(v).strip()}
    gt_c = {k: str(v).strip() for k, v in gt.items() if str(v).strip()}
    tp = fp = fn = 0
    errors: List[Dict[str, str]] = []
    for k, v in ext.items():
        if k in gt_c and _normalize(v) == _normalize(gt_c[k]):
            tp += 1
        else:
            fp += 1
            errors.append({"field": k, "extracted": v, "expected": gt_c.get(k, "")})
    for k in gt_c:
        if k not in ext or _normalize(ext.get(k, "")) != _normalize(gt_c[k]):
            fn += 1
    return tp, fp, fn, errors


def main():
    project_dir = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser()
    parser.add_argument("--val-dir", default=os.path.join(project_dir, "XT_dataset_val"))
    parser.add_argument("--gt-dir", default=os.path.join(project_dir, "test_results_llm"))
    parser.add_argument("--template-dir",
                        default=os.environ.get("XIANGTIE_TEMPLATE_DIR",
                                               "/home/users/astar/gis/tpcongs/scratch/OCR/templates"))
    parser.add_argument("--output-dir",
                        default=os.path.join(project_dir, "test_results_extraction"))
    args = parser.parse_args()

    llm_api_key = LLM_API_KEY or QWEN_API_KEY or DEEPSEEK_API_KEY
    if not llm_api_key:
        raise SystemExit("LLM_API_KEY / DASHSCOPE_API_KEY / DEEPSEEK_API_KEY env var must be set")

    os.makedirs(args.output_dir, exist_ok=True)
    badcases_dir = os.path.join(args.output_dir, "badcases")
    os.makedirs(badcases_dir, exist_ok=True)

    print(f"[runner] val_dir={args.val_dir}")
    print(f"[runner] gt_dir ={args.gt_dir}")
    print(f"[runner] out_dir={args.output_dir}")

    extractor = XiangtieInformationExtractor(enable_orientation_correction=True)
    templates = load_all_templates(args.template_dir)
    print(f"[runner] templates loaded: {list(templates.keys())}")

    overall_tp = overall_fp = overall_fn = 0
    per_type_summary: List[Dict[str, Any]] = []
    all_badcases: List[Dict[str, Any]] = []
    all_swap_logs: List[Dict[str, Any]] = []

    for type_name in sorted(["type1", "type2", "type3", "type4"]):
        img_dir = os.path.join(args.val_dir, type_name)
        if not os.path.isdir(img_dir):
            continue
        gt_path = os.path.join(args.gt_dir, f"{type_name}_accurate_result.json")
        gt_all: Dict[str, Any] = {}
        if os.path.exists(gt_path):
            with open(gt_path) as f:
                gt_all = json.load(f).get("results", {})

        out_type_dir = os.path.join(args.output_dir, type_name)
        os.makedirs(out_type_dir, exist_ok=True)

        imgs = sorted(f for f in os.listdir(img_dir)
                      if f.lower().endswith((".jpg", ".jpeg", ".png")))
        print(f"\n{'=' * 60}\n[{type_name}] {len(imgs)} images\n{'=' * 60}")

        type_tp = type_fp = type_fn = 0
        type_results: List[Dict[str, Any]] = []

        for fname in imgs:
            img_path = os.path.join(img_dir, fname)
            base_name = os.path.splitext(fname)[0]
            t_start = time.time()
            temp_dir = tempfile.mkdtemp(prefix="optC_")
            try:
                std_img, ocr_lines, ocr_meta = run_ocr_pipeline(extractor, img_path, temp_dir)
                if ocr_meta.get("error") or std_img is None:
                    print(f"  [FAIL-PIPELINE] {fname}: {ocr_meta.get('error')}")
                    continue

                # ==============================================
                # INTRA-IMAGE GLYPH DISAMBIGUATION (self-supervised)
                # Applied BEFORE LLM extraction
                # ==============================================
                corrected_lines, swap_log = apply_intra_image_glyph_disambiguation(
                    ocr_lines, std_img, return_diagnostics=True
                )
                real_swaps = [s for s in swap_log if "from" in s and "to" in s]
                if real_swaps:
                    print(f"  [INTRA-SWAP] {fname}: {len(real_swaps)} chars corrected")
                    for s in real_swaps[:5]:
                        print(f"    line[{s['line_idx']}] pos={s['pos']} "
                              f"{s['from']}->{s['to']} ncc_top1={s['score_top1']} "
                              f"ncc_top2={s['score_top2']} margin={s['margin_ctc']}")

                raw_fields, llm_meta = extract_fields(
                    corrected_lines,
                    templates,
                    api_key=llm_api_key,
                    api_base=os.environ.get("LLM_API_BASE", QWEN_API_BASE),
                    model=os.environ.get("LLM_MODEL", QWEN_MODEL),
                    provider=os.environ.get("LLM_PROVIDER", "qwen"),
                )
                matched_type = llm_meta.get("matched_type") or type_name

                elapsed = time.time() - t_start
                gt_fields = gt_all.get(fname, {}).get("data", {})
                tp, fp, fn, errors = evaluate_fields(raw_fields, gt_fields)
                type_tp += tp; type_fp += fp; type_fn += fn
                status = "BAD" if (fp + fn > 0) else "OK "
                tag = (f"BAD ({fp + fn} errors)" if fp + fn > 0
                       else f"OK ({tp}/{tp + fn} fields)")
                print(f"  {status} {fname} ({elapsed:.1f}s) type={matched_type} "
                      f"tp={tp} fp={fp} fn={fn}")

                try:
                    mosaic = create_list_style_mosaic(
                        img_path, std_img, raw_fields, corrected_lines,
                        elapsed_time=elapsed, matched_type=matched_type,
                        accuracy_tag=tag,
                        disambig_swaps=swap_log,
                    )
                    cv2.imwrite(os.path.join(out_type_dir, f"{base_name}_mosaic.jpg"), mosaic)
                except Exception as mosaic_err:
                    print(f"    [WARN] mosaic generation failed: {mosaic_err}")
                    traceback.print_exc()

                result_json = {
                    "image": fname,
                    "matched_type": matched_type,
                    "elapsed_sec": round(elapsed, 3),
                    "fields": raw_fields,
                    "gt": gt_fields,
                    "tp": tp, "fp": fp, "fn": fn,
                    "errors": errors,
                    "is_badcase": bool(errors),
                    "intra_image_swaps": real_swaps,
                }
                with open(os.path.join(out_type_dir, f"{base_name}_result.json"),
                          "w", encoding="utf-8") as rf:
                    json.dump(result_json, rf, ensure_ascii=False, indent=2)

                if real_swaps:
                    all_swap_logs.append({"image": f"{type_name}/{fname}",
                                          "swaps": real_swaps})

                if errors:
                    bad_type_dir = os.path.join(badcases_dir, type_name)
                    os.makedirs(bad_type_dir, exist_ok=True)
                    src_mosaic = os.path.join(out_type_dir, f"{base_name}_mosaic.jpg")
                    if os.path.exists(src_mosaic):
                        shutil.copy(src_mosaic,
                                    os.path.join(bad_type_dir, f"{base_name}_badcase.jpg"))
                    with open(os.path.join(bad_type_dir, f"{base_name}_badcase.json"),
                              "w", encoding="utf-8") as bf:
                        json.dump(result_json, bf, ensure_ascii=False, indent=2)
                    all_badcases.append(result_json)

                type_results.append(result_json)

            except Exception as ex:
                print(f"  [EXC] {fname}: {ex}")
                traceback.print_exc()
            finally:
                shutil.rmtree(temp_dir, ignore_errors=True)

        prec = 100 * type_tp / max(type_tp + type_fp, 1)
        rec = 100 * type_tp / max(type_tp + type_fn, 1)
        bad_n = sum(1 for r in type_results if r["is_badcase"])
        avg_t = round(sum(r["elapsed_sec"] for r in type_results) / max(len(type_results), 1), 2)
        print(f"  -> precision={prec:.1f}% recall={rec:.1f}% badcases={bad_n}/{len(imgs)} avg_time={avg_t}s")
        overall_tp += type_tp; overall_fp += type_fp; overall_fn += type_fn
        per_type_summary.append({
            "category": type_name,
            "images": len(imgs),
            "tp": type_tp, "fp": type_fp, "fn": type_fn,
            "precision": round(prec, 1), "recall": round(rec, 1),
            "badcases": bad_n, "avg_time_sec": avg_t,
        })
        with open(os.path.join(args.output_dir, f"{type_name}_results.json"),
                  "w", encoding="utf-8") as f:
            json.dump(type_results, f, ensure_ascii=False, indent=2)

    total_imgs = sum(s["images"] for s in per_type_summary)
    overall_bad = sum(s["badcases"] for s in per_type_summary)
    o_prec = 100 * overall_tp / max(overall_tp + overall_fp, 1)
    o_rec = 100 * overall_tp / max(overall_tp + overall_fn, 1)
    per_type_summary.append({
        "category": "OVERALL",
        "images": total_imgs,
        "tp": overall_tp, "fp": overall_fp, "fn": overall_fn,
        "precision": round(o_prec, 1), "recall": round(o_rec, 1),
        "badcases": overall_bad, "avg_time_sec": None,
    })
    with open(os.path.join(args.output_dir, "evaluation_summary.json"),
              "w", encoding="utf-8") as f:
        json.dump({
            "metrics": per_type_summary,
            "badcases": all_badcases,
            "intra_image_swaps_log": all_swap_logs,
        }, f, ensure_ascii=False, indent=2)
    print(f"\n===== OPTION C FINAL =====")
    for s in per_type_summary:
        print(f"  {s['category']:10s} images={s['images']:3d} tp={s['tp']:3d} "
              f"fp={s['fp']:2d} fn={s['fn']:2d} prec={s['precision']}% "
              f"bad={s['badcases']}")
    print(f"Total intra-image swaps: {sum(len(e['swaps']) for e in all_swap_logs)} "
          f"across {len(all_swap_logs)} images")
    print(f"Saved: {args.output_dir}")


if __name__ == "__main__":
    main()
