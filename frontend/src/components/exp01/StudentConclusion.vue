<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { EditPen } from '@element-plus/icons-vue'

import type { AnswerQuestion, StudentAnswer } from '@/types'

const props = defineProps<{
  questions: AnswerQuestion[]
  answers: StudentAnswer[]
  readOnly: boolean
  disabled: boolean
  saving: boolean
}>()

const emit = defineEmits<{ save: [answers: StudentAnswer[]] }>()
const values = reactive<Record<string, string>>({})

watch(
  () => props.answers,
  (answers) => {
    props.questions.forEach((question) => {
      values[question.id] = answers.find((answer) => answer.question_id === question.id)?.answer_text ?? ''
    })
  },
  { immediate: true, deep: true },
)

const missingRequired = computed(() =>
  props.questions.filter((question) => question.required && !values[question.id]?.trim()),
)

function save(): void {
  if (missingRequired.value.length) return
  emit(
    'save',
    props.questions.map((question) => ({
      question_id: question.id,
      answer_text: values[question.id]?.trim() ?? '',
    })),
  )
}
</script>

<template>
  <section class="conclusion-card surface-card" aria-labelledby="conclusion-title">
    <div class="section-title">
      <div><h2 id="conclusion-title">学生结论</h2><p>按问题作答，提交后答案随证据快照冻结。</p></div>
      <el-icon><EditPen /></el-icon>
    </div>

    <div class="question-list">
      <label v-for="question in questions" :key="question.id" class="question-item">
        <span><strong>{{ question.title }}</strong><em v-if="question.required">必答</em></span>
        <p>{{ question.prompt }}</p>
        <el-input
          v-model="values[question.id]"
          type="textarea"
          :rows="3"
          maxlength="600"
          show-word-limit
          :placeholder="question.placeholder"
          :disabled="readOnly || disabled"
          :aria-label="question.prompt"
        />
      </label>
    </div>

    <div class="conclusion-footer">
      <span v-if="missingRequired.length">还有 {{ missingRequired.length }} 个必答问题未完成</span>
      <span v-else>所有必答问题均已填写</span>
      <el-button
        type="primary"
        :loading="saving"
        :disabled="readOnly || disabled || missingRequired.length > 0"
        @click="save"
      >
        保存答案
      </el-button>
    </div>
  </section>
</template>

<style scoped>
.conclusion-card {
  padding: 22px;
}

.auto-value {
  margin-bottom: 14px;
}

.question-list {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
}

.question-item {
  display: block;
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 11px;
  background: #fbfcfc;
}

.question-item > span {
  display: flex;
  align-items: center;
  gap: 8px;
}

.question-item strong {
  font-size: 12px;
}

.question-item em {
  padding: 2px 5px;
  border-radius: 4px;
  color: var(--danger);
  background: #fff0f0;
  font-size: 9px;
  font-style: normal;
}

.question-item p {
  min-height: 38px;
  margin: 7px 0 10px;
  color: var(--ink-700);
  font-size: 11px;
  line-height: 1.55;
}

.conclusion-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
  color: var(--ink-500);
  font-size: 11px;
}

@media (max-width: 720px) {
  .question-list {
    grid-template-columns: 1fr;
  }
}
</style>
