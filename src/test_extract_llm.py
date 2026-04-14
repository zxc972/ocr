#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量测试 extract_llm.py 通用 LLM 抽取模块（带评测指标）

对比 extracted_fields vs ground truth，支持：
- 精确匹配和模糊匹配（忽略空格）
- 按类别统计 Precision / Recall
- 输出 badcase 列表
"""

import os
import re
import glob
import json
import time
import argparse
from typing import Dict, Any, List, Tuple

from extract_llm import (
    XiangtieInformationExtractor,
    load_all_templates,
    run_ocr_pipeline,
    extract_fields,
    process_single_image,
)

# ---------------------------------------------------------------------------
# 默认路径
# ---------------------------------------------------------------------------
DEFAULT_VAL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "XT_dataset_val")
DEFAULT_GT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_results_llm")
DEFAULT_TEMPLATE_DIR = os.environ.get(
    "XIANGTIE_TEMPLATE_DIR",
    "/home/users/astar/gis/tpcongs/scratch/OCR/templates"
)
DEFAULT_OUTPUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_results_extract_llm")


def normalize_for_comparison(s: str) -> str:
    """模糊匹配：去除空格、统一大小写"""
    return re.sub(r'\s+', '', str(s).strip()).upper()


def evaluate_extraction(
    extracted: Dict[str, str],
    ground_truth: Dict[str, str],
    fuzzy: bool = True,
) -> Tuple[int, int, int, bool, List[Dict]]:
    """
    评估提取结果。
    返回 (tp, fp, fn, is_badcase, error_details)
    """
    errors = []
    tp, fp, fn = 0, 0, 0

    ext_clean = {k: str(v).strip() for k, v in extracted.items() if str(v).strip()}
    gt_clean = {k: str(v).strip() for k, v in ground_truth.items() if str(v).strip()}

    for k, v in ext_clean.items():
        if k in gt_clean:
            if fuzzy:
                match = normalize_for_comparison(v) == normalize_for_comparison(gt_clean[k])
            else:
                match = v == gt_clean[k]
            if match:
                tp += 1
            else:
                fp += 1
                errors.append({"field": k, "extracted": v, "expected": gt_clean[k], "type": "wrong_value"})
        else:
            fp += 1
            errors.append({"field": k, "extracted": v, "expected": None, "type": "extra_field"})

    for k, v in gt_clean.items():
        if k not in ext_clean:
            fn += 1
            errors.append({"field": k, "extracted": None, "expected": v, "type": "missing_field"})
        elif k in ext_clean:
            if fuzzy:
                match = normalize_for_comparison(ext_clean[k]) == normalize_for_comparison(v)
            else:
                match = ext_clean[k] == v
            if not match:
                fn += 1

    is_badcase = (fp > 0 or fn > 0)
    return tp, fp, fn, is_badcase, errors


def main():
    parser = argparse.ArgumentParser(description="批量测试通用 LLM 箱贴抽取")
    parser.add_argument("--val-dir", default=DEFAULT_VAL_DIR, help="验证集根目录")
    parser.add_argument("--gt-dir", default=DEFAULT_GT_DIR, help="GT JSON 所在目录")
    parser.add_argument("--template-dir", default=DEFAULT_TEMPLATE_DIR, help="模板目录")
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT_DIR, help="结果输出目录")
    parser.add_argument("--api-key", default=None, help="LLM API Key")
    parser.add_argument("--no-orientation", action="store_true")
    parser.add_argument("--no-fuzzy", action="store_true", help="关闭模糊匹配")
    args = parser.parse_args()

    api_key = (
        args.api_key
        or os.environ.get("LLM_API_KEY", "")
        or os.environ.get("DASHSCOPE_API_KEY", "")
        or os.environ.get("DEEPSEEK_API_KEY", "")
    )
    if not api_key:
        raise SystemExit("请设置 LLM_API_KEY / DASHSCOPE_API_KEY / DEEPSEEK_API_KEY")

    extractor = XiangtieInformationExtractor(enable_orientation_correction=not args.no_orientation)
    templates = load_all_templates(args.template_dir)
    print(f"已加载模板: {list(templates.keys())}")

    os.makedirs(args.output_dir, exist_ok=True)
    fuzzy = not args.no_fuzzy

    sub_dirs = sorted([
        d for d in os.listdir(args.val_dir)
        if os.path.isdir(os.path.join(args.val_dir, d))
    ])

    all_metrics = []
    all_badcases = []

    for subdir in sub_dirs:
        type_dir = os.path.join(args.val_dir, subdir)
        gt_path = os.path.join(args.gt_dir, f"{subdir}_accurate_result.json")

        gt_data = {}
        if os.path.exists(gt_path):
            with open(gt_path, "r", encoding="utf-8") as f:
                gt_data = json.load(f).get("results", {})
        else:
            print(f"[警告] 无 GT 文件: {gt_path}")

        img_paths = []
        for ext in ("*.jpg", "*.jpeg", "*.png", "*.JPG"):
            img_paths.extend(glob.glob(os.path.join(type_dir, ext)))
        img_paths.sort()

        print(f"\n{'='*50}")
        print(f"类别 [{subdir}] — {len(img_paths)} 张图")
        print(f"{'='*50}")

        type_tp, type_fp, type_fn = 0, 0, 0
        type_time = 0.0
        type_results = []

        for img_path in img_paths:
            fname = os.path.basename(img_path)
            start = time.time()

            result = process_single_image(extractor, img_path, templates, api_key=api_key)
            elapsed = time.time() - start
            type_time += elapsed

            gt_fields = gt_data.get(fname, {}).get("data", {})
            extracted = result.get("extracted_fields", {})

            tp, fp, fn, is_badcase, errors = evaluate_extraction(extracted, gt_fields, fuzzy=fuzzy)
            type_tp += tp
            type_fp += fp
            type_fn += fn

            status = "BAD" if is_badcase else "OK "
            print(f"  {status} {fname} ({elapsed:.1f}s) matched={result.get('matched_type','?')} "
                  f"tp={tp} fp={fp} fn={fn}")

            record = {
                "image": fname,
                "category": subdir,
                "is_badcase": is_badcase,
                "matched_type": result.get("matched_type"),
                "extracted_fields": extracted,
                "ground_truth": gt_fields,
                "errors": errors,
                "processing_time_sec": round(elapsed, 2),
            }
            type_results.append(record)

            if is_badcase:
                all_badcases.append(record)
                for e in errors:
                    print(f"      {e['type']}: {e['field']} = {e['extracted']!r} (expected {e['expected']!r})")

        prec = type_tp / max(type_tp + type_fp, 1) * 100
        rec = type_tp / max(type_tp + type_fn, 1) * 100
        avg_time = type_time / max(len(img_paths), 1)
        badcase_count = sum(1 for r in type_results if r["is_badcase"])

        metrics = {
            "category": subdir,
            "images": len(img_paths),
            "tp": type_tp, "fp": type_fp, "fn": type_fn,
            "precision": round(prec, 1),
            "recall": round(rec, 1),
            "badcases": badcase_count,
            "avg_time_sec": round(avg_time, 2),
        }
        all_metrics.append(metrics)
        print(f"\n  → Precision={prec:.1f}% Recall={rec:.1f}% Badcases={badcase_count}/{len(img_paths)}")

        # 保存每个类别的详细结果
        out_path = os.path.join(args.output_dir, f"{subdir}_results.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(type_results, f, ensure_ascii=False, indent=2)

    # 总体统计
    total_tp = sum(m["tp"] for m in all_metrics)
    total_fp = sum(m["fp"] for m in all_metrics)
    total_fn = sum(m["fn"] for m in all_metrics)
    total_imgs = sum(m["images"] for m in all_metrics)
    overall_prec = total_tp / max(total_tp + total_fp, 1) * 100
    overall_rec = total_tp / max(total_tp + total_fn, 1) * 100

    all_metrics.append({
        "category": "OVERALL",
        "images": total_imgs,
        "tp": total_tp, "fp": total_fp, "fn": total_fn,
        "precision": round(overall_prec, 1),
        "recall": round(overall_rec, 1),
        "badcases": len(all_badcases),
    })

    print(f"\n{'='*50}")
    print(f"总体: Precision={overall_prec:.1f}% Recall={overall_rec:.1f}% "
          f"Badcases={len(all_badcases)}/{total_imgs}")
    print(f"{'='*50}")

    # 保存汇总
    summary = {
        "metrics": all_metrics,
        "badcases": all_badcases,
        "config": {
            "fuzzy_matching": fuzzy,
            "template_dir": args.template_dir,
            "val_dir": args.val_dir,
        }
    }
    summary_path = os.path.join(args.output_dir, "evaluation_summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"\n评测报告已保存: {summary_path}")


if __name__ == "__main__":
    main()
