from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import cv2
import numpy as np
from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse
from sqlmodel import Session, select

from app.core.config import COMMITTED_DIR, TEMPLATES_DIR, XIANGTIE_ROOT
from app.db.models import Draft
from app.db.session import get_engine
from app.utils.stored_paths import resolve_image_path
from app.utils.annotation import template_response_from_disk

router = APIRouter(tags=["templates"])


def _iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _draft_created_iso(d: Draft) -> str:
    ca = d.created_at
    if ca is None:
        return _iso_utc(0.0)
    if ca.tzinfo is None:
        ca = ca.replace(tzinfo=timezone.utc)
    return ca.isoformat().replace("+00:00", "Z")


def _disk_type_keys() -> set:
    s = set()
    if not TEMPLATES_DIR.is_dir():
        return s
    for p in TEMPLATES_DIR.glob("*.json"):
        stem = p.stem
        if stem.endswith("-1annotation") and len(stem) > len("-1annotation"):
            s.add(stem[: -len("-1annotation")])
    return s


@router.get("/catalog")
def catalog():
    """合并磁盘模板与草稿列表；同 type_key 已落盘则不重复展示就绪草稿。"""
    items: List[Dict[str, Any]] = []
    disk_keys = _disk_type_keys()
    if TEMPLATES_DIR.is_dir():
        for p in sorted(TEMPLATES_DIR.glob("*.json")):
            tid = p.stem
            tk = tid[: -len("-1annotation")] if tid.endswith("-1annotation") else tid
            try:
                mtime = p.stat().st_mtime
            except OSError:
                mtime = 0.0
            items.append(
                {
                    "kind": "disk",
                    "id": tid,
                    "type_key": tk,
                    "display_name": tk or tid,
                    "created_at": _iso_utc(mtime),
                    "status_label": "应用中",
                }
            )
    engine = get_engine()
    with Session(engine) as s:
        drafts = s.exec(select(Draft).where(Draft.lifecycle != "committed")).all()
    for d in drafts:
        if d.lifecycle == "std_ready" and d.type_key and d.type_key in disk_keys:
            continue
        tk = (d.type_key or "").strip()
        disp = tk if tk else f"草稿-{d.id[:8]}"
        items.append(
            {
                "kind": "draft",
                "id": d.id,
                "type_key": d.type_key,
                "display_name": disp,
                "created_at": _draft_created_iso(d),
                "lifecycle": d.lifecycle,
                "original_relpath": d.original_relpath,
                "status_label": _draft_label(d),
                "std_status": d.std_status,
                "std_progress": d.std_progress,
                "std_message": d.std_message,
            }
        )
    return {"items": items}


def _draft_label(d: Draft) -> str:
    if d.std_status == "running":
        return "标准化中"
    if d.std_status == "error":
        return "标准化失败: " + (d.last_error or "")[:80]
    if d.lifecycle == "raw_saved":
        return "保存未应用"
    if d.lifecycle == "std_ready":
        return "标准化完成·待应用"
    if d.lifecycle == "editing":
        return "草稿编辑中"
    return d.lifecycle or "草稿"


@router.get("")
def list_templates(skip: int = 0, limit: int = 100):
    items = []
    if not TEMPLATES_DIR.is_dir():
        return {"items": [], "total": 0}
    files = sorted(TEMPLATES_DIR.glob("*.json"))
    total = len(files)
    for p in files[skip : skip + limit]:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        items.append(
            {
                "id": p.stem,
                "image_size": data.get("image_size", [0, 0]),
                "annotation_count": len(data.get("annotations", [])),
            }
        )
    return {"items": items, "total": total}


def _load_disk_template(tid: str) -> Dict[str, Any]:
    p = TEMPLATES_DIR / f"{tid}.json"
    if not p.is_file():
        raise HTTPException(404, "模板不存在")
    return json.loads(p.read_text(encoding="utf-8"))


def _preview_source(template_id: str) -> Path | None:
    type_key = template_id.removesuffix("-1annotation")
    dataset_name = {
        "TYPE4": "type4",
        "type1": "type1",
        "type2": "type2",
        "type3": "type3",
        "else1_520": "else_type520_1",
        "else2_520": "else_type520_2",
        "else3_520": "else_type520_3",
        "else4_520": "else_type520_4",
        "else5_520": "else_type520_5",
    }.get(type_key)
    if not dataset_name:
        return None
    root = XIANGTIE_ROOT / "XT_dataset" / dataset_name
    for pattern in ("*.jpg", "*.jpeg", "*.png", "*.webp", "*.bmp"):
        candidates = sorted(root.glob(pattern))
        if candidates:
            return candidates[0]
    return None


def _fallback_preview(template_id: str, data: Dict[str, Any]) -> Path | None:
    """旧模板图片丢失时，基于代表图或标注坐标生成可用预览。"""
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", template_id)
    COMMITTED_DIR.mkdir(parents=True, exist_ok=True)
    out = COMMITTED_DIR / f"{safe_id}_generated_preview.jpg"
    template_json = TEMPLATES_DIR / f"{template_id}.json"
    if out.is_file() and out.stat().st_mtime >= template_json.stat().st_mtime:
        return out

    size = data.get("image_size") or [1000, 1400]
    try:
        width, height = max(320, int(size[0])), max(320, int(size[1]))
    except (TypeError, ValueError, IndexError):
        width, height = 1000, 1400

    max_side = 1400
    scale = min(1.0, max_side / max(width, height))
    canvas_w = max(320, round(width * scale))
    canvas_h = max(320, round(height * scale))

    source = _preview_source(template_id)
    image = cv2.imread(str(source)) if source else None
    if image is None:
        image = np.full((canvas_h, canvas_w, 3), 246, dtype=np.uint8)
        cv2.putText(
            image,
            template_id.removesuffix("-1annotation"),
            (24, 48),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.0,
            (70, 70, 70),
            2,
            cv2.LINE_AA,
        )
    else:
        image = cv2.resize(image, (canvas_w, canvas_h), interpolation=cv2.INTER_AREA)

    sx = canvas_w / width
    sy = canvas_h / height
    for idx, ann in enumerate(data.get("annotations") or [], start=1):
        try:
            cx = float(ann.get("center_x", 0)) * sx
            cy = float(ann.get("center_y", 0)) * sy
            box_w = float(ann.get("width", 0)) * sx
            box_h = float(ann.get("height", 0)) * sy
        except (TypeError, ValueError):
            continue
        x1, y1 = max(0, round(cx - box_w / 2)), max(0, round(cy - box_h / 2))
        x2, y2 = min(canvas_w - 1, round(cx + box_w / 2)), min(canvas_h - 1, round(cy + box_h / 2))
        cv2.rectangle(image, (x1, y1), (x2, y2), (48, 150, 62), 2)
        cv2.putText(
            image,
            str(idx),
            (x1 + 3, max(16, y1 - 5)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (30, 90, 35),
            1,
            cv2.LINE_AA,
        )

    return out if cv2.imwrite(str(out), image) else None


@router.get("/{template_id}/raw-json")
def get_template_raw_json(template_id: str):
    """只读预览：返回落盘模板 JSON（与磁盘文件一致），含中文键标注。"""
    return _load_disk_template(template_id)


@router.get("/{template_id}")
def get_template(template_id: str):
    data = _load_disk_template(template_id)
    return template_response_from_disk(data)


@router.post("")
def create_template(data: dict = Body(...)):
    """直接创建磁盘 JSON（id 为 template_ + 8 位 hex，与草稿提交不同路径）。"""
    TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)
    tid = "template_" + uuid.uuid4().hex[:8]
    path = TEMPLATES_DIR / f"{tid}.json"
    out = {
        "image_path": data.get("image_path", ""),
        "image_size": data.get("image_size", [0, 0]),
        "annotations": data.get("annotations", []),
    }
    if data.get("original_viz_path"):
        out["original_viz_path"] = data["original_viz_path"]
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"id": tid, "ok": True}


def _sync_fingerprints_after_template_change() -> str:
    try:
        from app.services.template_router import rebuild_registry

        n = rebuild_registry()
        return f"ok ({n} types)"
    except Exception as e:  # noqa: BLE001
        return f"failed: {e}"


@router.put("/{template_id}")
def put_template(template_id: str, data: dict = Body(...)):
    p = TEMPLATES_DIR / f"{template_id}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "fingerprints": _sync_fingerprints_after_template_change()}


@router.delete("/{template_id}")
def delete_template(template_id: str):
    p = TEMPLATES_DIR / f"{template_id}.json"
    if not p.is_file():
        raise HTTPException(404, "未找到")
    p.unlink()
    return {"ok": True, "fingerprints": _sync_fingerprints_after_template_change()}


@router.get("/{template_id}/image")
def template_image(template_id: str):
    data = _load_disk_template(template_id)
    image_path = data.get("image_path")
    r = resolve_image_path(image_path)
    if r is None or not r.is_file():
        r = _fallback_preview(template_id, data)
    if r is None or not r.is_file():
        raise HTTPException(404, "标准图未找到且无法生成预览")
    return FileResponse(r, media_type="image/jpeg")


@router.get("/{template_id}/original-viz")
def template_original_viz(template_id: str):
    data = _load_disk_template(template_id)
    p = data.get("original_viz_path")
    r = resolve_image_path(p)
    if r is None or not r.is_file():
        r = _fallback_preview(template_id, data)
    if r is None or not r.is_file():
        raise HTTPException(404, "无原图标注示意且无法生成预览")
    return FileResponse(r, media_type="image/jpeg")
