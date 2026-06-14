<template>
  <el-config-provider namespace="el">
    <div class="app-shell">
      <aside class="sidebar">
        <div class="brand">
          <div class="brand-mark">XT</div>
          <div class="brand-copy">
            <strong>箱贴工作台</strong>
            <span>OCR OPERATIONS</span>
          </div>
        </div>

        <nav class="side-nav" aria-label="主导航">
          <router-link to="/extract" class="nav-item" :class="{ active: activeMenuPath === '/extract' }">
            <el-icon><DocumentChecked /></el-icon>
            <span>信息抽取</span>
          </router-link>
          <router-link to="/" class="nav-item" :class="{ active: activeMenuPath === '/' }">
            <el-icon><Collection /></el-icon>
            <span>模板管理</span>
          </router-link>
        </nav>
      </aside>

      <section class="workspace">
        <header class="topbar">
          <div class="page-context">
            <span class="page-kicker">{{ pageKicker }}</span>
            <strong>{{ pageTitle }}</strong>
          </div>

          <div class="topbar-actions">
            <div class="service-status" :class="serviceClass(extractorOk)">
              <span class="status-dot"></span>
              <span>OCR {{ serviceLabel(extractorOk) }}</span>
            </div>
            <div class="service-status" :class="serviceClass(llmReady)">
              <span class="status-dot"></span>
              <span>LLM {{ serviceLabel(llmReady) }}</span>
            </div>
            <el-tooltip v-if="route.name === 'editor'" content="返回模板管理" placement="bottom">
              <el-button class="back-button" @click="backFromEditor">
                <el-icon><Back /></el-icon>
                <span>返回模板管理</span>
              </el-button>
            </el-tooltip>
          </div>
        </header>

        <main class="main">
          <router-view />
        </main>
      </section>
    </div>
  </el-config-provider>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Back, Collection, DocumentChecked } from "@element-plus/icons-vue";

const route = useRoute();
const router = useRouter();
const extractorOk = ref(null);
const llmReady = ref(null);

const activeMenuPath = computed(() => (route.name === "extract" ? "/extract" : "/"));

const pageTitle = computed(() => {
  const titles = {
    extract: "信息抽取",
    home: "模板管理",
    editor: "模板编辑",
    preview: "模板详情",
  };
  return titles[route.name] || "箱贴工作台";
});

const pageKicker = computed(() => (route.name === "extract" ? "识别流水线" : "模板资产"));

function serviceClass(value) {
  if (value === null) return "checking";
  return value ? "online" : "offline";
}

function serviceLabel(value) {
  if (value === null) return "检测中";
  return value ? "在线" : "未就绪";
}

function backFromEditor() {
  router.push({ name: "home" });
}

onMounted(async () => {
  try {
    const r = await fetch("/api/health");
    const j = await r.json();
    extractorOk.value = j.extractor === true;
    llmReady.value = j.llm_ready === true;
  } catch {
    extractorOk.value = false;
    llmReady.value = false;
  }
});
</script>

<script>
export default { name: "AppRoot" };
</script>

<style>
:root {
  color-scheme: light;
  font-family:
    Inter, "SF Pro Text", "PingFang SC", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
  --app-ink: #172033;
  --app-muted: #697386;
  --app-line: #e2e7ef;
  --app-canvas: #f3f5f8;
  --app-sidebar: #172033;
  --app-accent: #2563eb;
  --el-color-primary: #2563eb;
  --el-color-success: #15966a;
  --el-border-radius-base: 6px;
  --el-border-radius-small: 5px;
  --el-font-size-base: 14px;
}

* {
  box-sizing: border-box;
}

html,
body,
#app {
  min-height: 100%;
  margin: 0;
}

body {
  color: var(--app-ink);
  background: var(--app-canvas);
  letter-spacing: 0;
}

button,
input,
textarea,
select {
  font: inherit;
}

.el-button {
  font-weight: 600;
}

.el-button--primary {
  box-shadow: 0 1px 2px rgba(37, 99, 235, 0.2);
}

.app-shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
}

.sidebar {
  position: sticky;
  top: 0;
  height: 100vh;
  display: flex;
  flex-direction: column;
  padding: 22px 14px 18px;
  background: var(--app-sidebar);
  color: #fff;
}

.brand {
  display: flex;
  align-items: center;
  gap: 11px;
  min-height: 44px;
  padding: 0 8px;
}

.brand-mark {
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  flex: 0 0 36px;
  color: #fff;
  background: #2563eb;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 800;
}

.brand-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.brand-copy strong {
  font-size: 15px;
  line-height: 1.4;
}

.brand-copy span {
  margin-top: 2px;
  color: #8d9ab1;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.12em;
}

.side-nav {
  display: grid;
  gap: 5px;
  margin-top: 34px;
}

.nav-item {
  min-height: 42px;
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 0 12px;
  color: #aeb8ca;
  border-radius: 6px;
  text-decoration: none;
  font-size: 14px;
  font-weight: 600;
  transition:
    color 0.15s ease,
    background 0.15s ease;
}

.nav-item:hover {
  color: #fff;
  background: rgba(255, 255, 255, 0.06);
}

.nav-item.active {
  color: #fff;
  background: #2563eb;
}

.nav-item .el-icon {
  font-size: 18px;
}

.status-dot {
  width: 7px;
  height: 7px;
  flex: 0 0 7px;
  border-radius: 50%;
  background: #23b47e;
  box-shadow: 0 0 0 3px rgba(35, 180, 126, 0.13);
}

.workspace {
  min-width: 0;
  min-height: 100vh;
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 30;
  min-height: 68px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 10px 28px;
  background: rgba(255, 255, 255, 0.96);
  border-bottom: 1px solid var(--app-line);
  backdrop-filter: blur(12px);
}

.page-context {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.page-context strong {
  margin-top: 2px;
  font-size: 17px;
}

.page-kicker {
  color: #8a94a6;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 9px;
}

.service-status {
  height: 30px;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 10px;
  color: #536075;
  background: #f7f8fa;
  border: 1px solid #e4e8ef;
  border-radius: 5px;
  font-size: 12px;
  font-weight: 600;
}

.service-status.offline .status-dot {
  background: #dc5a5a;
  box-shadow: 0 0 0 3px rgba(220, 90, 90, 0.12);
}

.service-status.checking .status-dot {
  background: #d79b32;
  box-shadow: 0 0 0 3px rgba(215, 155, 50, 0.12);
}

.back-button {
  margin-left: 3px;
  color: #2563eb;
  background: #eef4ff;
  border-color: #c9dcff;
}

.back-button:hover {
  color: #fff;
  background: #2563eb;
  border-color: #2563eb;
}

.main {
  width: 100%;
  max-width: 1600px;
  margin: 0 auto;
  padding: 26px 30px 40px;
}

@media (max-width: 760px) {
  .app-shell {
    display: block;
  }

  .sidebar {
    position: static;
    width: 100%;
    height: auto;
    padding: 12px 14px;
    flex-direction: row;
    align-items: center;
    gap: 16px;
  }

  .brand-copy {
    display: none;
  }

  .side-nav {
    display: flex;
    margin: 0;
    flex: 1;
  }

  .nav-item {
    min-height: 38px;
    flex: 1;
    justify-content: center;
    padding: 0 8px;
  }

  .topbar {
    position: static;
    min-height: 60px;
    padding: 9px 16px;
  }

  .page-kicker,
  .service-status span:not(.status-dot) {
    display: none;
  }

  .service-status {
    width: 28px;
    padding: 0;
    justify-content: center;
  }

  .back-button span {
    display: none;
  }

  .back-button {
    width: 32px;
    padding: 0;
  }

  .main {
    padding: 18px 14px 30px;
  }
}
</style>
