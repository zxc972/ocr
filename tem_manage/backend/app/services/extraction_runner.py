"""调用 xiangtie_ocr_clean/src 主流程：OCR + glyph + 模板路由 + LLM 字段抽取。"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2

from app.core.config import EXTRACTION_JOBS_DIR, TEMPLATES_DIR
from app.services.annotation_queue import enqueue_reject
from app.services.match1_import import ensure_src_path
from app.services.reject_policy import (
    evaluate_post_extract,
    evaluate_route,
    user_action_for,
)
from app.services.template_router import classify_image, router_thresholds


def _json_safe(o: Any) -> Any:
    import numpy as np

    if o is None or isinstance(o, (str, bool, int)):
        return o
    if isinstance(o, float):
        return o
    if isinstance(o, (np.floating, np.integer)):
        return float(o)
    if isinstance(o, dict):
        return {str(k): _json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_json_safe(x) for x in o]
    if isinstance(o, np.ndarray):
        return o.tolist()
    try:
        return float(o)
    except (TypeError, ValueError):
        return str(o)


def _summarize_ocr_lines(ocr_lines: List[Dict[str, Any]], limit: int = 200) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for it in ocr_lines[:limit]:
        row: Dict[str, Any] = {
            "text": (it.get("text") or "").strip(),
        }
        cn = it.get("center_norm")
        if cn is not None:
            row["center_norm"] = _json_safe(cn)
        out.append(row)
    return out


def _reject_response(
    *,
    reject_reason: str,
    error_detail: str,
    job_dir: Path,
    image_abs_path: str,
    job_id: str,
    image_name: str,
    meta_out: Dict[str, Any],
    ocr_meta: Optional[Dict[str, Any]] = None,
    route_detail: Optional[Dict[str, Any]] = None,
    matched_type: Optional[str] = None,
    ocr_preview: Optional[List[Dict[str, Any]]] = None,
    field_validation: Optional[Dict[str, Any]] = None,
    elapsed: float = 0.0,
) -> Dict[str, Any]:
    user_action = user_action_for(reject_reason)
    queue_id = f"{job_id}__{image_name}"
    try:
        enqueue_reject(
            queue_id,
            job_id=job_id,
            image_name=image_name,
            image_path=image_abs_path,
            reject_reason=reject_reason,
            user_action=user_action,
            route_detail=route_detail,
            matched_type=matched_type,
            field_keys=[],
            field_validation=field_validation,
            ocr_preview=ocr_preview,
            meta=meta_out,
        )
        queued = True
    except Exception as qe:  # noqa: BLE001
        meta_out["queue_error"] = str(qe)
        queued = False

    return {
        "success": False,
        "error": error_detail,
        "reject_reason": reject_reason,
        "user_action": user_action,
        "matched_type": matched_type,
        "extracted_fields": {},
        "fields_meta": {},
        "ocr_preview": ocr_preview or [],
        "meta": meta_out,
        "mosaic_filename": None,
        "queued_for_review": queued,
        "queue_id": queue_id if queued else None,
        "route_detail": route_detail,
        "template_match_known": matched_type is not None,
        "hint_new_template": reject_reason in (
            "NO_MATCH_TEMPLATE",
            "LOW_ROUTE_CONFIDENCE",
            "MISSING_FIELDS",
        ),
        "processing_time_sec": round(elapsed, 3),
    }


def run_extract_sync(image_abs_path: str, extractor: Any, job_dir: Path) -> Dict[str, Any]:
    ensure_src_path()

    import numpy as np

    from extract_llm import (  # type: ignore
        LLM_API_KEY,
        extract_fields,
        load_all_templates,
        run_ocr_pipeline,
    )
    from field_validate import summarize, validate_fields  # type: ignore
    from intra_image_glyph import apply_intra_image_glyph_disambiguation  # type: ignore
    from app.services.extract_viz import create_extract_field_mask_viz

    job_id = job_dir.name
    image_name = Path(image_abs_path).name
    tpl_dir = str(TEMPLATES_DIR.resolve())
    templates = load_all_templates(tpl_dir)
    thresholds = router_thresholds()

    meta_out: Dict[str, Any] = {
        "template_dir": tpl_dir,
        "templates_loaded": list(templates.keys()),
        "llm_configured": bool((LLM_API_KEY or os.environ.get("LLM_API_KEY", os.environ.get("DEEPSEEK_API_KEY", ""))).strip()),
        "router_enabled": os.environ.get("XT_DISABLE_ROUTER", "0") != "1",
        "rotation_angle_deg": None,
        "standard_image_size_wh": None,
        "ocr_warning": None,
        "processing_time_sec": 0.0,
    }

    tmp = tempfile.mkdtemp(prefix="xt_pipe_")
    t0 = time.time()
    try:
        ocr_t0 = time.perf_counter()
        standard_image, ocr_lines, ocr_meta = run_ocr_pipeline(extractor, image_abs_path, tmp)
        meta_out["ocr_time_sec"] = round(time.perf_counter() - ocr_t0, 4)
        meta_out["rotation_angle_deg"] = ocr_meta.get("rotation_angle")
        meta_out["standard_image_size_wh"] = ocr_meta.get("standard_image_size")
        meta_out["ocr_warning"] = ocr_meta.get("warning")
        meta_out["label_detection"] = ocr_meta.get("label_detection")
        meta_out["detect_source"] = ocr_meta.get("detect_source")
        meta_out["yolo_skip_reason"] = ocr_meta.get("yolo_skip_reason")
        meta_out["yolo_skip_detail"] = ocr_meta.get("yolo_skip_detail")

        if ocr_meta.get("error") or standard_image is None:
            meta_out["processing_time_sec"] = round(time.time() - t0, 3)
            return _reject_response(
                reject_reason="PIPELINE_FAILED",
                error_detail=(ocr_meta.get("error") or "OCR阶段失败").strip(),
                job_dir=job_dir,
                image_abs_path=image_abs_path,
                job_id=job_id,
                image_name=image_name,
                meta_out=meta_out,
                ocr_meta=ocr_meta,
                elapsed=meta_out["processing_time_sec"],
            )

        corrected, swap_log = apply_intra_image_glyph_disambiguation(
            ocr_lines,
            standard_image,
            return_diagnostics=True,
        )
        meta_out["intra_image_swaps"] = [s for s in swap_log if "from" in s and "to" in s]

        api_key = (LLM_API_KEY or os.environ.get("LLM_API_KEY", os.environ.get("DEEPSEEK_API_KEY", ""))).strip()
        if not api_key:
            meta_out["processing_time_sec"] = round(time.time() - t0, 3)
            return _reject_response(
                reject_reason="LLM_EXTRACT_FAILED",
                error_detail="LLM_API_KEY 未配置，无法进行 LLM 字段抽取",
                job_dir=job_dir,
                image_abs_path=image_abs_path,
                job_id=job_id,
                image_name=image_name,
                meta_out=meta_out,
                ocr_preview=_summarize_ocr_lines(corrected),
                elapsed=meta_out["processing_time_sec"],
            )

        if not templates:
            meta_out["processing_time_sec"] = round(time.time() - t0, 3)
            return _reject_response(
                reject_reason="NO_TEMPLATES",
                error_detail=f"未在模板目录中找到 JSON 模板：{tpl_dir}",
                job_dir=job_dir,
                image_abs_path=image_abs_path,
                job_id=job_id,
                image_name=image_name,
                meta_out=meta_out,
                ocr_preview=_summarize_ocr_lines(corrected),
                elapsed=meta_out["processing_time_sec"],
            )

        route_detail: Optional[Dict[str, Any]] = None
        matched_type: Optional[str] = None

        if meta_out["router_enabled"]:
            try:
                route_t0 = time.perf_counter()
                route_detail = classify_image(corrected, api_key=api_key)
                meta_out["route_time_sec"] = round(time.perf_counter() - route_t0, 4)
                meta_out["route_detail"] = route_detail
                route_reject = evaluate_route(route_detail, thresholds)
                if route_reject:
                    reason, detail = route_reject
                    meta_out["processing_time_sec"] = round(time.time() - t0, 3)
                    return _reject_response(
                        reject_reason=reason,
                        error_detail=detail or route_detail.get("reason") or reason,
                        job_dir=job_dir,
                        image_abs_path=image_abs_path,
                        job_id=job_id,
                        image_name=image_name,
                        meta_out=meta_out,
                        route_detail=route_detail,
                        matched_type=route_detail.get("matched_type"),
                        ocr_preview=_summarize_ocr_lines(corrected),
                        elapsed=meta_out["processing_time_sec"],
                    )
                matched_type = route_detail.get("matched_type")
            except Exception as re_err:  # noqa: BLE001
                meta_out["router_error"] = str(re_err)
                meta_out["processing_time_sec"] = round(time.time() - t0, 3)
                return _reject_response(
                    reject_reason="NO_MATCH_TEMPLATE",
                    error_detail=f"模板路由失败: {re_err}",
                    job_dir=job_dir,
                    image_abs_path=image_abs_path,
                    job_id=job_id,
                    image_name=image_name,
                    meta_out=meta_out,
                    ocr_preview=_summarize_ocr_lines(corrected),
                    elapsed=meta_out["processing_time_sec"],
                )
        else:
            meta_out["processing_time_sec"] = round(time.time() - t0, 3)
            return _reject_response(
                reject_reason="NO_MATCH_TEMPLATE",
                error_detail="模板路由器已禁用（XT_DISABLE_ROUTER=1）",
                job_dir=job_dir,
                image_abs_path=image_abs_path,
                job_id=job_id,
                image_name=image_name,
                meta_out=meta_out,
                ocr_preview=_summarize_ocr_lines(corrected),
                elapsed=meta_out["processing_time_sec"],
            )

        extract_t0 = time.perf_counter()
        fields, llm_meta = extract_fields(
            corrected, templates, api_key=api_key, matched_type=matched_type
        )
        meta_out["extract_time_sec"] = round(time.perf_counter() - extract_t0, 4)
        meta_out["fields_meta"] = {
            "ok": llm_meta.get("ok"),
            "extract_mode": llm_meta.get("extract_mode"),
            "llm_time_sec": llm_meta.get("llm_time_sec"),
        }

        if not llm_meta.get("ok"):
            meta_out["processing_time_sec"] = round(time.time() - t0, 3)
            return _reject_response(
                reject_reason="LLM_EXTRACT_FAILED",
                error_detail=llm_meta.get("error") or "LLM 抽取失败",
                job_dir=job_dir,
                image_abs_path=image_abs_path,
                job_id=job_id,
                image_name=image_name,
                meta_out=meta_out,
                route_detail=route_detail,
                matched_type=matched_type,
                ocr_preview=_summarize_ocr_lines(corrected),
                elapsed=meta_out["processing_time_sec"],
            )

        field_report = validate_fields(fields, type_hint=matched_type)
        field_summary = summarize(field_report)
        meta_out["field_validation"] = field_summary

        post_reject = evaluate_post_extract(
            fields, matched_type or "", templates, field_summary, ocr_meta
        )
        if post_reject:
            post_reason, post_detail = post_reject
            meta_out["processing_time_sec"] = round(time.time() - t0, 3)
            meta_out["reject_detail"] = post_detail
            return _reject_response(
                reject_reason=post_reason,
                error_detail=post_detail,
                job_dir=job_dir,
                image_abs_path=image_abs_path,
                job_id=job_id,
                image_name=image_name,
                meta_out=meta_out,
                route_detail=route_detail,
                matched_type=matched_type,
                ocr_preview=_summarize_ocr_lines(corrected),
                field_validation={
                    k: {"ok": v.get("ok"), "confidence": v.get("confidence"), "reason": v.get("reason")}
                    for k, v in field_report.items()
                },
                elapsed=meta_out["processing_time_sec"],
            )

        pipeline_elapsed = time.time() - t0
        meta_out["pipeline_time_sec"] = round(pipeline_elapsed, 3)

        mosaic_filename: Optional[str] = None
        try:
            if standard_image is not None and isinstance(standard_image, np.ndarray):
                mosaic_bgr, viz_stats = create_extract_field_mask_viz(
                    standard_image,
                    fields,
                    corrected,
                    elapsed_time=pipeline_elapsed,
                    matched_type=matched_type or "",
                )
                meta_out["viz_stats"] = viz_stats
                mop = job_dir / "mosaic.jpg"
                cv2.imwrite(str(mop), mosaic_bgr)
                mosaic_filename = mop.name

                std_path = job_dir / "standard.jpg"
                cv2.imwrite(str(std_path), standard_image)
        except Exception as viz_err:  # noqa: BLE001
            meta_out["viz_error"] = str(viz_err)

        elapsed = time.time() - t0
        meta_out["processing_time_sec"] = round(elapsed, 3)

        return {
            "success": True,
            "error": None,
            "reject_reason": None,
            "user_action": None,
            "matched_type": matched_type,
            "template_match_known": True,
            "hint_new_template": False,
            "extracted_fields": fields,
            "fields_meta": {
                "ok": llm_meta.get("ok"),
                "raw_response_preview": (llm_meta.get("raw_response") or "")[:2000]
                if llm_meta.get("raw_response")
                else None,
            },
            "ocr_preview": _summarize_ocr_lines(corrected),
            "meta": meta_out,
            "mosaic_filename": mosaic_filename,
            "queued_for_review": False,
            "queue_id": None,
            "route_detail": route_detail,
            "processing_time_sec": round(elapsed, 3),
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def prepare_job_disk(job_id: str, file_body: bytes, ext: str) -> Path:
    job_dir = EXTRACTION_JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    rel_name = f"upload{ext}"
    img_path = job_dir / rel_name
    img_path.write_bytes(file_body)
    payload_sidecar = job_dir / "request_meta.json"
    payload_sidecar.write_text(
        json.dumps({"saved_as": rel_name}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return img_path.resolve()


def run_job(job_id: str, image_abs: Path, extractor: Any) -> Dict[str, Any]:
    job_dir = EXTRACTION_JOBS_DIR / job_id
    result = run_extract_sync(str(image_abs), extractor, job_dir)
    result["job_id"] = job_id
    return result
