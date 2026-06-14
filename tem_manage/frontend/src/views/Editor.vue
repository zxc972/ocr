<template>
  <div class="editor-page" v-loading="loading">
    <div class="editor-split">
      <!-- 左侧 60%：上传、原图、（草稿后）流程与整图词 -->
      <section class="pane-left">
        <header class="pane-left-toolbar">
          <h2 class="pane-left-title">模板编辑标注</h2>
          <div class="pane-left-actions">
            <input
              ref="fileInputRef"
              type="file"
              class="file-input-hit"
              accept="image/jpeg,image/png,image/webp,image/bmp,.jpg,.jpeg,.png,.webp,.bmp"
              :disabled="creatingDraft"
              tabindex="-1"
              aria-label="选择要上传的图片文件"
              @change="onCreateDraftFile"
            />
            <el-button type="primary" :loading="creatingDraft" @click="triggerPickFile">
              上传图片
            </el-button>
          </div>
        </header>
        <div class="pane-left-stack">
          <div class="pane-left-body">
            <template v-if="!hasUploaded">
              <div class="pane-left-empty">
                <p>请上传箱贴原图，上传后将在此显示并支持框选标注。</p>
              </div>
            </template>
            <template v-else-if="imgUrl">
              <div class="canvas-shell">
                <div class="zoom-toolbar">
                  <el-button-group size="small">
                    <el-button @click="nudgeZoom(-0.15)" :disabled="zoom <= 0.25">−</el-button>
                    <el-button disabled class="zoom-pct">{{ Math.round(zoom * 100) }}%</el-button>
                    <el-button @click="nudgeZoom(0.15)" :disabled="zoom >= 4">+</el-button>
                    <el-button @click="resetZoom">适应</el-button>
                  </el-button-group>
                </div>
                <div class="canvas-viewport" ref="viewportRef" @wheel.prevent.stop="onWheelZoom">
                  <div class="canvas-zoom-inner" :style="zoomWrapStyle">
                    <div ref="canvasInnerRef" class="canvas-inner">
                      <img
                        ref="imgRef"
                        class="img img-contain"
                        :src="imgUrl"
                        alt="标注原图"
                        @load="onImgLoad"
                        draggable="false"
                      />
                      <svg
                        v-if="nw && nh"
                        class="overlay"
                        :viewBox="`0 0 ${nw} ${nh}`"
                        @mousedown="onDown"
                        @mousemove="onMove"
                        @mouseup="onUp"
                        @mouseleave="onUp"
                      >
                        <rect
                          v-for="(a, i) in annotations"
                          :key="i"
                          :x="a.center_x - a.width / 2"
                          :y="a.center_y - a.height / 2"
                          :width="a.width"
                          :height="a.height"
                          fill="rgba(64,158,255,0.12)"
                          stroke="#409eff"
                          stroke-width="2"
                        />
                        <rect
                          v-if="drawing"
                          :x="Math.min(drawStart.x, drawCur.x)"
                          :y="Math.min(drawStart.y, drawCur.y)"
                          :width="Math.abs(drawCur.x - drawStart.x)"
                          :height="Math.abs(drawCur.y - drawStart.y)"
                          fill="rgba(103,194,58,0.15)"
                          stroke="#67c23a"
                          stroke-width="2"
                        />
                      </svg>
                    </div>
                  </div>
                </div>
              </div>
            </template>
          </div>
        </div>
      </section>

      <!-- 右侧 40%：上 80% 仅「标注条目 + 新增 + 可滚动列表」；下 20% 仅「保存」 -->
      <aside class="pane-right">
        <template v-if="!hasUploaded">
          <div class="pane-right-placeholder">
            <el-empty description="上传图片后，右侧可添加标注条目并保存" />
          </div>
        </template>
        <template v-else>
          <div class="pane-right-inner">
            <div class="pane-right-top">
              <div class="list-toolbar">
                <div class="list-toolbar-head">
                  <span class="list-toolbar-title">标注条目</span>
                  <span v-if="wordsLoading" class="words-loading-hint">整图词识别中…</span>
                </div>
                <el-button type="primary" size="small" :disabled="saving" @click="addEmptyEntry">新增</el-button>
              </div>
              <div class="list-scroll">
                <div v-for="(a, idx) in annotations" :key="idx" class="ann-card" @click.stop>
                  <div class="ann-head">
                    <span class="ann-idx">第 {{ idx + 1 }} 条</span>
                    <div class="ann-actions">
                      <el-button size="small" link type="primary" @click="setAnnotateTarget(idx)">标注</el-button>
                      <el-button size="small" link type="danger" @click="removeAnn(idx)">删除</el-button>
                    </div>
                  </div>
                  <div class="ann-fields">
                    <label class="ann-label">识别内容</label>
                    <el-autocomplete
                      v-model="a.content"
                      :fetch-suggestions="queryWholeWords"
                      placeholder="可选整图词或直接输入（框选完成自动填入 OCR）"
                      size="small"
                      clearable
                      class="ann-autocomplete"
                      @blur="persistPatchLazy"
                      @select="persistPatchLazy"
                      @keyup.enter="persistPatchLazy"
                    />

                    <label class="ann-label">坐标</label>
                    <div class="coord-line">{{ coordText(a) }}</div>

                    <label class="ann-label">字段类型</label>
                    <el-input v-model="a.category" size="small" placeholder="字段类型（全局不可重复）" @blur="persistPatchLazy" />
                  </div>
                </div>
                <p v-if="annotateTarget !== null" class="hint-annotate">
                  正在为第 {{ annotateTarget + 1 }} 条重新框选，请在左侧图上拖拽矩形。
                </p>
              </div>
            </div>

            <div class="pane-right-save">
              <div class="save-type-row">
                <label class="tk-label">模板文件名（type_key）</label>
                <el-input v-model="typeKey" size="small" placeholder="保存时 JSON 文件名，如 type5" maxlength="128" />
                <p class="tk-hint">仅字母、数字、下划线；用于生成模板文件名。</p>
              </div>
              <el-button type="success" class="btn-save-main" block :disabled="saving || !canSaveDraft" @click="onSaveRaw">
                保存
              </el-button>
            </div>
          </div>
        </template>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from "vue";
import { onBeforeRouteLeave, useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import * as api from "../api/http.js";

const route = useRoute();
const router = useRouter();
const id = computed(() => String(route.params.id || ""));

const loading = ref(true);
const creatingDraft = ref(false);
const saving = ref(false);
const draft = ref(null);
const typeKey = ref("");
const typeKeyTrim = computed(() => (typeKey.value || "").trim());
const annotations = ref([]);
const imgRef = ref(null);
const fileInputRef = ref(null);
const nw = ref(0);
const nh = ref(0);
const imgUrl = ref("");
const drawing = ref(false);
const drawStart = ref({ x: 0, y: 0 });
const drawCur = ref({ x: 0, y: 0 });
const annotateTarget = ref(null);
/** 已关联原图（服务端 original_relpath 非空） */
const hasUploaded = computed(() => !!(draft.value && draft.value.original_relpath));

const wordTags = ref([]);
const wordsLoading = ref(false);

const zoom = ref(1);
const viewportRef = ref(null);
const canvasInnerRef = ref(null);

const zoomWrapStyle = computed(() => ({
  transform: `scale(${zoom.value})`,
  transformOrigin: "center center",
  transition: "transform 0.06s ease-out",
}));

const TK_RE = /^[A-Za-z0-9_]+$/;
/** 保存时需合法 type_key（作为模板文件名 stem） */
const canSaveDraft = computed(() => TK_RE.test(typeKeyTrim.value));

/** 成功保存后跳转主页时跳过 leave PATCH，否则会触发后端将 raw_saved 降回 editing */
const skipLeavePersistOnce = ref(false);

function coordText(a) {
  const w = Number(a?.width ?? 0);
  const h = Number(a?.height ?? 0);
  if (!(w > 4 && h > 4)) return "尚未绘制矩形，请先点「标注」后在左侧拖拽框选";
  return `中心 (${fmt(a.center_x)}, ${fmt(a.center_y)}) · 宽高 (${fmt(a.width)} × ${fmt(a.height)})`;
}

function fmt(v) {
  const n = Number(v);
  if (Number.isNaN(n)) return String(v ?? "");
  return Math.round(n * 10) / 10;
}

function clientToImage(clientX, clientY) {
  const img = imgRef.value;
  if (!img) return { x: 0, y: 0 };
  const r = img.getBoundingClientRect();
  const sx = img.naturalWidth / r.width;
  const sy = img.naturalHeight / r.height;
  return {
    x: (clientX - r.left) * sx,
    y: (clientY - r.top) * sy,
  };
}

function onDown(ev) {
  if (!hasUploaded.value || !imgUrl.value) return;
  if (ev.button !== 0) return;
  const p = clientToImage(ev.clientX, ev.clientY);
  drawing.value = true;
  drawStart.value = { ...p };
  drawCur.value = { ...p };
}
function onMove(ev) {
  if (!drawing.value) return;
  drawCur.value = clientToImage(ev.clientX, ev.clientY);
}

async function onUp() {
  if (!drawing.value) return;
  drawing.value = false;
  const x1 = Math.min(drawStart.value.x, drawCur.value.x);
  const y1 = Math.min(drawStart.value.y, drawCur.value.y);
  const x2 = Math.max(drawStart.value.x, drawCur.value.x);
  const y2 = Math.max(drawStart.value.y, drawCur.value.y);
  if (x2 - x1 < 4 || y2 - y1 < 4) return;
  const w = x2 - x1;
  const h = y2 - y1;
  const cx = (x1 + x2) / 2;
  const cy = (y1 + y2) / 2;
  const box = {
    center_x: cx,
    center_y: cy,
    width: w,
    height: h,
    content: "",
    category: "",
  };
  const targetIdx = annotateTarget.value;
  if (targetIdx !== null && targetIdx >= 0 && targetIdx < annotations.value.length) {
    const prev = annotations.value[targetIdx];
    prev.center_x = box.center_x;
    prev.center_y = box.center_y;
    prev.width = box.width;
    prev.height = box.height;
    annotateTarget.value = null;
    await persistPatch();
    try {
      const { text } = await api.ocrRegion(id.value, { x1, y1, x2, y2 });
      if (text) prev.content = text;
    } catch {
      /* ignore */
    }
    return;
  }
  annotations.value.push(box);
  await persistPatch();
  const last = annotations.value.length - 1;
  try {
    const { text } = await api.ocrRegion(id.value, { x1, y1, x2, y2 });
    if (text) annotations.value[last].content = text;
  } catch {
    /* ignore */
  }
}

function onImgLoad() {
  const img = imgRef.value;
  if (img) {
    nw.value = img.naturalWidth;
    nh.value = img.naturalHeight;
  }
  resetZoom();
}

function nudgeZoom(delta) {
  zoom.value = Math.round(Math.min(4, Math.max(0.25, zoom.value + delta)) * 100) / 100;
}

function resetZoom() {
  zoom.value = 1;
}

function onWheelZoom(e) {
  const d = e.deltaY > 0 ? -0.09 : 0.09;
  nudgeZoom(d);
}

function queryWholeWords(queryString, cb) {
  const q = (queryString || "").trim().toLowerCase();
  const pool = wordTags.value || [];
  const list = !q
    ? pool.slice(0, 48)
    : pool.filter((t) => String(t).toLowerCase().includes(q)).slice(0, 48);
  cb(list.map((t) => ({ value: String(t) })));
}

async function loadBackgroundWords() {
  if (!hasUploaded.value || !id.value) return;
  wordsLoading.value = true;
  try {
    const { items } = await api.ocrFullPage(id.value);
    wordTags.value = (items || []).map((x) => x.text).filter(Boolean);
  } catch {
    wordTags.value = [];
  } finally {
    wordsLoading.value = false;
  }
}

function persistPatchLazy() {
  persistPatch().catch(() => {});
}

function triggerPickFile() {
  nextTick(() => {
    fileInputRef.value?.click();
  });
}

async function onCreateDraftFile(e) {
  const raw = e.target instanceof HTMLInputElement ? e.target : null;
  if (!raw) return;
  const f = raw.files?.[0];
  raw.value = "";
  if (!f) return;
  creatingDraft.value = true;
  try {
    const hadImage = !!(draft.value && draft.value.original_relpath);
    await api.replaceDraftOriginal(id.value, f);
    annotations.value = [];
    annotateTarget.value = null;
    nw.value = 0;
    nh.value = 0;
    await load();
    ElMessage.success(hadImage ? "已上传新原图并清空标注（可重新开始标注）" : "已上传原图，可开始标注");
  } catch (err) {
    ElMessage.error(String(err));
  } finally {
    creatingDraft.value = false;
  }
}

function setAnnotateTarget(idx) {
  if (!hasUploaded.value) return;
  annotateTarget.value = idx;
  ElMessage.info("请在左侧图像上拖拽矩形覆盖本条坐标");
}

function addEmptyEntry() {
  if (!hasUploaded.value) {
    ElMessage.warning("请先上传图片");
    return;
  }
  annotations.value.push({
    center_x: 0,
    center_y: 0,
    width: 0,
    height: 0,
    content: "",
    category: "",
  });
  persistPatch();
}

async function persistPatch(options = {}) {
  if (!id.value) return;
  const timeoutMs = Number(options.timeoutMs || 0);
  const controller = timeoutMs > 0 ? new AbortController() : null;
  const timer = controller
    ? setTimeout(() => controller.abort(), timeoutMs)
    : null;
  try {
    await api.patchDraft(
      id.value,
      {
        annotations: annotations.value,
        type_key: typeKey.value || null,
      },
      { signal: controller?.signal },
    );
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function load() {
  loading.value = true;
  try {
    const d = await api.getDraft(id.value);
    draft.value = d;
    typeKey.value = d.type_key || "";
    annotations.value = (d.annotations || []).map((x) => ({ ...x }));
    if (d.original_relpath) {
      imgUrl.value = `/api/drafts/${id.value}/assets/${d.original_relpath}?t=${Date.now()}`;
    } else {
      imgUrl.value = "";
    }
  } catch (e) {
    ElMessage.error(String(e));
    router.push({ name: "home" });
  } finally {
    loading.value = false;
  }
  await loadBackgroundWords();
}

function removeAnn(i) {
  annotations.value.splice(i, 1);
  annotateTarget.value = null;
  persistPatch();
}

async function onSaveRaw() {
  if (!canSaveDraft.value) {
    ElMessage.warning("请先在右下方填写合法的模板文件名 type_key（仅字母、数字、下划线）");
    return;
  }
  saving.value = true;
  try {
    await persistPatch();
    await api.saveRawAnnotation(id.value);
    draft.value = await api.getDraft(id.value);
    ElMessage.success("已保存（保存未应用），返回主页");
    skipLeavePersistOnce.value = true;
    await router.push({
      name: "home",
      query: { _saved: "1", _t: String(Date.now()) },
    });
  } catch (e) {
    skipLeavePersistOnce.value = false;
    ElMessage.error(String(e));
    await load();
  } finally {
    saving.value = false;
  }
}

onMounted(async () => {
  if (!id.value || String(route.params.id) === "new") {
    await router.replace({ name: "home" });
    return;
  }
  await load();
});

onBeforeRouteLeave(async () => {
  if (skipLeavePersistOnce.value) {
    skipLeavePersistOnce.value = false;
    return;
  }
  try {
    await persistPatch({ timeoutMs: 1800 });
  } catch {
    /* 返回导航不应因后台自动保存超时而被阻塞 */
  }
});
</script>

<script>
export default { name: "EditorView" };
</script>

<style scoped>
.editor-page {
  min-height: calc(100vh - 120px);
  display: flex;
  flex-direction: column;
}

/* 文档：左约 60%，右约 40% */
.editor-split {
  display: grid;
  grid-template-columns: minmax(0, 60%) minmax(0, 40%);
  gap: 16px;
  align-items: stretch;
  height: calc(100vh - 116px);
  min-height: 520px;
  box-sizing: border-box;
}

.pane-left {
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
}

.pane-left-toolbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  background: var(--el-fill-color-blank);
}

.pane-left-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.pane-left-actions {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
}

/* 占位但不使用 0×0 / pointer-events:none：避免部分浏览器拒绝对 file 程序化 click */
.file-input-hit {
  position: absolute;
  width: 0.01px;
  height: 0.01px;
  opacity: 0;
  overflow: hidden;
}

.pane-left-stack {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.pane-left-body {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: stretch;
  background: var(--el-fill-color-light);
  overflow: auto;
}

.pane-left-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  color: var(--el-text-color-secondary);
  font-size: 14px;
  text-align: center;
}

.canvas-shell {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.zoom-toolbar {
  flex-shrink: 0;
  display: flex;
  justify-content: center;
}

.zoom-pct.el-button.is-disabled {
  min-width: 64px;
}

.canvas-viewport {
  flex: 1;
  min-height: 200px;
  overflow: auto;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 12px;
  background: #f3f4f6;
}

.canvas-zoom-inner {
  display: inline-block;
  line-height: 0;
}

.canvas-inner {
  position: relative;
  display: inline-block;
}

.img.img-contain {
  display: block;
  width: auto;
  height: auto;
  max-width: 100%;
  max-height: min(78vh, 860px);
  object-fit: contain;
  user-select: none;
}

.overlay {
  position: absolute;
  left: 0;
  top: 0;
  width: 100%;
  height: 100%;
  pointer-events: auto;
  cursor: crosshair;
}

.pane-right {
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
}

.pane-right-placeholder {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 360px;
  padding: 24px;
}

/* 文档：右侧上 80%（列表）/ 下 20%（仅保存）——用 grid 行比例固定 */
.pane-right-inner {
  flex: 1;
  min-height: 0;
  height: 100%;
  display: grid;
  grid-template-rows: minmax(0, 8fr) minmax(180px, 2fr);
}

.pane-right-top {
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 12px 14px;
  overflow: hidden;
}

.list-toolbar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.list-toolbar-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.words-loading-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.list-toolbar-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-regular);
}

.list-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding-right: 2px;
}

.pane-right-save {
  min-height: 0;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 12px;
  padding: 12px 16px 14px;
  border-top: 1px solid var(--el-border-color-lighter);
  background: var(--el-fill-color-blank);
}

.save-type-row {
  width: 100%;
}

.tk-label {
  display: block;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-bottom: 6px;
}

.tk-hint {
  margin: 6px 0 0;
  font-size: 11px;
  color: var(--el-text-color-secondary);
}

.btn-save-main {
  font-weight: 600;
  width: 100%;
  max-width: 280px;
}

.ann-card {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px;
  margin-bottom: 12px;
  background: var(--el-bg-color);
}

.ann-card:last-child {
  margin-bottom: 4px;
}

.ann-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}

.ann-idx {
  font-size: 13px;
  font-weight: 500;
  color: var(--el-text-color-regular);
}

.ann-actions {
  flex-shrink: 0;
}

.ann-fields {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ann-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.ann-autocomplete {
  width: 100%;
}

.ann-input-row {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}

.ann-input-row .el-input {
  flex: 1;
  min-width: 120px;
}

.coord-line {
  font-size: 12px;
  color: var(--el-text-color-regular);
  line-height: 1.5;
  word-break: break-all;
}

.hint-annotate {
  font-size: 12px;
  color: var(--el-color-success);
  margin-top: 6px;
}

@media (max-width: 960px) {
  .editor-split {
    grid-template-columns: 1fr;
    height: auto;
    min-height: auto;
  }

  .pane-right-inner {
    min-height: 70vh;
  }

  .pane-right-top {
    flex: 1 1 auto;
    min-height: 40vh;
  }

  .pane-right-save {
    flex: 0 0 auto;
    min-height: 100px;
  }
}
</style>
