<script setup lang="ts">
import { computed } from "vue";
import type { PerceptionOverview } from "@/types/perception";
const props = defineProps<{ perception: PerceptionOverview }>();
const views = computed(
  () =>
    [...props.perception.runs]
      .reverse()
      .find(
        (r) => r.kind === "ASSESS" && r.revision === props.perception.revision,
      )?.snapshot.representative_views ?? [],
);
const tags: Record<string, string> = {
  merge: "合并",
  split: "拆分",
  false_positive: "误检",
  false_negative: "漏检",
  same: "结果一致",
};
const value = (v: number | undefined | null) =>
  v == null ? "—" : `${(v * 100).toFixed(1)}%`;
</script>
<template>
  <section class="perception-review surface-card">
    <div class="review-title">
      <div>
        <h2>成绩与验收</h2>
        <p>操作与对比 50 分 · 检测质量 30 分 · 实验理解 20 分</p>
      </div>
      <el-tag
        :type="
          !perception.acceptance.completed
            ? 'info'
            : perception.acceptance.passed
              ? 'success'
              : 'warning'
        "
        >{{
          !perception.acceptance.completed
            ? "验收未完成"
            : perception.acceptance.passed
              ? "验收通过"
              : "已验收 · 质量未通过"
        }}</el-tag
      >
    </div>
    <div class="grade-grid">
      <div v-for="i in perception.score.items" :key="i.id" class="grade-item">
        <div>
          <strong>{{ i.name }}</strong
          ><b
            >{{ i.score }}<small> / {{ i.max_score }}</small></b
          >
        </div>
        <p>{{ i.reason }}</p>
        <span
          >证据
          {{
            i.evidence_ids.map((v) => "#" + v).join(", ") || "尚未产生"
          }}</span
        >
      </div>
    </div>
    <ul v-if="perception.acceptance.reasons.length" class="reasons">
      <li v-for="r in perception.acceptance.reasons" :key="r">{{ r }}</li>
    </ul>
    <details>
      <summary>课程基准与本次输入</summary>
      <p>
        模型 {{ perception.course.model }} · 数据
        {{ perception.course.dataset_version }} · 参数版本
        {{ perception.revision }}
      </p>
      <p>
        基准：聚类几何 F1
        {{ value(perception.course.release?.references.cluster_f1) }}；模型几何
        F1
        {{
          value(perception.course.release?.references.centerpoint_f1)
        }}；模型类别 Macro F1
        {{ value(perception.course.release?.references.class_f1) }}
      </p>
      <p>
        课程指标采用有向 BEV IoU ≥0.25
        的一对一匹配。未知类别聚类只评价几何结果。
      </p>
      <pre>{{ JSON.stringify(perception.parameters, null, 2) }}</pre>
    </details>
    <div v-if="perception.comparison">
      <h3>学生观察</h3>
      <p v-for="o in perception.comparison.observations" :key="o.frame_id">
        {{ o.frame_id }} · {{ tags[o.tag] ?? o.tag }}：{{ o.note }}
      </p>
    </div>
    <details v-if="views.length" class="representative-views">
      <summary>查看代表误检与漏检帧（已提交运行）</summary>
      <p>
        后台按两种算法合计误检与漏检数选择两帧。灰框为人工标注，彩框为算法输出。
      </p>
      <div>
        <figure v-for="v in views" :key="v.frame_id + v.algorithm">
          <img
            :src="v.image"
            :alt="`${v.frame_id} ${v.algorithm}`"
            loading="lazy"
          />
          <figcaption>
            {{ v.frame_id }} ·
            {{ v.algorithm === "cluster" ? "传统点云感知" : "深度模型感知" }}
          </figcaption>
        </figure>
      </div>
    </details>
  </section>
</template>
<style scoped>
.representative-views > div {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.representative-views figure {
  margin: 0;
}
.representative-views img {
  width: 100%;
  border-radius: 5px;
}
.representative-views figcaption {
  padding: 5px 0;
}

.perception-review {
  padding: 24px;
}
.review-title {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
}
.review-title h2 {
  font-size: 17px;
  margin: 0 0 8px;
}
.review-title p {
  font-size: 12px;
  color: #8190a1;
  margin: 0;
}
.grade-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 13px;
}
.grade-item {
  padding: 14px;
  background: #f5f8fb;
  border: 1px solid #e3eaf1;
  border-radius: 7px;
}
.grade-item > div {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-size: 12px;
}
.grade-item b {
  font-size: 17px;
  color: #346d9d;
  white-space: nowrap;
}
.grade-item small {
  font-size: 11px;
  font-weight: 400;
  color: #94a1af;
}
.grade-item p {
  font-size: 11px;
  line-height: 1.8;
  color: #778b9f;
  min-height: 38px;
}
.grade-item > span {
  font-size: 10px;
  color: #9aa8b7;
}
.reasons {
  font-size: 12px;
  line-height: 1.9;
  color: #a06d46;
  margin: 20px 0 0;
  padding-left: 18px;
}
details {
  margin-top: 20px;
  font-size: 11px;
  color: #73869b;
  line-height: 1.8;
}
summary {
  cursor: pointer;
}
pre {
  padding: 12px;
  background: #f1f4f8;
  overflow: auto;
}
.perception-review h3 {
  font-size: 13px;
}
.perception-review h3 ~ p {
  font-size: 12px;
  color: #778797;
}
@media (max-width: 1200px) {
  .grade-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
