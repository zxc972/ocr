<template>
  <div class="home">
    <header class="page-intro">
      <div>
        <p class="eyebrow">TEMPLATE LIBRARY</p>
        <h1>模板资产库</h1>
        <p class="intro-copy">管理已应用模板与待处理草稿，维护箱贴识别所需的结构指纹。</p>
      </div>
      <div class="intro-actions">
        <el-button type="primary" :disabled="loading || creatingDraft || anyRunning" @click="gotoNewDraft">
          <el-icon><Plus /></el-icon>
          新建模板
        </el-button>
        <el-button :disabled="loading || anyRunning" @click="onApplyPending">
          <el-icon><CircleCheck /></el-icon>
          应用草稿
        </el-button>
      </div>
    </header>

    <section class="metric-strip">
      <div class="metric">
        <span>模板总数</span>
        <strong>{{ items.length }}</strong>
      </div>
      <div class="metric">
        <span>已应用</span>
        <strong>{{ appliedCount }}</strong>
      </div>
      <div class="metric">
        <span>待处理草稿</span>
        <strong>{{ draftCount }}</strong>
      </div>
      <div class="metric metric-health">
        <span>资源库状态</span>
        <strong><i></i>{{ anyRunning ? "标准化中" : "运行正常" }}</strong>
      </div>
    </section>

    <p v-if="anyRunning" class="tip-banner">
      <el-icon><Loading /></el-icon>
      有草稿正在标准化，任务完成后列表会自动更新。
    </p>

    <section class="library">
      <header class="library-toolbar">
        <div>
          <h2>全部模板</h2>
          <span>显示 {{ filteredItems.length }} 项</span>
        </div>
        <div class="library-tools">
          <el-input v-model="searchQuery" clearable placeholder="搜索模板名称" class="search-input">
            <template #prefix><el-icon><Search /></el-icon></template>
          </el-input>
          <el-radio-group v-model="kindFilter" size="default">
            <el-radio-button value="all">全部</el-radio-button>
            <el-radio-button value="disk">已应用</el-radio-button>
            <el-radio-button value="draft">草稿</el-radio-button>
          </el-radio-group>
          <el-tooltip content="刷新列表" placement="top">
            <el-button circle :loading="loading" aria-label="刷新列表" @click="load">
              <el-icon><Refresh /></el-icon>
            </el-button>
          </el-tooltip>
        </div>
      </header>

      <div v-loading="loading" class="template-grid">
        <article
          v-for="item in filteredItems"
          :key="item.kind + '-' + item.id"
          class="template-card"
          @click="go(item)"
        >
          <div class="template-media">
            <img
              v-if="thumbUrl(item)"
              :src="thumbUrl(item)"
              alt="模板标注预览"
              @error="(e) => onThumbError(e, item)"
            />
            <div v-else class="thumb-placeholder">
              <el-icon><Picture /></el-icon>
              <span>暂无预览</span>
            </div>
            <span class="kind-badge" :class="{ draft: item.kind === 'draft' }">
              {{ item.kind === "disk" ? "已应用" : "草稿" }}
            </span>
          </div>

          <div class="template-content">
            <div class="template-title-row">
              <h3 :title="displayName(item)">{{ displayName(item) }}</h3>
              <el-icon class="open-icon"><ArrowRight /></el-icon>
            </div>
            <p class="template-id">{{ item.type_key || item.id }}</p>
            <div class="template-meta">
              <span>{{ statusLine(item) }}</span>
              <time>{{ formatCreated(item.created_at) }}</time>
            </div>
            <p v-if="item.kind === 'draft' && item.std_message" class="status-extra">{{ item.std_message }}</p>
          </div>

          <div class="template-actions" @click.stop>
            <el-tooltip v-if="item.kind === 'draft'" content="编辑模板" placement="top">
              <el-button circle size="small" aria-label="编辑模板" @click.stop="goEdit(item)">
                <el-icon><Edit /></el-icon>
              </el-button>
            </el-tooltip>
            <el-tooltip content="删除模板" placement="top">
              <el-button
                circle
                size="small"
                type="danger"
                plain
                aria-label="删除模板"
                @click="item.kind === 'disk' ? onDeleteDisk(item) : onAbandon(item)"
              >
                <el-icon><Delete /></el-icon>
              </el-button>
            </el-tooltip>
          </div>
        </article>

        <el-empty
          v-if="!loading && filteredItems.length === 0"
          :description="items.length ? '没有符合筛选条件的模板' : '暂无模板'"
          class="empty-state"
        />
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  ArrowRight,
  CircleCheck,
  Delete,
  Edit,
  Loading,
  Picture,
  Plus,
  Refresh,
  Search,
} from "@element-plus/icons-vue";
import * as api from "../api/http.js";

const router = useRouter();
const route = useRoute();
const items = ref([]);
const loading = ref(false);
const creatingDraft = ref(false);
const searchQuery = ref("");
const kindFilter = ref("all");
let pollTimer = null;

const anyRunning = computed(() =>
  items.value.some((i) => i.kind === "draft" && i.std_status === "running"),
);
const appliedCount = computed(() => items.value.filter((item) => item.kind === "disk").length);
const draftCount = computed(() => items.value.filter((item) => item.kind === "draft").length);
const filteredItems = computed(() => {
  const query = searchQuery.value.trim().toLowerCase();
  return items.value.filter((item) => {
    if (kindFilter.value !== "all" && item.kind !== kindFilter.value) return false;
    if (!query) return true;
    return [displayName(item), item.type_key, item.id]
      .filter(Boolean)
      .some((value) => String(value).toLowerCase().includes(query));
  });
});

function displayName(item) {
  if (item.display_name) return item.display_name;
  const tk = (item.type_key || "").trim();
  return tk || item.id;
}

function statusLine(item) {
  if (item.status_label) return item.status_label;
  return item.kind === "disk" ? "应用中" : "草稿";
}

function formatCreated(iso) {
  if (!iso) return "时间未知";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return new Intl.DateTimeFormat("zh-CN", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(d);
  } catch {
    return iso;
  }
}

function thumbUrl(item) {
  if (item.kind === "disk") {
    return `/api/templates/${encodeURIComponent(item.id)}/original-viz?t=1`;
  }
  if (item.kind === "draft" && item.original_relpath) {
    return `/api/drafts/${item.id}/assets/viz_original.jpg?t=${Date.now()}`;
  }
  return null;
}

function onThumbError(e, item) {
  if (item.kind === "disk") {
    e.target.src = `/api/templates/${encodeURIComponent(item.id)}/image?t=1`;
    return;
  }
  if (item.kind === "draft" && item.original_relpath) {
    e.target.src = `/api/drafts/${item.id}/assets/${encodeURIComponent(item.original_relpath)}`;
  }
}

async function load() {
  loading.value = true;
  try {
    const d = await api.getCatalog();
    items.value = d.items || [];
  } catch (e) {
    ElMessage.error(String(e));
  } finally {
    loading.value = false;
  }
}

function go(item) {
  const k = item.kind === "disk" ? "disk" : "draft";
  router.push({ name: "preview", params: { kind: k, id: item.id } });
}

function goEdit(item) {
  if (item.kind !== "draft") return;
  router.push({ name: "editor", params: { id: item.id } });
}

async function gotoNewDraft() {
  creatingDraft.value = true;
  try {
    const { draft_id } = await api.createEmptyDraft();
    router.push({ name: "editor", params: { id: draft_id } });
  } catch (e) {
    ElMessage.error(String(e));
  } finally {
    creatingDraft.value = false;
  }
}

async function onApplyPending() {
  try {
    await ElMessageBox.confirm(
      "将对所有未应用草稿执行几何标准化并写入模板库，处理可能需要一些时间。是否继续？",
      "应用草稿",
      { type: "warning" },
    );
    const r = await api.applyPendingTemplates(false);
    const q = r.queued ?? 0;
    ElMessage.success(q ? `已排队处理 ${q} 项` : "当前无可应用的草稿");
    load();
  } catch (e) {
    if (e !== "cancel") ElMessage.error(String(e));
  }
}

async function onDeleteDisk(item) {
  try {
    await ElMessageBox.confirm(`将永久删除已应用模板「${displayName(item)}」，是否继续？`, "删除模板", {
      type: "warning",
    });
    await api.deleteTemplate(item.id);
    ElMessage.success("已删除");
    load();
  } catch (e) {
    if (e !== "cancel") ElMessage.error(String(e));
  }
}

async function onAbandon(item) {
  try {
    await ElMessageBox.confirm("将永久删除该草稿及关联文件，是否继续？", "删除草稿", { type: "warning" });
    await api.deleteDraft(item.id);
    ElMessage.success("已删除");
    load();
  } catch (e) {
    if (e !== "cancel") ElMessage.error(String(e));
  }
}

function startPoll() {
  stopPoll();
  pollTimer = setInterval(() => {
    if (anyRunning.value) load();
  }, 2500);
}

function stopPoll() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

watch(
  () => route.fullPath,
  () => {
    if (route.name === "home") load();
  },
  { immediate: true },
);

onMounted(startPoll);
onUnmounted(stopPoll);
watch(anyRunning, (v) => {
  if (v) startPoll();
});
</script>

<script>
export default { name: "HomeView" };
</script>

<style scoped>
.home {
  width: 100%;
}

.page-intro {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 22px;
}

.eyebrow {
  margin: 0 0 7px;
  color: #2563eb;
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.12em;
}

.page-intro h1 {
  margin: 0;
  font-size: 27px;
  line-height: 1.25;
  font-weight: 750;
}

.intro-copy {
  margin: 7px 0 0;
  color: var(--app-muted);
  font-size: 13px;
}

.intro-actions {
  display: flex;
  gap: 9px;
  flex-shrink: 0;
}

.metric-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin-bottom: 22px;
  background: #fff;
  border: 1px solid var(--app-line);
  border-radius: 7px;
}

.metric {
  position: relative;
  min-height: 86px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 14px 22px;
}

.metric + .metric::before {
  content: "";
  position: absolute;
  left: 0;
  top: 18px;
  bottom: 18px;
  width: 1px;
  background: var(--app-line);
}

.metric span {
  color: #7a8496;
  font-size: 12px;
}

.metric strong {
  margin-top: 5px;
  font-size: 22px;
  line-height: 1;
}

.metric-health strong {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
}

.metric-health i {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #16a06f;
  box-shadow: 0 0 0 4px rgba(22, 160, 111, 0.1);
}

.tip-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 18px;
  padding: 10px 12px;
  color: #8a5a13;
  background: #fff8e8;
  border: 1px solid #f0d99e;
  border-radius: 6px;
  font-size: 13px;
}

.library {
  min-height: 300px;
}

.library-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 14px;
}

.library-toolbar h2 {
  display: inline;
  margin: 0;
  font-size: 16px;
}

.library-toolbar > div:first-child span {
  margin-left: 10px;
  color: #8992a2;
  font-size: 12px;
}

.library-tools {
  display: flex;
  align-items: center;
  gap: 9px;
}

.search-input {
  width: 230px;
}

.template-grid {
  min-height: 180px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 13px;
}

.template-card {
  position: relative;
  min-width: 0;
  min-height: 154px;
  display: grid;
  grid-template-columns: 142px minmax(0, 1fr);
  overflow: hidden;
  background: #fff;
  border: 1px solid var(--app-line);
  border-radius: 7px;
  cursor: pointer;
  transition:
    border-color 0.16s ease,
    box-shadow 0.16s ease,
    transform 0.16s ease;
}

.template-card:hover {
  border-color: #b6c5df;
  box-shadow: 0 7px 20px rgba(28, 42, 70, 0.08);
  transform: translateY(-1px);
}

.template-media {
  position: relative;
  min-height: 154px;
  display: grid;
  place-items: center;
  overflow: hidden;
  background:
    linear-gradient(45deg, #eef1f5 25%, transparent 25%),
    linear-gradient(-45deg, #eef1f5 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, #eef1f5 75%),
    linear-gradient(-45deg, transparent 75%, #eef1f5 75%);
  background-color: #f8f9fb;
  background-size: 16px 16px;
  background-position:
    0 0,
    0 8px,
    8px -8px,
    -8px 0;
  border-right: 1px solid var(--app-line);
}

.template-media img {
  width: 100%;
  height: 154px;
  display: block;
  object-fit: contain;
  background: rgba(255, 255, 255, 0.84);
}

.kind-badge {
  position: absolute;
  left: 8px;
  top: 8px;
  padding: 3px 7px;
  color: #087553;
  background: rgba(231, 250, 242, 0.95);
  border: 1px solid #a9dec9;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 700;
}

.kind-badge.draft {
  color: #7a5c1d;
  background: rgba(255, 248, 226, 0.96);
  border-color: #ead49b;
}

.thumb-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 7px;
  color: #98a2b3;
  font-size: 12px;
}

.thumb-placeholder .el-icon {
  font-size: 24px;
}

.template-content {
  min-width: 0;
  padding: 18px 48px 16px 18px;
}

.template-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.template-title-row h3 {
  min-width: 0;
  margin: 0;
  overflow: hidden;
  color: #1d2739;
  font-size: 16px;
  font-weight: 700;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.open-icon {
  color: #9aa4b5;
  transition: transform 0.16s ease;
}

.template-card:hover .open-icon {
  color: #2563eb;
  transform: translateX(2px);
}

.template-id {
  margin: 6px 0 18px;
  overflow: hidden;
  color: #8a94a6;
  font-family: "SFMono-Regular", Consolas, monospace;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.template-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  color: #687386;
  font-size: 12px;
}

.template-meta span::before,
.template-meta time::before {
  content: "";
  display: inline-block;
  width: 4px;
  height: 4px;
  margin: 0 7px 2px 0;
  border-radius: 50%;
  background: #9eabbc;
}

.template-meta span::before {
  background: #18a575;
}

.status-extra {
  margin: 9px 0 0;
  color: #7a8496;
  font-size: 11px;
}

.template-actions {
  position: absolute;
  right: 10px;
  bottom: 10px;
  display: flex;
  gap: 6px;
  opacity: 0;
  transition: opacity 0.15s ease;
}

.template-card:hover .template-actions,
.template-card:focus-within .template-actions {
  opacity: 1;
}

.empty-state {
  grid-column: 1 / -1;
  min-height: 260px;
  background: #fff;
  border: 1px solid var(--app-line);
  border-radius: 7px;
}

@media (max-width: 1120px) {
  .template-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 820px) {
  .page-intro,
  .library-toolbar {
    align-items: flex-start;
    flex-direction: column;
  }

  .metric-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .metric:nth-child(3)::before {
    display: none;
  }

  .library-tools {
    width: 100%;
    flex-wrap: wrap;
  }

  .search-input {
    width: min(100%, 280px);
  }
}

@media (max-width: 520px) {
  .page-intro h1 {
    font-size: 23px;
  }

  .intro-actions {
    width: 100%;
  }

  .intro-actions .el-button {
    flex: 1;
  }

  .metric {
    padding: 12px 14px;
  }

  .template-card {
    grid-template-columns: 110px minmax(0, 1fr);
  }

  .template-media,
  .template-media img {
    min-height: 148px;
    height: 148px;
  }

  .template-content {
    padding: 16px 40px 14px 14px;
  }

  .template-actions {
    opacity: 1;
  }
}
</style>
