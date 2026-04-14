#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
箱贴图像 → 标准化处理 → OCR（归一化坐标）

流水线：方向矫正 → YOLO 箱贴分割（区域提取/前景掩码）→ 角点透视矫正（与背景分离并得到标准正视图）
→ PaddleOCR；文本多边形与中心点等坐标均相对标准图像宽高归一化到 [0, 1]。

不执行模板字段匹配，便于与后续 LLM 推理链路对接与单独验收。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from match1 import XiangtieInformationExtractor


def attach_normalized_geometry(
    ocr_items: List[Dict[str, Any]], image_width: int, image_height: int
) -> List[Dict[str, Any]]:
    """在 match1 的 relative/absolute 坐标基础上，增加相对标准图尺寸的归一化几何。"""
    w = float(image_width)
    h = float(image_height)
    if w <= 0 or h <= 0:
        return ocr_items

    normalized: List[Dict[str, Any]] = []
    for item in ocr_items:
        poly = np.asarray(item["polygon"], dtype=np.float64)
        poly_norm = (poly / np.array([w, h], dtype=np.float64)).tolist()

        abs_c = item["absolute_coordinates"]
        cx = float(abs_c["center_x"]) / w
        cy = float(abs_c["center_y"]) / h

        new_item = {
            "text": item["text"],
            "confidence": item["confidence"],
            "polygon": item["polygon"],            # keep raw pixel polygon for downstream crops
            "polygon_pixel": item["polygon"],
            "polygon_norm": poly_norm,
            "center_norm": {"x": cx, "y": cy},
            "bbox_size_norm": {
                "width": float(item["bbox_width"]) / w,
                "height": float(item["bbox_height"]) / h,
            },
            "relative_to_image_center_pixel": item["relative_coordinates"],
            "absolute_center_pixel": {
                "center_x": abs_c["center_x"],
                "center_y": abs_c["center_y"],
            },
        }
        # Carry forward per-character disambiguation data that the
        # downstream intra-image / NCC / noisy-channel layers need.
        for _k in ("per_char_topk", "char_polys", "char_texts",
                   "original_text", "disambiguated",
                   "disambiguation_source", "rerank_swaps"):
            if _k in item:
                new_item[_k] = item[_k]
        # Lift per_char_topk from the text-string attribute if not yet present.
        if "per_char_topk" not in new_item:
            _tk = getattr(item.get("text"), "per_char_topk", None)
            if _tk is not None:
                new_item["per_char_topk"] = _tk
        normalized.append(new_item)
    return normalized


def run_standardize_ocr(
    extractor: XiangtieInformationExtractor,
    image_path: str,
    temp_dir: str,
    require_single_label: bool = True,
) -> Tuple[Optional[Any], List[Dict[str, Any]], Dict[str, Any]]:
    """
    执行完整预处理 + OCR，返回标准图、归一化 OCR 列表、元信息。
    standard_image 为 BGR numpy 数组；失败时第一项为 None，meta['error'] 说明原因。
    """
    meta: Dict[str, Any] = {
        "input_path": os.path.abspath(image_path),
        "rotation_angle": 0,
        "standard_image_size": None,
        "error": None,
    }

    oriented_image_path, oriented_image, rotation_angle = extractor.apply_orientation_correction(
        image_path, temp_dir=temp_dir
    )
    meta["rotation_angle"] = rotation_angle

    if oriented_image is None:
        meta["error"] = "读取图像失败"
        return None, [], meta

    results = extractor.model.predict(
        source=oriented_image_path,
        conf=0.25,
        imgsz=640,
        retina_masks=True,
        save=False,
    )

    if not results or len(results) == 0 or results[0].masks is None:
        meta["error"] = "未检测到箱贴"
        return None, [], meta

    masks = results[0].masks
    n = len(masks)
    if n == 0:
        meta["error"] = "未检测到箱贴"
        return None, [], meta

    if n > 1:
        confs = [float(results[0].boxes.conf[i].cpu()) for i in range(n)]
        best_idx = int(np.argmax(confs))
        meta["warning"] = f"检测到 {n} 个箱贴 (conf={[round(c,3) for c in confs]}), 使用最高置信度 idx={best_idx}"
    else:
        best_idx = 0

    mask = masks.data[best_idx].cpu().numpy()
    mask = (mask > 0).astype(np.uint8) * 255
    if mask.shape[:2] != oriented_image.shape[:2]:
        mask = cv2.resize(mask, (oriented_image.shape[1], oriented_image.shape[0]))

    bbox = None
    if results[0].boxes is not None and len(results[0].boxes) > best_idx:
        bbox = results[0].boxes.xyxy[best_idx].cpu().numpy().astype(float)

    corners, _ = extractor.find_label_corners(mask, image_shape=oriented_image.shape, yolo_bbox=bbox)
    if corners is None:
        meta["error"] = "无法识别箱贴轮廓，可能边缘不清晰"
        return None, [], meta

    standard_image, _ = extractor.perspective_correct(oriented_image, corners)
    if standard_image is None:
        meta["error"] = "透视矫正失败"
        return None, [], meta

    sh, sw = standard_image.shape[:2]
    meta["standard_image_size"] = [int(sw), int(sh)]

    raw_ocr = extractor.perform_ocr_on_image(standard_image, temp_dir=temp_dir)
    with_relative = extractor.calculate_relative_coordinates(raw_ocr, standard_image)
    ocr_norm = attach_normalized_geometry(with_relative, sw, sh)

    return standard_image, ocr_norm, meta


def build_output_payload(
    ocr_lines: List[Dict[str, Any]],
    meta: Dict[str, Any],
    standard_image_rel_path: Optional[str] = None,
) -> Dict[str, Any]:
    payload = {
        "success": meta.get("error") is None,
        "error": meta.get("error"),
        "input_path": meta.get("input_path"),
        "rotation_angle_deg": meta.get("rotation_angle"),
        "standard_image_size_wh": meta.get("standard_image_size"),
        "standard_image_saved": standard_image_rel_path,
        "ocr_lines": ocr_lines,
    }
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="箱贴标准化 + OCR，输出归一化坐标 JSON")
    parser.add_argument("image", help="输入箱贴图像路径")
    parser.add_argument(
        "--out-json",
        default=None,
        help="结果 JSON 输出路径（默认与图像同目录同名 _standard_ocr.json）",
    )
    parser.add_argument(
        "--save-standard-image",
        default=None,
        help="将标准图保存到该路径（可选）",
    )
    parser.add_argument(
        "--no-orientation",
        action="store_true",
        help="关闭方向矫正（与 match1 初始化一致时可关闭以对比）",
    )
    parser.add_argument(
        "--allow-multiple-labels",
        action="store_true",
        help="允许多个分割实例时仍取第一个（默认要求有且仅有一张箱贴）",
    )
    args = parser.parse_args()

    if not os.path.isfile(args.image):
        raise SystemExit(f"文件不存在: {args.image}")

    out_json = args.out_json
    if not out_json:
        base, _ = os.path.splitext(args.image)
        out_json = base + "_standard_ocr.json"

    temp_dir = tempfile.mkdtemp(prefix="std_label_ocr_")
    try:
        extractor = XiangtieInformationExtractor(
            enable_orientation_correction=not args.no_orientation
        )
        standard_image, ocr_lines, meta = run_standardize_ocr(
            extractor,
            args.image,
            temp_dir,
            require_single_label=not args.allow_multiple_labels,
        )

        saved_rel = None
        if args.save_standard_image and standard_image is not None:
            out_img = os.path.abspath(args.save_standard_image)
            os.makedirs(os.path.dirname(out_img) or ".", exist_ok=True)
            cv2.imwrite(out_img, standard_image)
            saved_rel = out_img

        payload = build_output_payload(ocr_lines, meta, standard_image_rel_path=saved_rel)

        os.makedirs(os.path.dirname(os.path.abspath(out_json)) or ".", exist_ok=True)
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(json.dumps({"wrote_json": out_json, "success": payload["success"]}, ensure_ascii=False))
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
