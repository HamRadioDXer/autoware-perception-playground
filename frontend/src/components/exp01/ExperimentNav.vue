<script setup lang="ts">
import { Expand, Fold, Lock, Right } from '@element-plus/icons-vue'

import { experiments } from '@/utils/experiments'

defineProps<{
  compact?: boolean
  currentSessionId?: number
  showcase?: boolean
}>()

const emit = defineEmits<{ toggle: [] }>()
</script>

<template>
  <nav class="experiment-nav" :class="{ compact }" aria-label="实验课程导航">
    <div class="nav-heading">
      <template v-if="!compact"><span>课程章节</span><i /><strong>实验列表</strong></template>
      <button
        class="collapse-button"
        type="button"
        :aria-label="compact ? '展开实验列表' : '收起实验列表'"
        :title="compact ? '展开实验列表' : '收起实验列表'"
        @click="emit('toggle')"
      >
        <el-icon><Expand v-if="compact" /><Fold v-else /></el-icon>
      </button>
    </div>
    <ol>
      <li v-for="experiment in experiments" :key="experiment.code">
        <router-link
          v-if="experiment.enabled"
          :to="showcase ? { name: 'showcase-experiment' } : currentSessionId ? { name: 'experiment-exp01', params: { sessionId: currentSessionId } } : { name: 'student-home' }"
          class="experiment-link active"
          :title="experiment.title"
          :aria-current="experiment.code === 'EXP01' ? 'page' : undefined"
        >
          <span class="experiment-index">{{ experiment.index }}</span>
          <span v-if="!compact" class="experiment-copy">
            <strong>{{ experiment.title }}</strong>
            <small>{{ experiment.subtitle }}</small>
          </span>
          <span v-if="!compact" class="current-state">进行中</span>
          <el-icon v-if="!compact"><Right /></el-icon>
        </router-link>
        <div v-else class="experiment-link disabled" :class="{ locked: experiment.index >= 9 }" :title="experiment.title">
          <span class="experiment-index">{{ experiment.index }}</span>
          <span v-if="!compact" class="experiment-copy"><strong>{{ experiment.title }}</strong></span>
          <el-icon v-if="experiment.index >= 9"><Lock /></el-icon>
          <span v-else class="status-dot" aria-label="未开始" />
        </div>
      </li>
    </ol>
    <div class="nav-legend">
      <span><i class="pending" />未开始</span>
      <span><i class="running" />进行中</span>
      <span><i class="completed" />已完成</span>
      <span><el-icon><Lock /></el-icon>未解锁</span>
    </div>
  </nav>
</template>

<style scoped>
.experiment-nav {
  height: 100%;
  overflow: hidden;
  border-right: 1px solid var(--line);
  background: #fff;
}

.nav-heading {
  display: flex;
  height: 56px;
  align-items: center;
  gap: 10px;
  padding: 0 20px;
  border-bottom: 1px solid #edf1f7;
  color: var(--ink-700);
  font-size: 13px;
}

.collapse-button {
  display: grid;
  width: 30px;
  height: 30px;
  margin-left: auto;
  flex: 0 0 auto;
  place-items: center;
  border: 1px solid #d5e0ef;
  border-radius: 5px;
  color: #3f5f8b;
  background: #f7f9fd;
  cursor: pointer;
}

.collapse-button:hover,
.collapse-button:focus-visible {
  border-color: #6c9dea;
  color: #075fd6;
  background: #edf4ff;
}

.nav-heading i {
  height: 13px;
  border-left: 1px solid var(--line);
}

.nav-heading strong {
  color: var(--ink-900);
}

ol {
  display: grid;
  margin: 0;
  padding: 7px 10px;
  list-style: none;
}

.experiment-link {
  position: relative;
  display: grid;
  min-height: 60px;
  grid-template-columns: auto minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  border-bottom: 1px solid #edf1f7;
  color: var(--ink-700);
  text-decoration: none;
}

.experiment-link.active {
  margin: 2px 0 4px;
  border: 1px solid #4f8cff;
  border-radius: 6px;
  color: #074dbd;
  background: #f1f6ff;
  box-shadow: 0 2px 7px rgb(40 103 219 / 8%);
}

.experiment-link.disabled {
  color: #425677;
  cursor: not-allowed;
}

.experiment-link.locked {
  color: #7b8ba4;
}

.experiment-index {
  display: grid;
  width: 24px;
  height: 24px;
  place-items: center;
  border: 1px solid #b8c7db;
  border-radius: 50%;
  background: white;
  font-size: 11px;
  font-weight: 700;
}

.active .experiment-index {
  border-color: #1b6be0;
  color: white;
  background: #1b6be0;
}

.experiment-copy {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.experiment-copy strong,
.experiment-copy small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.experiment-copy strong {
  font-size: 13px;
}

.experiment-copy small {
  color: #2865c0;
  font-size: 10px;
}

.current-state {
  padding: 2px 5px;
  border-radius: 8px;
  color: #075fd6;
  background: #e4efff;
  font-size: 10px;
  white-space: nowrap;
}

.status-dot {
  width: 15px;
  height: 15px;
  border: 1px solid #8ca0be;
  border-radius: 50%;
}

.nav-legend {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 9px 5px;
  margin: 4px 12px 0;
  padding: 13px 5px;
  border-top: 1px solid var(--line);
  color: var(--ink-500);
  font-size: 10px;
}

.nav-legend span {
  display: flex;
  align-items: center;
  gap: 5px;
}

.nav-legend i {
  width: 10px;
  height: 10px;
  border: 1px solid #9eb0ca;
  border-radius: 50%;
}

.nav-legend i.running {
  border-color: #1769df;
  background: #1769df;
}

.nav-legend i.completed {
  border-color: #15a02f;
  background: #15a02f;
}

.experiment-nav.compact .nav-heading {
  justify-content: center;
  padding: 0 8px;
}

.experiment-nav.compact .collapse-button {
  margin-left: 0;
}

.experiment-nav.compact ol {
  padding-inline: 8px;
}

.experiment-nav.compact .experiment-link {
  min-height: 52px;
  grid-template-columns: 1fr;
  justify-items: center;
  gap: 0;
  padding: 8px 4px;
}

.experiment-nav.compact .experiment-index {
  width: 28px;
  height: 28px;
  font-size: 12px;
}

.experiment-nav.compact .status-dot,
.experiment-nav.compact .experiment-link > .el-icon {
  position: absolute;
  right: 4px;
  bottom: 4px;
  width: 9px;
  height: 9px;
  font-size: 9px;
}

.experiment-nav.compact .nav-legend {
  display: none;
}

@media (max-width: 1040px) {
  .experiment-nav {
    border: 1px solid var(--line);
    border-radius: 7px;
  }

  .nav-heading,
  .nav-legend {
    display: none;
  }

  ol {
    display: flex;
    overflow-x: auto;
  }

  li {
    min-width: 220px;
  }
}
</style>
