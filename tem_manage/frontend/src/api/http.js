export async function getCatalog() {
  const r = await fetch("/api/templates/catalog");
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function createEmptyDraft() {
  const r = await fetch("/api/drafts/empty", { method: "POST" });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function createDraft(file) {
  const fd = new FormData();
  fd.append("file", file);
  const r = await fetch("/api/drafts", { method: "POST", body: fd });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

/** 已为草稿上传后：更换左侧原图，清空标注与标准化中间结果（与 POST /drafts 区别） */
export async function replaceDraftOriginal(id, file) {
  const fd = new FormData();
  fd.append("file", file);
  const r = await fetch(`/api/drafts/${encodeURIComponent(id)}/replace-original`, {
    method: "POST",
    body: fd,
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function getDraft(id) {
  const r = await fetch(`/api/drafts/${id}`);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function saveRawAnnotation(id) {
  const r = await fetch(`/api/drafts/${id}/save-raw`, { method: "POST" });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function patchDraft(id, body, opts = {}) {
  const r = await fetch(`/api/drafts/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: opts.signal,
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function saveDraft(id, typeKey) {
  const r = await fetch(`/api/drafts/${id}/save-draft`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type_key: typeKey }),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function commitAll(overwrite) {
  const r = await fetch("/api/drafts/commit-all", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ overwrite }),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

/** 主页：对保存未应用等草稿批量标准化并写入 templates/ */
export async function applyPendingTemplates(overwrite) {
  const r = await fetch("/api/drafts/apply-pending", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ overwrite }),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function commitOne(id, typeKey, overwrite) {
  const r = await fetch(`/api/drafts/${id}/commit`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type_key: typeKey, overwrite }),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function deleteDraft(id) {
  const r = await fetch(`/api/drafts/${id}`, { method: "DELETE" });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function deleteTemplate(id) {
  const r = await fetch(`/api/templates/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function getTemplate(id) {
  const r = await fetch(`/api/templates/${encodeURIComponent(id)}`);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

/** 磁盘模板落盘 JSON（与文件一致），用于只读预览 */
export async function getTemplateRawJson(templateId) {
  const r = await fetch(`/api/templates/${encodeURIComponent(templateId)}/raw-json`);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function ocrRegion(draftId, box) {
  const r = await fetch("/api/ocr/recognize-draft", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      draft_id: draftId,
      x1: box.x1,
      y1: box.y1,
      x2: box.x2,
      y2: box.y2,
    }),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function ocrFullPage(draftId) {
  const r = await fetch("/api/ocr/draft-fullpage", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ draft_id: draftId }),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

/** 上传箱贴图，跑主流程 OCR + LLM 抽取 */
export async function runExtraction(file) {
  const fd = new FormData();
  fd.append("file", file);
  const r = await fetch("/api/extract/run", { method: "POST", body: fd });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

/**
 * 多张图批量抽取：NDJSON 流式读取，每解析一行调用 onRecord(对象)。
 * @param {File[]} files
 * @param {(obj: Record<string, unknown>) => void} onRecord
 * @param {{ signal?: AbortSignal }} [opts]
 */
export async function runExtractionBatchStream(files, onRecord, opts = {}) {
  const fd = new FormData();
  for (const f of files) {
    fd.append("files", f);
  }
  const r = await fetch("/api/extract/run-batch-stream", {
    method: "POST",
    body: fd,
    signal: opts.signal,
  });
  if (!r.ok) {
    throw new Error(await r.text());
  }
  const reader = r.body?.getReader();
  if (!reader) {
    throw new Error("无法读取响应流");
  }
  const dec = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    buf += dec.decode(value || new Uint8Array(), { stream: !done });
    let nl;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (!line) continue;
      try {
        onRecord(JSON.parse(line));
      } catch (_) {
        // 跳过损坏行，避免单行阻断整批
      }
    }
    if (done) break;
  }
}
