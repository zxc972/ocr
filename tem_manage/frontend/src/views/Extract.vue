<template>
  <div class="extract-page">
    <header class="extract-head">
      <div class="extract-intro">
        <p class="eyebrow">OCR PIPELINE</p>
        <h1 class="extract-title">批量信息抽取</h1>
        <p class="extract-desc">上传实拍箱贴图，系统将逐张完成标准化、识别、模板路由与字段抽取。</p>
      </div>
      <div class="pipeline">
        <span><b>01</b> 标签检测</span>
        <el-icon><ArrowRight /></el-icon>
        <span><b>02</b> OCR</span>
        <el-icon><ArrowRight /></el-icon>
        <span><b>03</b> 模板路由</span>
        <el-icon><ArrowRight /></el-icon>
        <span><b>04</b> 字段抽取</span>
      </div>
    </header>

    <section class="extract-upload">
      <input
        ref="fileRef"
        type="file"
        multiple
        accept="image/jpeg,image/png,image/webp,image/bmp,.jpg,.jpeg,.png,.webp,.bmp"
        class="file-hit"
        tabindex="-1"
        :disabled="loading"
        @change="onPick"
      />
      <div class="upload-icon">
        <el-icon><UploadFilled /></el-icon>
      </div>
      <div class="upload-copy">
        <strong>{{ pickedFiles.length ? pickedSummary : "添加箱贴图像" }}</strong>
        <span>{{ pickedFiles.length ? "可重新选择文件，当前结果将被清空" : "支持 JPG、PNG、WebP、BMP，可一次选择多张" }}</span>
      </div>
      <div class="upload-actions">
        <el-button :disabled="loading" @click="triggerPick">
          <el-icon><FolderOpened /></el-icon>
          {{ pickedFiles.length ? "重新选择" : "选择图像" }}
        </el-button>
        <el-button type="primary" :disabled="!pickedFiles.length || loading" @click="submit">
          <el-icon><VideoPlay /></el-icon>
          {{ loading ? progressLabel : "开始抽取" }}
        </el-button>
      </div>
    </section>

    <section v-if="loading" class="task-progress" aria-live="polite">
      <div class="progress-copy">
        <div>
          <span class="progress-kicker">批次处理中</span>
          <strong>已完成 {{ batchResults.length }} / {{ pickedFiles.length }} 张</strong>
        </div>
        <span>{{ progressPercent }}%</span>
      </div>
      <el-progress
        :percentage="progressPercent"
        :show-text="false"
        :stroke-width="6"
        color="#2563eb"
      />
      <p>结果会逐张返回，当前页面可以继续浏览已完成的识别结果。</p>
    </section>

    <el-alert
      v-if="!llmHintOk"
      type="warning"
      show-icon
      :closable="false"
      title="本地 LLM 服务未就绪：几何与 OCR 仍可运行，但字段抽取会失败。"
      class="hint-alert"
    />

    <section v-if="!loading && batchResults.length" class="batch-report">
      <header class="report-head">
        <div>
          <p class="report-kicker">BATCH REPORT</p>
          <h2>本次处理报告</h2>
        </div>
        <span class="report-complete"><i></i>批次已完成</span>
      </header>

      <div class="report-metrics">
        <div class="report-metric">
          <span>处理总数</span>
          <strong>{{ batchReport.total }}</strong>
        </div>
        <div class="report-metric success">
          <span>抽取成功</span>
          <strong>{{ batchReport.success }}</strong>
        </div>
        <div class="report-metric">
          <span>拒识 / 错误</span>
          <strong>{{ batchReport.failed }}</strong>
        </div>
        <div class="report-metric">
          <span>平均处理耗时</span>
          <strong>{{ batchReport.averageTime }}<small>s</small></strong>
        </div>
        <div class="report-metric">
          <span>批次总耗时</span>
          <strong>{{ batchReport.totalTime }}<small>s</small></strong>
        </div>
      </div>

      <div class="template-summary">
        <span class="summary-label">模板命中</span>
        <div v-if="batchReport.templateHits.length" class="hit-list">
          <span v-for="item in batchReport.templateHits" :key="item.name" class="hit-item">
            <b>{{ item.name }}</b>
            <em>{{ item.count }} 次</em>
          </span>
        </div>
        <span v-else class="no-hit">本批次没有成功命中模板</span>
      </div>
    </section>

    <template v-if="batchResults.length">
      <div class="result-heading">
        <div>
          <h2>处理结果</h2>
          <span>已返回 {{ batchResults.length }} / {{ pickedFiles.length }} 项</span>
        </div>
        <span v-if="loading" class="stream-state"><i></i>流式处理中</span>
        <span v-else class="stream-state complete"><i></i>处理完成</span>
      </div>
      <el-collapse v-model="expandedNames" class="batch-collapse">
        <el-collapse-item
          v-for="(rec, idx) in batchResults"
          :key="rec.uid"
          :name="rec.uid"
        >
          <template #title>
            <span class="collapse-title">{{ idx + 1 }}. {{ rec.original_filename || rec.uid }}</span>
            <el-tag v-if="rec.error && !rec.job_id" size="small" type="danger" class="ttl-tag">跳过/错误</el-tag>
            <el-tag v-else-if="rec.success" size="small" type="success" class="ttl-tag">抽取成功</el-tag>
            <el-tag v-else-if="rec.reject_reason" size="small" type="danger" class="ttl-tag">已拒识</el-tag>
            <el-tag v-else size="small" type="warning" class="ttl-tag">未完全成功</el-tag>
          </template>

          <div class="one-result">
            <el-alert
              v-if="rec.error && !rec.job_id"
              type="error"
              :title="'错误：' + String(rec.error)"
              show-icon
              :closable="false"
            />

            <template v-if="rec.job_id">
              <el-alert
                v-if="!rec.success && rec.reject_reason"
                type="error"
                show-icon
                :closable="false"
                class="mini-alert"
              >
                <template #title>
                  <div>
                    <strong>{{ rejectReasonLabel(rec.reject_reason) }}</strong>
                    <p class="reject-action">{{ rec.user_action || "请人工复核该样本。" }}</p>
                    <p v-if="rec.queued_for_review" class="reject-queue">已加入人工复核队列（{{ rec.queue_id || "—" }}）</p>
                    <el-button
                      v-if="rec.hint_new_template"
                      size="small"
                      type="primary"
                      link
                      @click.stop="goTemplateManage"
                    >前往模板管理</el-button>
                  </div>
                </template>
              </el-alert>

              <el-alert
                v-else-if="rec.hint_new_template"
                type="warning"
                show-icon
                :closable="false"
                class="mini-alert"
              >
                <template #title>
                  <span>未匹配已登记模板。可到「模板管理」新建模板。</span>
                  <el-button size="small" type="primary" link @click.stop="goTemplateManage">前往模板管理</el-button>
                </template>
              </el-alert>

              <div v-if="rec.success" class="result-grid">
                <div class="panel raw-panel">
                  <h3>字段列表（JSON）</h3>
                  <el-descriptions :column="1" border size="small" class="meta-desc">
                    <el-descriptions-item label="匹配模板类型">
                      {{ rec.matched_type || "—" }}
                      <el-tag v-if="rec.hint_new_template" size="small" type="warning" effect="plain" class="ml6">
                        未命中库内模板键名
                      </el-tag>
                    </el-descriptions-item>
                    <el-descriptions-item label="端到端耗时(s)">
                      {{ rec.end_to_end_time_sec ?? rec.meta?.processing_time_sec ?? "—" }}
                    </el-descriptions-item>
                    <el-descriptions-item label="已加载模板">{{ (rec.meta?.templates_loaded || []).join(", ") || "—" }}</el-descriptions-item>
                  </el-descriptions>
                  <pre class="json-pre fields-json">{{ jsonFields(rec.extracted_fields) }}</pre>
                </div>

                <div class="panel viz-panel">
                  <div class="viz-toolbar">
                    <h3 class="viz-h3">可视化（标准图掩码 + 字段列表）</h3>
                    <span
                      v-if="rec.meta?.viz_stats"
                      class="viz-count"
                    >{{ rec.meta.viz_stats.field_count }} 字段 / {{ rec.meta.viz_stats.mask_count }} 已定位</span>
                    <div class="viz-actions">
                      <el-button size="small" type="primary" plain :disabled="!mosaicUrlFor(rec.job_id)" @click="openEnlarge(rec.job_id)">
                        <el-icon class="vz-ic"><ZoomIn /></el-icon>
                        放大查看
                      </el-button>
                    </div>
                  </div>
                  <div v-if="mosaicUrlFor(rec.job_id)" class="mosaic-viewport">
                    <img
                      class="mosaic-img"
                      :src="mosaicUrlFor(rec.job_id)"
                      alt="可视化拼图"
                      @click="openEnlarge(rec.job_id)"
                      @error="onMosaicError(rec.uid)"
                      @load="mosaicBad[rec.uid] = false"
                    />
                  </div>
                  <p v-if="mosaicBad[rec.uid]" class="err">无法加载可视化图（可能未生成 mosaic）</p>
                  <p v-if="!mosaicUrlFor(rec.job_id)" class="muted">无可视化路径</p>
                </div>
              </div>

              <div v-else-if="!rec.success" class="reject-empty">
                <h3 class="reject-title">拒识详情</h3>
                <el-descriptions :column="1" border size="small" class="meta-desc reject-desc">
                  <el-descriptions-item label="拒识原因">
                    {{ rejectReasonLabel(rec.reject_reason) }}
                  </el-descriptions-item>
                  <el-descriptions-item label="原因代码">
                    <code>{{ rec.reject_reason || "UNKNOWN" }}</code>
                  </el-descriptions-item>
                  <el-descriptions-item label="详细说明">
                    {{ rejectDetail(rec) }}
                  </el-descriptions-item>
                  <el-descriptions-item label="建议操作">
                    {{ rec.user_action || "请人工复核该样本。" }}
                  </el-descriptions-item>
                  <el-descriptions-item label="候选模板">
                    {{ rec.matched_type || rec.route_detail?.structural_best || "未匹配" }}
                  </el-descriptions-item>
                  <el-descriptions-item v-if="rec.route_detail" label="路由阶段">
                    {{ routeStageLabel(rec.route_detail.stage_used) }}
                  </el-descriptions-item>
                  <el-descriptions-item v-if="rec.route_detail" label="匹配置信度">
                    {{ formatScore(rec.route_detail.confidence) }}
                  </el-descriptions-item>
                  <el-descriptions-item v-if="rec.route_detail" label="候选分差">
                    {{ formatScore(rec.route_detail.margin) }}
                  </el-descriptions-item>
                  <el-descriptions-item v-if="rec.route_detail?.top_k?.length" label="Top-K 候选">
                    {{ formatTopK(rec.route_detail.top_k) }}
                  </el-descriptions-item>
                  <el-descriptions-item label="检测来源">
                    {{ detectSourceLabel(rec.meta?.detect_source) }}
                  </el-descriptions-item>
                  <el-descriptions-item label="端到端耗时(s)">
                    {{ rec.end_to_end_time_sec ?? rec.meta?.processing_time_sec ?? "—" }}
                  </el-descriptions-item>
                </el-descriptions>
              </div>
            </template>
          </div>
        </el-collapse-item>
      </el-collapse>
    </template>

    <el-dialog
      v-model="zoomVisible"
      title="可视化放大"
      width="92%"
      top="4vh"
      destroy-on-close
      class="zoom-dlg"
      append-to-body
    >
      <div class="zoom-body">
        <img v-if="zoomUrl" class="zoom-img" :src="zoomUrl" alt="放大可视化" />
      </div>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { ArrowRight, FolderOpened, UploadFilled, VideoPlay, ZoomIn } from "@element-plus/icons-vue";
import * as api from "../api/http.js";

const router = useRouter();

const loading = ref(false);
const pickedFiles = ref([]);
const fileRef = ref(null);
/** @type {import('vue').Ref<Array<Record<string, unknown> & { uid: string }>>} */
const batchResults = ref([]);
const expandedNames = ref([]);
const llmHintOk = ref(true);
/** job_id → 最近一次 URL 仅用 bust 时用 */
const mosaicBust = ref(0);

const mosaicBad = reactive({});

/** @type {import('vue').Ref<string>} */
const zoomUrl = ref("");
const zoomVisible = ref(false);

const pickedSummary = computed(() => {
  const arr = pickedFiles.value;
  if (!arr.length) return "未选择文件";
  if (arr.length === 1) return arr[0].name;
  return `已选 ${arr.length} 张：${arr.slice(0, 3).map((f) => f.name).join("、")}${arr.length > 3 ? "…" : ""}`;
});

const progressLabel = computed(() => {
  const n = batchResults.value.length;
  const t = pickedFiles.value.length;
  if (!t) return "处理中…";
  return `处理中…（已返回 ${n}/${t}）`;
});

const progressPercent = computed(() => {
  const total = pickedFiles.value.length;
  if (!total) return 0;
  return Math.min(100, Math.round((batchResults.value.length / total) * 100));
});

const batchReport = computed(() => {
  const rows = batchResults.value;
  const successful = rows.filter((row) => row.success === true);
  const durations = rows
    .map((row) => Number(row.meta?.processing_time_sec ?? row.end_to_end_time_sec))
    .filter(Number.isFinite);
  const endToEndDurations = rows.map((row) => Number(row.end_to_end_time_sec)).filter(Number.isFinite);
  const hits = new Map();

  successful.forEach((row) => {
    const name = String(row.matched_type || "未知模板");
    hits.set(name, (hits.get(name) || 0) + 1);
  });

  const average = durations.length
    ? durations.reduce((sum, value) => sum + value, 0) / durations.length
    : 0;
  const totalTime = endToEndDurations.length ? Math.max(...endToEndDurations) : 0;

  return {
    total: rows.length,
    success: successful.length,
    failed: rows.length - successful.length,
    averageTime: average.toFixed(2),
    totalTime: totalTime.toFixed(2),
    templateHits: [...hits.entries()]
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name)),
  };
});

function jsonFields(f) {
  if (!f || typeof f !== "object") return "{}";
  try {
    return JSON.stringify(f, null, 2);
  } catch {
    return String(f);
  }
}

function mosaicUrlFor(jobId) {
  if (!jobId) return "";
  return `/api/extract/jobs/${encodeURIComponent(jobId)}/mosaic?t=${mosaicBust.value}`;
}

function onMosaicError(uid) {
  mosaicBad[uid] = true;
}

function openEnlarge(jobId) {
  if (!jobId) return;
  zoomUrl.value = `/api/extract/jobs/${encodeURIComponent(jobId)}/mosaic?t=${Date.now()}`;
  zoomVisible.value = true;
}

function goTemplateManage() {
  router.push({ name: "home" });
}

const REJECT_LABELS = {
  PIPELINE_FAILED: "流水线失败",
  DETECTION_SUSPECT: "检测可疑",
  NO_MATCH_TEMPLATE: "无匹配模板",
  LOW_ROUTE_CONFIDENCE: "匹配置信度过低",
  LOW_YIELD: "抽取产出过少",
  MISSING_FIELDS: "字段内容缺失",
  LOW_FIELD_CONFIDENCE: "字段置信度过低",
  LLM_EXTRACT_FAILED: "LLM 抽取失败",
  NO_TEMPLATES: "模板库为空",
};

function rejectReasonLabel(code) {
  return REJECT_LABELS[code] || code || "拒识";
}

function rejectDetail(rec) {
  return (
    rec.meta?.reject_detail ||
    rec.error ||
    rec.route_detail?.reason ||
    rec.meta?.router_error ||
    rec.meta?.ocr_warning ||
    "系统未返回更详细的判定说明。"
  );
}

function formatScore(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n.toFixed(4) : "—";
}

function formatTopK(items) {
  if (!Array.isArray(items)) return "—";
  return items
    .map((item) => {
      if (!Array.isArray(item)) return String(item);
      return `${item[0]} (${formatScore(item[1])})`;
    })
    .join("、");
}

function routeStageLabel(stage) {
  return {
    structural: "结构特征匹配",
    llm: "LLM 候选判定",
    reject: "路由拒识",
  }[stage] || stage || "—";
}

function detectSourceLabel(source) {
  return {
    yolo_mask: "YOLO 标签区域",
    whole_image_fallback: "整图 OCR 兜底",
  }[source] || source || "—";
}

function triggerPick() {
  fileRef.value?.click();
}

function onPick(e) {
  const inp = e.target;
  const list = inp?.files ? Array.from(inp.files) : [];
  inp.value = "";
  if (!list.length) return;
  pickedFiles.value = list;
  batchResults.value = [];
  expandedNames.value = [];
  Object.keys(mosaicBad).forEach((k) => delete mosaicBad[k]);
}

function normalizeStreamRow(row, seq) {
  const err = row.error;
  const fn = row.original_filename;
  if (err && !row.job_id) {
    return {
      uid: `err-${seq}-${fn || "file"}`,
      error: err,
      error_code: row.error_code,
      original_filename: fn,
    };
  }
  const jid = row.job_id;
  return {
    ...row,
    uid: String(jid || `row-${seq}`),
  };
}

async function submit() {
  const files = pickedFiles.value;
  if (!files.length) return;
  loading.value = true;
  batchResults.value = [];
  expandedNames.value = [];
  mosaicBust.value = Date.now();
  Object.keys(mosaicBad).forEach((k) => delete mosaicBad[k]);
  let seq = 0;
  const requestStartedAt = performance.now();
  try {
    await api.runExtractionBatchStream(files, (row) => {
      const rec = normalizeStreamRow(
        {
          ...row,
          end_to_end_time_sec: Number(((performance.now() - requestStartedAt) / 1000).toFixed(3)),
        },
        seq++,
      );
      batchResults.value = [...batchResults.value, rec];
      expandedNames.value = [rec.uid];
      if (row.meta && !row.meta.llm_configured) {
        llmHintOk.value = false;
      }
    });
    ElMessage.success(`批量完成，共 ${batchResults.value.length} 条`);
  } catch (err) {
    ElMessage.error(String(err));
  } finally {
    loading.value = false;
  }
}

onMounted(async () => {
  try {
    const r = await fetch("/api/health");
    const j = await r.json();
    llmHintOk.value = j.llm_ready === true;
  } catch {
    llmHintOk.value = false;
  }
});
</script>

<script>
export default { name: "ExtractView" };
</script>

<style scoped>
.extract-page {
  max-width: min(1480px, 100%);
  margin: 0 auto;
  width: 100%;
}

.extract-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 30px;
  margin-bottom: 22px;
}

.eyebrow {
  margin: 0 0 7px;
  color: #2563eb;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.12em;
}

.extract-title {
  margin: 0;
  font-size: 27px;
  line-height: 1.25;
  font-weight: 750;
}

.extract-desc {
  margin: 7px 0 0;
  font-size: 13px;
  color: var(--app-muted);
  line-height: 1.55;
}

.pipeline {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-shrink: 0;
  padding-bottom: 4px;
  color: #657086;
}

.pipeline span {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
}

.pipeline b {
  color: #2563eb;
  font-size: 9px;
}

.pipeline .el-icon {
  color: #b2bbc9;
  font-size: 12px;
}

.extract-upload {
  min-height: 112px;
  display: flex;
  align-items: center;
  gap: 16px;
  margin-bottom: 20px;
  padding: 20px 22px;
  background: #fff;
  border: 1px solid var(--app-line);
  border-left: 3px solid #2563eb;
  border-radius: 7px;
  box-shadow: 0 2px 8px rgba(28, 42, 70, 0.04);
}

.file-hit {
  position: absolute;
  width: 0.01px;
  height: 0.01px;
  opacity: 0;
  overflow: hidden;
}

.upload-icon {
  width: 48px;
  height: 48px;
  display: grid;
  place-items: center;
  flex: 0 0 48px;
  color: #2563eb;
  background: #eef4ff;
  border-radius: 7px;
}

.upload-icon .el-icon {
  font-size: 24px;
}

.upload-copy {
  min-width: 0;
  display: flex;
  flex: 1;
  flex-direction: column;
}

.upload-copy strong {
  overflow: hidden;
  color: #202a3c;
  font-size: 14px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.upload-copy span {
  margin-top: 5px;
  color: #7b8596;
  font-size: 12px;
}

.upload-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.hint-alert {
  margin-bottom: 16px;
}

.task-progress {
  margin: -4px 0 20px;
  padding: 16px 18px;
  background: #fff;
  border: 1px solid var(--app-line);
  border-radius: 7px;
}

.progress-copy {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 11px;
}

.progress-copy > div {
  display: flex;
  flex-direction: column;
}

.progress-kicker {
  margin-bottom: 4px;
  color: #2563eb;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.1em;
}

.progress-copy strong {
  font-size: 14px;
}

.progress-copy > span {
  color: #2563eb;
  font-size: 18px;
  font-weight: 750;
}

.task-progress p {
  margin: 9px 0 0;
  color: #7a8495;
  font-size: 12px;
}

.batch-report {
  margin: 24px 0 6px;
  overflow: hidden;
  background: #fff;
  border: 1px solid var(--app-line);
  border-top: 3px solid #15966a;
  border-radius: 7px;
  box-shadow: 0 3px 12px rgba(29, 46, 75, 0.05);
}

.report-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 17px 20px 14px;
  border-bottom: 1px solid var(--app-line);
}

.report-kicker {
  margin: 0 0 3px;
  color: #15966a;
  font-size: 9px;
  font-weight: 800;
  letter-spacing: 0.12em;
}

.report-head h2 {
  margin: 0;
  font-size: 16px;
}

.report-complete {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #147654;
  font-size: 12px;
  font-weight: 600;
}

.report-complete i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #18a575;
  box-shadow: 0 0 0 4px rgba(24, 165, 117, 0.11);
}

.report-metrics {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  padding: 16px 0;
}

.report-metric {
  position: relative;
  min-width: 0;
  padding: 2px 20px;
}

.report-metric + .report-metric::before {
  content: "";
  position: absolute;
  left: 0;
  top: 2px;
  bottom: 2px;
  width: 1px;
  background: var(--app-line);
}

.report-metric span {
  display: block;
  color: #7b8596;
  font-size: 11px;
}

.report-metric strong {
  display: block;
  margin-top: 5px;
  color: #202a3c;
  font-size: 22px;
}

.report-metric.success strong {
  color: #14805c;
}

.report-metric small {
  margin-left: 2px;
  color: #7b8596;
  font-size: 11px;
  font-weight: 600;
}

.template-summary {
  min-height: 54px;
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 11px 20px;
  background: #f8fafb;
  border-top: 1px solid var(--app-line);
}

.summary-label {
  flex-shrink: 0;
  color: #566176;
  font-size: 12px;
  font-weight: 700;
}

.hit-list {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.hit-item {
  display: inline-flex;
  align-items: center;
  overflow: hidden;
  border: 1px solid #d7dee8;
  border-radius: 5px;
  background: #fff;
}

.hit-item b,
.hit-item em {
  padding: 4px 8px;
  font-size: 11px;
  font-style: normal;
}

.hit-item b {
  color: #263146;
}

.hit-item em {
  color: #147654;
  background: #eef8f4;
  border-left: 1px solid #d7e9e1;
}

.no-hit {
  color: #8992a2;
  font-size: 12px;
}

.result-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  margin: 26px 0 12px;
}

.result-heading h2 {
  display: inline;
  margin: 0;
  font-size: 16px;
}

.result-heading > div span {
  margin-left: 10px;
  color: #8992a2;
  font-size: 12px;
}

.stream-state {
  display: flex;
  align-items: center;
  gap: 7px;
  color: #7a5a18;
  font-size: 12px;
  font-weight: 600;
}

.stream-state i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #d99b2b;
  box-shadow: 0 0 0 4px rgba(217, 155, 43, 0.12);
}

.stream-state.complete {
  color: #147654;
}

.stream-state.complete i {
  background: #18a575;
  box-shadow: 0 0 0 4px rgba(24, 165, 117, 0.11);
}

.batch-collapse {
  background: #fff;
  border: 1px solid var(--app-line);
  border-radius: 7px;
  overflow: hidden;
}

.collapse-title {
  font-weight: 600;
  margin-right: 8px;
}

.ttl-tag {
  vertical-align: middle;
  margin-left: 8px;
}

.one-result {
  min-height: 40px;
}

.mini-alert {
  margin-bottom: 10px;
}

.result-grid {
  display: grid;
  grid-template-columns: minmax(280px, 0.95fr) minmax(300px, 1.05fr);
  gap: 20px;
  align-items: start;
}

.viz-panel {
  min-width: 0;
}

.panel {
  background: var(--el-bg-color);
  border: 1px solid var(--app-line);
  border-radius: 7px;
  padding: 14px 16px;
}

.panel h3 {
  margin: 0 0 12px;
  font-size: 15px;
  font-weight: 600;
}

.viz-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}

.viz-h3 {
  margin: 0;
  flex: 1;
  font-size: 15px;
  font-weight: 600;
}

.viz-count {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  white-space: nowrap;
}

.vz-ic {
  margin-right: 4px;
  vertical-align: text-bottom;
}

.meta-desc {
  margin-bottom: 12px;
}

.json-pre.fields-json {
  margin: 0;
  padding: 14px 16px;
  background: var(--el-fill-color-light);
  border-radius: 8px;
  font-size: 15px;
  line-height: 1.55;
  overflow: auto;
  max-height: min(520px, 72vh);
  white-space: pre-wrap;
  word-break: break-word;
}

.mosaic-viewport {
  width: 100%;
  max-height: min(88vh, 980px);
  overflow: auto;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding: 8px;
  box-sizing: border-box;
  background: var(--el-fill-color-lighter);
  border-radius: 8px;
  border: 1px solid var(--el-border-color-extra-light);
}

.mosaic-img {
  display: block;
  width: auto;
  max-width: 100%;
  height: auto;
  cursor: zoom-in;
  border-radius: 6px;
  border: 1px solid var(--el-border-color-lighter);
}

.ml6 {
  margin-left: 6px;
  vertical-align: middle;
}

.err {
  color: var(--el-color-danger);
  font-size: 13px;
}

.muted {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.reject-action {
  margin: 6px 0 0;
  font-size: 13px;
  font-weight: normal;
}

.reject-queue {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.reject-empty {
  padding: 12px 0;
  color: var(--el-text-color-regular);
}

.reject-title {
  margin: 0 0 12px;
  font-size: 15px;
  font-weight: 600;
}

.reject-desc {
  max-width: 960px;
}

.reject-desc code {
  color: var(--el-color-danger);
  font-size: 12px;
}

.zoom-body {
  overflow: auto;
  max-height: 86vh;
  text-align: center;
  padding: 4px;
  background: var(--el-fill-color-lighter);
  border-radius: 8px;
}

.zoom-img {
  max-width: 100%;
  width: auto;
  height: auto;
  display: inline-block;
  vertical-align: top;
}

@media (max-width: 960px) {
  .extract-head {
    align-items: flex-start;
    flex-direction: column;
  }

  .pipeline {
    flex-wrap: wrap;
  }

  .result-grid {
    grid-template-columns: 1fr;
  }

  .report-metrics {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    row-gap: 18px;
  }

  .report-metric:nth-child(4)::before {
    display: none;
  }
}

@media (max-width: 680px) {
  .extract-title {
    font-size: 23px;
  }

  .extract-upload {
    align-items: flex-start;
    flex-wrap: wrap;
    padding: 16px;
  }

  .upload-copy {
    width: calc(100% - 66px);
    flex: auto;
  }

  .upload-actions {
    width: 100%;
  }

  .upload-actions .el-button {
    flex: 1;
  }

  .report-metrics {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .report-metric {
    padding: 3px 14px;
  }

  .report-metric:nth-child(3)::before,
  .report-metric:nth-child(5)::before {
    display: none;
  }

  .template-summary {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
