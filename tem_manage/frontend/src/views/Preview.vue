<template>
  <div v-loading="loading" class="preview-page">
    <header class="preview-head">
      <el-page-header @back="goBack" content="查看详情（只读）" />
      <el-tag type="info" effect="plain" size="small">仅可浏览与返回，不可修改</el-tag>
    </header>

    <p v-if="errorHint" class="err-banner">{{ errorHint }}</p>

    <div v-else class="preview-split">
      <section class="pane-left">
        <h3 class="block-title">原图被标注可视化</h3>
        <div class="img-wrap">
          <img class="viz-img" :src="vizUrl" alt="标注可视化" @error="onPreviewImgErr" />
          <p v-if="vizErr" class="err">当前无法加载示意图像，可稍后重试或使用「刷新」。</p>
        </div>
      </section>

      <aside class="pane-right">
        <h3 class="block-title">标注条目</h3>
        <div class="list-readonly">
          <div v-for="(row, idx) in annRows" :key="idx" class="ann-item">
            <div class="ann-item-head">第 {{ idx + 1 }} 条</div>
            <dl class="ann-dl">
              <div class="ann-row">
                <dt>识别内容</dt>
                <dd>{{ row.content || "—" }}</dd>
              </div>
              <div class="ann-row">
                <dt>字段类型</dt>
                <dd>{{ row.category || "—" }}</dd>
              </div>
              <div class="ann-row">
                <dt>坐标（中心 / 宽高）</dt>
                <dd>{{ row.coord }}</dd>
              </div>
            </dl>
          </div>
          <el-empty v-if="!annRows.length" description="暂无标注数据" />
        </div>

        <el-collapse v-if="rawJsonText" class="json-collapse">
          <el-collapse-item title="原始标注文件（JSON，只读）" name="j">
            <pre class="json-pre">{{ rawJsonText }}</pre>
          </el-collapse-item>
        </el-collapse>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import * as api from "../api/http.js";

const route = useRoute();
const router = useRouter();

const kind = computed(() => String(route.params.kind || ""));
const id = computed(() => String(route.params.id || ""));

const loading = ref(true);
const errorHint = ref("");
const vizErr = ref(false);
const annRows = ref([]);
const rawJsonText = ref("");
const vizUrl = ref("");
const imgFallbackStep = ref(0);
const draftOriginalRel = ref("");

function goBack() {
  router.push({ name: "home" });
}

function onPreviewImgErr() {
  const k = kind.value;
  if (k === "disk") {
    const tid = id.value;
    if (imgFallbackStep.value === 0) {
      imgFallbackStep.value = 1;
      vizUrl.value = `/api/templates/${encodeURIComponent(tid)}/image?t=${Date.now()}`;
      return;
    }
    vizErr.value = true;
    return;
  }
  if (k === "draft") {
    const did = id.value;
    if (imgFallbackStep.value === 0 && draftOriginalRel.value) {
      imgFallbackStep.value = 1;
      vizUrl.value = `/api/drafts/${encodeURIComponent(did)}/assets/${encodeURIComponent(draftOriginalRel.value)}?t=${Date.now()}`;
      return;
    }
    vizErr.value = true;
  }
}

function fmtCoord(centerX, centerY, w, h) {
  const cx = Number(centerX);
  const cy = Number(centerY);
  const ww = Number(w);
  const hh = Number(h);
  const r = (n) => (Number.isFinite(n) ? Math.round(n * 10) / 10 : "—");
  return `${r(cx)}, ${r(cy)} / ${r(ww)} × ${r(hh)}`;
}

async function loadDisk() {
  const tid = id.value;
  imgFallbackStep.value = 0;
  draftOriginalRel.value = "";
  vizErr.value = false;
  vizUrl.value = `/api/templates/${encodeURIComponent(tid)}/original-viz?t=${Date.now()}`;

  try {
    const norm = await api.getTemplate(tid);
    annRows.value = (norm.annotations || []).map((a) => ({
      content: a.content,
      category: a.category,
      coord: fmtCoord(a.center_x, a.center_y, a.width, a.height),
    }));
  } catch (e) {
    throw new Error(String(e));
  }

  try {
    const raw = await api.getTemplateRawJson(tid);
    rawJsonText.value = JSON.stringify(raw, null, 2);
  } catch {
    rawJsonText.value = "";
  }
}

async function loadDraft() {
  const did = id.value;
  imgFallbackStep.value = 0;
  draftOriginalRel.value = "";
  vizErr.value = false;
  vizUrl.value = `/api/drafts/${encodeURIComponent(did)}/assets/viz_original.jpg?t=${Date.now()}`;

  let d;
  try {
    d = await api.getDraft(did);
  } catch (e) {
    throw new Error(String(e));
  }

  draftOriginalRel.value = (d.original_relpath || "").trim();

  annRows.value = (d.annotations || []).map((a) => ({
    content: a.content,
    category: a.category,
    coord: fmtCoord(a.center_x, a.center_y, a.width, a.height),
  }));

  try {
    const r = await fetch(`/api/drafts/${encodeURIComponent(did)}/assets/raw_annotation.json`);
    if (!r.ok) {
      rawJsonText.value = "";
      return;
    }
    const j = await r.json();
    rawJsonText.value = JSON.stringify(j, null, 2);
  } catch {
    rawJsonText.value = "";
  }
}

onMounted(async () => {
  const k = kind.value;
  if (k !== "disk" && k !== "draft") {
    ElMessage.warning("无效的预览路径");
    router.replace({ name: "home" });
    return;
  }
  loading.value = true;
  errorHint.value = "";
  try {
    if (k === "disk") {
      await loadDisk();
    } else {
      await loadDraft();
    }
  } catch (e) {
    errorHint.value = String(e);
  } finally {
    loading.value = false;
  }
});
</script>

<script>
export default { name: "PreviewView" };
</script>

<style scoped>
.preview-page {
  max-width: 1100px;
  margin: 0 auto;
  padding: 12px;
}

.preview-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 16px;
}

.err-banner {
  color: var(--el-color-danger);
  font-size: 14px;
  margin: 8px 0 16px;
}

.preview-split {
  display: grid;
  grid-template-columns: minmax(0, 58%) minmax(0, 42%);
  gap: 20px;
  align-items: start;
}

.block-title {
  margin: 0 0 10px;
  font-size: 15px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.pane-left,
.pane-right {
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  padding: 14px;
  min-height: 200px;
}

.img-wrap {
  background: var(--el-fill-color-light);
  border-radius: 8px;
  padding: 8px;
  text-align: center;
}

.viz-img {
  max-width: 100%;
  max-height: min(72vh, 820px);
  object-fit: contain;
  vertical-align: middle;
}

.err {
  font-size: 13px;
  color: var(--el-color-danger);
  margin-top: 8px;
}

.list-readonly {
  max-height: min(72vh, 720px);
  overflow: auto;
  padding-right: 4px;
}

.ann-item {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 10px;
  background: var(--el-fill-color-blank);
}

.ann-item-head {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 8px;
  color: var(--el-text-color-regular);
}

.ann-dl {
  margin: 0;
}

.ann-row {
  display: grid;
  grid-template-columns: 120px 1fr;
  gap: 8px;
  font-size: 13px;
  margin-bottom: 6px;
}

.ann-row dt {
  margin: 0;
  color: var(--el-text-color-secondary);
  font-weight: normal;
}

.ann-row dd {
  margin: 0;
  color: var(--el-text-color-primary);
  word-break: break-word;
}

.json-collapse {
  margin-top: 14px;
}

.json-pre {
  margin: 0;
  max-height: 280px;
  overflow: auto;
  font-size: 12px;
  line-height: 1.45;
  white-space: pre-wrap;
  word-break: break-all;
  background: var(--el-fill-color-light);
  padding: 10px;
  border-radius: 6px;
}

@media (max-width: 900px) {
  .preview-split {
    grid-template-columns: 1fr;
  }
}
</style>
