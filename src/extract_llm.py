#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
通用箱贴信息提取模块 — LLM 语义抽取（无模板空间匹配）

架构：
  1. 图像标准化 + OCR（复用 match1 + standardize_label_ocr）
  2. 加载模板 JSON 作为字段 schema（定义要提取哪些字段 + 示例值）
  3. 构造 few-shot prompt → 可切换 LLM（DeepSeek / Qwen）→ 结构化 JSON

模板仅定义「提取什么」（字段名 + 示例），不做坐标匹配。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from match1 import XiangtieInformationExtractor
from standardize_label_ocr import attach_normalized_geometry

# ---------------------------------------------------------------------------
# LLM API 配置
# ---------------------------------------------------------------------------
LLM_PROVIDER: str = os.environ.get("LLM_PROVIDER", "").strip().lower()

DEEPSEEK_API_KEY: str = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_API_BASE: str = os.environ.get("DEEPSEEK_API_BASE", "https://api.deepseek.com").rstrip("/")
DEEPSEEK_MODEL: str = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")

QWEN_API_KEY: str = os.environ.get("DASHSCOPE_API_KEY", os.environ.get("QWEN_API_KEY", ""))
QWEN_API_BASE: str = os.environ.get(
    "QWEN_API_BASE",
    "https://dashscope.aliyuncs.com/compatible-mode/v1",
).rstrip("/")
QWEN_MODEL: str = os.environ.get("QWEN_MODEL", "qwen3.6-plus")

LLM_API_KEY: str = os.environ.get("LLM_API_KEY", "")
LLM_API_BASE: str = os.environ.get("LLM_API_BASE", "").rstrip("/")
LLM_MODEL: str = os.environ.get("LLM_MODEL", "")

# ---------------------------------------------------------------------------
# 模板目录（存放 type*-*annotation.json）
# ---------------------------------------------------------------------------
DEFAULT_TEMPLATE_DIR: str = os.environ.get(
    "XIANGTIE_TEMPLATE_DIR",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "templates")
)


def resolve_llm_config(
    api_key: str = "",
    api_base: str = "",
    model: str = "",
    provider: str = "",
) -> Tuple[str, str, str, str]:
    chosen = (provider or os.environ.get("LLM_PROVIDER", LLM_PROVIDER) or "").strip().lower()

    if not chosen:
        if api_base or model:
            chosen = "custom"
        elif api_key:
            if api_key == DEEPSEEK_API_KEY:
                chosen = "deepseek"
            elif api_key == QWEN_API_KEY:
                chosen = "qwen"
            else:
                chosen = "custom"
        elif LLM_API_KEY:
            chosen = "custom"
        elif QWEN_API_KEY:
            chosen = "qwen"
        else:
            chosen = "deepseek"

    if chosen == "qwen":
        key = api_key or QWEN_API_KEY
        base = (api_base or QWEN_API_BASE).rstrip("/")
        model_name = model or QWEN_MODEL
    elif chosen == "deepseek":
        key = api_key or DEEPSEEK_API_KEY
        base = (api_base or DEEPSEEK_API_BASE).rstrip("/")
        model_name = model or DEEPSEEK_MODEL
    else:
        key = api_key or LLM_API_KEY or QWEN_API_KEY or DEEPSEEK_API_KEY
        base = (api_base or LLM_API_BASE or QWEN_API_BASE or DEEPSEEK_API_BASE).rstrip("/")
        model_name = model or LLM_MODEL or QWEN_MODEL or DEEPSEEK_MODEL

    if not key:
        raise ValueError(f"{chosen or 'llm'} API Key 未配置")
    if not base:
        raise ValueError(f"{chosen or 'llm'} API Base 未配置")
    if not model_name:
        raise ValueError(f"{chosen or 'llm'} 模型名未配置")

    return chosen, key, base, model_name


# ==========================================
# 模块1：模板 Schema 加载 + 自动格式推断
# ==========================================
def infer_format_from_example(example: str) -> Dict[str, Any]:
    """
    从一个示例值自动推断字段格式约束。

    推断逻辑：
    1. 长度：固定为示例的长度
    2. 每个位置的字符类型：字母(A) / 数字(D) / 特殊(S)
    3. 合并连续相同类型生成正则
    4. 生成人类可读的格式描述

    例:
      "B250245288"  → ^[A-Z]\d{9}$        "1位字母+9位数字，共10位"
      "6000874047"  → ^\d{10}$             "10位数字"
      "NF0A8GKDJK3XL" → ^[A-Z]{2}\d[A-Z]\d[A-Z]{2}\d[A-Z]{2}\d[A-Z]{2}$ → 简化为 ^[A-Z0-9]{14}$
      "IY6499"      → ^[A-Z]{2}\d{4}$     "2位字母+4位数字，共6位"
      "M/6"         → ^[A-Z]/\d$           "1位字母+/+1位数字"
    """
    if not example:
        return {"pattern": "", "format_desc": "", "char_mask": ""}

    # 分析每个字符的类型
    char_types = []
    for ch in example:
        if ch.isalpha():
            char_types.append("A")
        elif ch.isdigit():
            char_types.append("D")
        else:
            char_types.append("S")

    # 合并连续相同类型，生成正则
    groups = []
    i = 0
    while i < len(char_types):
        t = char_types[i]
        count = 1
        while i + count < len(char_types) and char_types[i + count] == t:
            count += 1
        groups.append((t, count, example[i:i + count]))
        i += count

    # 判断是否全部是同一类型（纯数字、纯字母、纯混合）
    type_set = set(char_types)
    has_special = "S" in type_set
    only_digits = type_set == {"D"}
    only_alpha = type_set == {"A"}
    mixed_ad = type_set == {"A", "D"}

    # 策略：如果字母和数字频繁交替（>3次切换），用宽泛的 [A-Z0-9]{n}
    # 否则按分组生成精确正则
    switches = sum(1 for j in range(1, len(char_types)) if char_types[j] != char_types[j - 1])

    regex_parts = []
    desc_parts = []

    if not has_special and switches > 3:
        # 频繁交替 → 字母数字混合，长度允许±20%浮动
        min_len = max(1, int(len(example) * 0.8))
        max_len = int(len(example) * 1.2)
        regex_parts.append(f"[A-Z0-9]{{{min_len},{max_len}}}")
        desc_parts.append(f"{min_len}-{max_len}位字母数字混合")
    else:
        for t, count, literal in groups:
            if t == "D":
                if count <= 2:
                    # 短数字字段（如数量）：允许1-5位浮动
                    regex_parts.append(f"\\d{{1,5}}")
                    desc_parts.append(f"数字")
                else:
                    regex_parts.append(f"\\d{{{count}}}")
                    desc_parts.append(f"{count}位数字")
            elif t == "A":
                if count <= 2 and len(groups) == 1:
                    # 短纯字母字段（如尺码 M/L/XL）：允许1-5位
                    regex_parts.append(f"[A-Z]{{1,5}}")
                    desc_parts.append(f"字母")
                else:
                    regex_parts.append(f"[A-Z]{{{count}}}" if count > 1 else "[A-Z]")
                    desc_parts.append(f"{count}位字母")
            else:  # S - special chars, match literally
                escaped = re.escape(literal)
                regex_parts.append(escaped)
                desc_parts.append(f"'{literal}'")

    pattern = "^" + "".join(regex_parts) + "$"
    char_mask = "".join(char_types)
    if len(example) <= 2 and not has_special:
        format_desc = "+".join(desc_parts)  # 短字段不标注精确位数
    else:
        format_desc = "+".join(desc_parts) + f"，共{len(example)}位"

    return {
        "pattern": pattern,
        "format_desc": format_desc,
        "char_mask": char_mask,
        "length": len(example),
    }


def load_template_schema(template_path: str) -> Dict[str, Any]:
    """
    从模板 annotation JSON 加载字段 schema。
    自动从示例值推断格式约束（不依赖手写正则）。
    """
    with open(template_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    image_size = data.get("image_size", [1, 1])
    img_w = max(float(image_size[0]), 1)
    img_h = max(float(image_size[1]), 1)

    fields = []
    for ann in data.get("annotations", []):
        example = ann.get("识别内容", "")
        inferred = infer_format_from_example(example)

        field = {
            "name": ann.get("类别", "unknown"),
            "example": example,
            "pattern": inferred["pattern"],
            "format_desc": inferred["format_desc"],
            "char_mask": inferred.get("char_mask", ""),
            "expected_length": inferred.get("length", 0),
        }

        # 将坐标转为语义位置描述（对透视变换鲁棒）
        coord = ann.get("坐标信息")
        if coord:
            cy = float(coord.get("中心Y", 0)) / img_h
            cx = float(coord.get("中心X", 0)) / img_w
            # 垂直位置
            if cy < 0.33:
                v_pos = "上部"
            elif cy < 0.66:
                v_pos = "中部"
            else:
                v_pos = "下部"
            # 水平位置
            if cx < 0.33:
                h_pos = "左侧"
            elif cx < 0.66:
                h_pos = "中间"
            else:
                h_pos = "右侧"
            field["semantic_position"] = f"{v_pos}{h_pos}"

        fields.append(field)
    return {"fields": fields, "source": template_path}


def load_all_templates(template_dir: str) -> Dict[str, Dict[str, Any]]:
    """加载目录下所有模板，返回 {type_key: schema_dict}"""
    templates = {}
    if not os.path.isdir(template_dir):
        return templates

    for fname in sorted(os.listdir(template_dir)):
        if not fname.endswith(".json"):
            continue
        # 从文件名提取 type key：type1-1annotation.json → type1
        type_key = fname.split("-")[0] if "-" in fname else os.path.splitext(fname)[0]
        path = os.path.join(template_dir, fname)
        try:
            templates[type_key] = load_template_schema(path)
        except Exception as e:
            print(f"[警告] 加载模板 {fname} 失败: {e}")
    return templates


def build_schema_prompt_block(schema: Dict[str, Any]) -> str:
    """将 schema 转换为 LLM 可读的字段列表"""
    lines = []
    for f in schema.get("fields", []):
        parts = [f'字段名: "{f["name"]}"', f'示例值: "{f["example"]}"']
        lines.append(f'  - {", ".join(parts)}')
    return "\n".join(lines)


def build_all_templates_prompt(templates: Dict[str, Dict[str, Any]], only_type: Optional[str] = None) -> str:
    """构建模板 few-shot 参考。only_type 指定时只返回该类型的 prompt。"""
    blocks = []
    for type_key, schema in templates.items():
        if only_type and type_key != only_type:
            continue
        block = f"【{type_key} 标签类型】\n{build_schema_prompt_block(schema)}"
        blocks.append(block)
    return "\n\n".join(blocks)


# 结构化分类器 (泛化性强，不硬编码品牌值)
_STRUCTURAL_SCHEMAS_CACHE = None


def _get_structural_schemas(template_dir: str):
    global _STRUCTURAL_SCHEMAS_CACHE
    if _STRUCTURAL_SCHEMAS_CACHE is None:
        try:
            from structural_classifier import build_all_schemas
            template_paths = {}
            for fname in sorted(os.listdir(template_dir)):
                if not fname.endswith(".json"):
                    continue
                type_key = fname.split("-")[0] if "-" in fname else os.path.splitext(fname)[0]
                template_paths[type_key] = os.path.join(template_dir, fname)
            _STRUCTURAL_SCHEMAS_CACHE = build_all_schemas(template_paths)
        except Exception as e:
            print(f"[警告] 结构化分类器加载失败: {e}")
            _STRUCTURAL_SCHEMAS_CACHE = {}
    return _STRUCTURAL_SCHEMAS_CACHE


def classify_template_structural(ocr_text: str, template_dir: str) -> Tuple[Optional[str], float]:
    """用结构化分类器判断模板类型。返回 (type_id, confidence)。"""
    if not ocr_text or not ocr_text.strip():
        return None, 0.0
    schemas = _get_structural_schemas(template_dir)
    if not schemas:
        return None, 0.0
    try:
        from structural_classifier import classify_structural
        best_tid, best_score, _ = classify_structural(ocr_text, schemas)
        return best_tid, best_score
    except Exception as e:
        print(f"[警告] 结构化分类失败: {e}")
        return None, 0.0


# ==========================================
# 模块2：OCR 标准化流水线
# ==========================================
def run_ocr_pipeline(
    extractor: XiangtieInformationExtractor,
    image_path: str,
    temp_dir: str,
) -> Tuple[Optional[np.ndarray], List[Dict[str, Any]], Dict[str, Any]]:
    """
    图像标准化 + OCR，返回 (standard_image, ocr_lines_normalized, meta)。
    与 standardize_label_ocr.run_standardize_ocr 类似但不硬拒多标签。
    """
    meta: Dict[str, Any] = {
        "input_path": os.path.abspath(image_path),
        "rotation_angle": 0,
        "standard_image_size": None,
        "error": None,
    }

    oriented_path, oriented_image, rotation_angle = extractor.apply_orientation_correction(
        image_path, temp_dir=temp_dir
    )
    meta["rotation_angle"] = rotation_angle

    if oriented_image is None:
        meta["error"] = "读取图像失败"
        return None, [], meta

    # 多次推理取 mask 并集，消除 GPU 浮点非确定性导致的边缘抖动
    import torch
    union_mask = None
    best_bbox = None
    n_infer = 3
    for _run in range(n_infer):
        if _run > 0:
            torch.manual_seed(_run * 42)
        results = extractor.model.predict(
            source=oriented_path,
            conf=0.25,
            imgsz=640,
            retina_masks=True,
            save=False,
        )

        if not results or results[0].masks is None or len(results[0].masks) == 0:
            continue

        masks_r = results[0].masks
        n = len(masks_r)
        if n > 1:
            confs = [float(results[0].boxes.conf[i].cpu()) for i in range(n)]
            best_idx = int(np.argmax(confs))
        else:
            best_idx = 0

        m = masks_r.data[best_idx].cpu().numpy()
        m = (m > 0).astype(np.uint8) * 255
        if m.shape[:2] != oriented_image.shape[:2]:
            m = cv2.resize(m, (oriented_image.shape[1], oriented_image.shape[0]))

        if union_mask is None:
            union_mask = m.copy()
        else:
            union_mask = np.maximum(union_mask, m)

        if best_bbox is None and results[0].boxes is not None and len(results[0].boxes) > best_idx:
            best_bbox = results[0].boxes.xyxy[best_idx].cpu().numpy().astype(float)

    if union_mask is None:
        meta["error"] = "未检测到箱贴"
        return None, [], meta

    mask = union_mask
    corners, _ = extractor.find_label_corners(mask, image_shape=oriented_image.shape, yolo_bbox=best_bbox)
    if corners is None:
        meta["error"] = "无法识别箱贴轮廓"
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


# ==========================================
# 模块3：LLM 抽取
# ==========================================
SYSTEM_PROMPT = """你是高级箱贴/外包装标签信息提取专家。

你将收到：
1. 【参考模板】：多种标签类型的字段定义和示例值。
2. 【待处理OCR文本】：当前箱贴的OCR识别结果（含归一化坐标）。

你的任务：
1. 首先判断当前箱贴最接近哪种模板类型。
2. 按该类型的字段定义，从OCR文本中提取对应的真实值。
3. 如果当前箱贴不匹配任何已知类型，自动推断合理的业务字段。

绝对规则：
1. 提取的值必须100%来源于OCR文本，禁止修改、捏造或拼接。
2. 同一段 OCR 文本最多分配给一个字段。
3. 找不到对应内容的字段填空字符串 ""。
4. 输出格式：{"matched_type": "typeX", "fields": {"字段名": "值", ...}}
5. 仅输出合法 JSON，不要输出任何解释或 Markdown 标记。"""


def _sort_ocr_lines(ocr_lines: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    def key(item):
        c = item.get("center_norm") or {}
        return (float(c.get("y", 0.0)), float(c.get("x", 0.0)))
    return sorted(ocr_lines, key=key)


def _ocr_to_prompt(ocr_lines: List[Dict[str, Any]]) -> str:
    sorted_lines = _sort_ocr_lines(ocr_lines)
    rows = []
    for i, it in enumerate(sorted_lines, start=1):
        t = (it.get("text") or "").strip()
        c = it.get("center_norm") or {}
        rows.append(json.dumps(
            {"idx": i, "text": t, "yx": [round(c.get("y", 0), 3), round(c.get("x", 0), 3)]},
            ensure_ascii=False
        ))
    return "\n".join(rows)


def call_llm_api(messages: List[Dict[str, str]], api_key: str,
                 api_base: str, model: str, max_retries: int = 2) -> str:
    """调用 OpenAI-compatible LLM API，带重试和响应验证"""
    if not api_key:
        raise ValueError("LLM API Key 未配置")

    normalized_base = api_base.rstrip("/")
    if normalized_base.endswith("/chat/completions"):
        url = normalized_base
    elif normalized_base.endswith("/v1"):
        url = f"{normalized_base}/chat/completions"
    else:
        url = f"{normalized_base}/v1/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "max_tokens": 1024,
    }, ensure_ascii=False).encode("utf-8")

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            req = urllib.request.Request(url, data=body, method="POST")
            req.add_header("Content-Type", "application/json; charset=utf-8")
            req.add_header("Authorization", f"Bearer {api_key}")
            with urllib.request.urlopen(req, timeout=60.0) as resp:
                raw = resp.read().decode("utf-8")
            data = json.loads(raw)
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError(f"API 响应无 choices: {raw[:500]}")
            content = choices[0].get("message", {}).get("content")
            if not isinstance(content, str) or not content.strip():
                raise RuntimeError(f"API 返回空 content")
            return content
        except Exception as e:
            last_error = e
            if attempt < max_retries:
                time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"API 调用失败 ({max_retries+1}次): {last_error}") from last_error


def parse_llm_json(content: str) -> Dict[str, Any]:
    text = (content or "").strip()
    if not text:
        raise ValueError("LLM 返回空内容")
    # 去除 markdown fence
    fence = re.match(r"^```(?:json)?\s*\n?", text, re.IGNORECASE)
    if fence:
        text = text[fence.end():]
        text = re.sub(r"\n```\s*$", "", text, flags=re.IGNORECASE).strip()
    result = json.loads(text)
    if not isinstance(result, dict):
        raise ValueError(f"LLM 返回非字典: {text[:200]}")
    return result


def extract_fields(
    ocr_lines: List[Dict[str, Any]],
    templates: Dict[str, Dict[str, Any]],
    api_key: str = "",
    api_base: str = "",
    model: str = "",
    provider: str = "",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    主抽取函数：OCR lines + 模板 schema → 字段字典。
    返回 (extracted_result, meta)
    """
    provider_name, _key, _base, _model = resolve_llm_config(
        api_key=api_key,
        api_base=api_base,
        model=model,
        provider=provider,
    )

    meta: Dict[str, Any] = {
        "ok": False,
        "error": None,
        "matched_type": None,
        "raw_response": None,
        "provider": provider_name,
        "model": _model,
    }

    if not ocr_lines:
        meta["error"] = "OCR 为空"
        return {}, meta

    # LLM 自主判断模板类型（天然泛化，基于语义理解）
    tpl_block = build_all_templates_prompt(templates) if templates else "（无预定义模板，请自动推断字段）"
    ocr_block = _ocr_to_prompt(ocr_lines)

    user_msg = (
        f"【参考模板（已知标签类型及其字段）】\n{tpl_block}\n\n"
        f"【待处理OCR文本】（JSONL，yx 为归一化坐标[y,x]）\n{ocr_block}\n\n"
        f"请分析并输出 JSON。"
    )

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]

    try:
        content = call_llm_api(messages, _key, _base, _model)
        meta["raw_response"] = content
        parsed = parse_llm_json(content)

        # 支持两种输出格式：
        #   {"matched_type": "type1", "fields": {...}}
        #   或直接 {"po": "xxx", "款号": "yyy"}
        if "fields" in parsed and isinstance(parsed["fields"], dict):
            fields = parsed["fields"]
            meta["matched_type"] = parsed.get("matched_type")
        else:
            fields = {k: v for k, v in parsed.items() if k != "matched_type"}
            meta["matched_type"] = parsed.get("matched_type")

        has_values = any(str(v).strip() for v in fields.values())
        meta["ok"] = has_values
        if not has_values:
            meta["error"] = "LLM 返回了 JSON 但所有字段为空"
        return fields, meta

    except Exception as e:
        meta["error"] = str(e)
        return {}, meta


# ==========================================
# 模块4：批量处理
# ==========================================
def process_single_image(
    extractor: XiangtieInformationExtractor,
    image_path: str,
    templates: Dict[str, Dict[str, Any]],
    api_key: str = "",
    api_base: str = "",
    model: str = "",
    provider: str = "",
    save_standard_image: Optional[str] = None,
) -> Dict[str, Any]:
    """处理单张图像，返回完整结果字典"""
    temp_dir = tempfile.mkdtemp(prefix="xt_llm_")
    start_time = time.time()
    try:
        standard_image, ocr_lines, ocr_meta = run_ocr_pipeline(extractor, image_path, temp_dir)

        saved_path = None
        if save_standard_image and standard_image is not None:
            os.makedirs(os.path.dirname(os.path.abspath(save_standard_image)) or ".", exist_ok=True)
            cv2.imwrite(save_standard_image, standard_image)
            saved_path = os.path.abspath(save_standard_image)

        if ocr_meta.get("error"):
            fields, llm_meta = {}, {"ok": False, "error": f"OCR阶段失败: {ocr_meta['error']}"}
        else:
            fields, llm_meta = extract_fields(
                ocr_lines,
                templates,
                api_key=api_key,
                api_base=api_base,
                model=model,
                provider=provider,
            )

        elapsed = time.time() - start_time
        return {
            "success": llm_meta.get("ok", False),
            "input_path": ocr_meta.get("input_path"),
            "rotation_angle_deg": ocr_meta.get("rotation_angle"),
            "standard_image_size_wh": ocr_meta.get("standard_image_size"),
            "standard_image_saved": saved_path,
            "ocr_warning": ocr_meta.get("warning"),
            "ocr_lines_count": len(ocr_lines),
            "matched_type": llm_meta.get("matched_type"),
            "extracted_fields": fields,
            "processing_time_sec": round(elapsed, 2),
            "error": llm_meta.get("error") or ocr_meta.get("error"),
        }
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def process_batch(
    image_paths: List[str],
    template_dir: str,
    api_key: str = "",
    api_base: str = "",
    model: str = "",
    provider: str = "",
    no_orientation: bool = False,
) -> Dict[str, Any]:
    """批量处理多张图像"""
    extractor = XiangtieInformationExtractor(enable_orientation_correction=not no_orientation)
    templates = load_all_templates(template_dir)

    print(f"已加载 {len(templates)} 个模板类型: {list(templates.keys())}")

    results = {}
    for i, img_path in enumerate(image_paths):
        fname = os.path.basename(img_path)
        print(f"[{i+1}/{len(image_paths)}] {fname}")
        result = process_single_image(
            extractor,
            img_path,
            templates,
            api_key=api_key,
            api_base=api_base,
            model=model,
            provider=provider,
        )
        results[fname] = result

        status = "OK" if result["success"] else "FAIL"
        matched = result.get("matched_type", "?")
        fields = result.get("extracted_fields", {})
        print(f"  {status} | type={matched} | fields={json.dumps(fields, ensure_ascii=False)}")

    ok_count = sum(1 for r in results.values() if r["success"])
    return {
        "total": len(image_paths),
        "successful": ok_count,
        "failed": len(image_paths) - ok_count,
        "results": results,
    }


# ==========================================
# 模块5：CLI 入口
# ==========================================
def main() -> None:
    parser = argparse.ArgumentParser(description="通用箱贴 LLM 信息提取（无模板空间匹配）")
    parser.add_argument("images", nargs="+", help="输入箱贴图像路径（支持多张）")
    parser.add_argument("--template-dir", default=DEFAULT_TEMPLATE_DIR,
                        help="模板 JSON 目录")
    parser.add_argument("--out-json", default=None, help="结果 JSON 输出路径")
    parser.add_argument("--no-orientation", action="store_true", help="关闭方向矫正")
    parser.add_argument("--api-key", default=None, help="LLM API Key（优先使用环境变量）")
    parser.add_argument("--provider", default=None, help="LLM 提供方：qwen / deepseek / custom")
    parser.add_argument("--api-base", default=None, help="LLM API Base URL（可选）")
    parser.add_argument("--model", default=None, help="LLM 模型名（可选）")
    args = parser.parse_args()

    api_key = args.api_key or LLM_API_KEY or QWEN_API_KEY or DEEPSEEK_API_KEY
    if not api_key:
        raise SystemExit("请设置 LLM_API_KEY / DASHSCOPE_API_KEY / DEEPSEEK_API_KEY，或使用 --api-key 参数")

    if args.provider:
        os.environ["LLM_PROVIDER"] = args.provider

    # 展开目录参数
    image_paths = []
    for p in args.images:
        if os.path.isdir(p):
            exts = (".jpg", ".jpeg", ".png", ".bmp")
            for f in sorted(os.listdir(p)):
                if any(f.lower().endswith(e) for e in exts):
                    image_paths.append(os.path.join(p, f))
        elif os.path.isfile(p):
            image_paths.append(p)
        else:
            print(f"[警告] 跳过无效路径: {p}")

    if not image_paths:
        raise SystemExit("未找到有效图像文件")

    result = process_batch(
        image_paths,
        args.template_dir,
        api_key=api_key,
        api_base=args.api_base or "",
        model=args.model or "",
        provider=args.provider or "",
        no_orientation=args.no_orientation,
    )

    out_path = args.out_json or "extraction_results.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"\n结果已保存至: {out_path}")
    print(f"成功: {result['successful']}/{result['total']}")


if __name__ == "__main__":
    main()
