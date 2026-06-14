<template>
  <div v-loading="loading" class="detail">
    <el-page-header @back="$router.push({ name: 'home' })" content="已应用模板" />
    <div v-if="data" class="body">
      <el-row :gutter="16">
        <el-col :span="12">
          <h3>标准图</h3>
          <img class="big" :src="imgStd" alt="" @error="errStd = true" />
          <p v-if="errStd" class="err">无法加载标准图（检查路径或 data/committed）</p>
        </el-col>
        <el-col :span="12">
          <h3>原图示意（若有）</h3>
          <img class="big" :src="imgViz" alt="" @error="errViz = true" />
          <p v-if="errViz" class="err">无 original_viz 或文件缺失</p>
        </el-col>
      </el-row>
      <h3>字段</h3>
      <el-table :data="rows" border size="small" style="width: 100%">
        <el-table-column prop="category" label="类别" width="160" />
        <el-table-column prop="content" label="识别内容" />
        <el-table-column label="中心X" width="100">
          <template #default="{ row }">{{ row.cx }}</template>
        </el-table-column>
        <el-table-column label="中心Y" width="100">
          <template #default="{ row }">{{ row.cy }}</template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { ElMessage } from "element-plus";
import * as api from "../api/http.js";

const route = useRoute();
const id = computed(() => route.params.id);
const loading = ref(true);
const data = ref(null);
const errStd = ref(false);
const errViz = ref(false);

const imgStd = computed(() => `/api/templates/${encodeURIComponent(id.value)}/image?t=1`);
const imgViz = computed(() => `/api/templates/${encodeURIComponent(id.value)}/original-viz?t=1`);

const rows = computed(() => {
  const d = data.value;
  if (!d?.annotations) return [];
  return d.annotations.map((a) => ({
    category: a.category,
    content: a.content,
    cx: a.center_x,
    cy: a.center_y,
  }));
});

onMounted(async () => {
  loading.value = true;
  try {
    const j = await api.getTemplate(id.value);
    data.value = j;
  } catch (e) {
    ElMessage.error(String(e));
  } finally {
    loading.value = false;
  }
});
</script>

<script>
export default { name: "DetailView" };
</script>

<style scoped>
.detail {
  background: #fff;
  padding: 16px;
  border-radius: 8px;
  border: 1px solid #ebeef5;
}
.body {
  margin-top: 16px;
}
.big {
  max-width: 100%;
  border: 1px solid #ebeef5;
  border-radius: 4px;
}
.err {
  color: #f56c6c;
  font-size: 13px;
}
h3 {
  font-size: 15px;
  margin: 8px 0;
}
</style>
