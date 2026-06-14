<template>
  <div class="page">
    <p class="hint">选择箱贴原图后将进入标注界面（可多框、多字段）。</p>
    <input ref="fileRef" type="file" accept="image/*" class="hidden" @change="onFile" />
    <el-button type="primary" :loading="loading" @click="fileRef.click()">上传图片</el-button>
    <el-button @click="$router.push({ name: 'home' })">返回主页</el-button>
  </div>
</template>

<script setup>
import { ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import * as api from "../api/http.js";

const router = useRouter();
const fileRef = ref(null);
const loading = ref(false);

async function onFile(e) {
  const f = e.target.files?.[0];
  e.target.value = "";
  if (!f) return;
  loading.value = true;
  try {
    const { draft_id } = await api.createDraft(f);
    router.replace({ name: "editor", params: { id: draft_id } });
  } catch (err) {
    ElMessage.error(String(err));
  } finally {
    loading.value = false;
  }
}
</script>

<script>
export default { name: "UploadView" };
</script>

<style scoped>
.page {
  background: #fff;
  padding: 24px;
  border-radius: 8px;
  border: 1px solid #ebeef5;
}
.hint {
  margin-bottom: 16px;
  color: #606266;
}
.hidden {
  display: none;
}
</style>
