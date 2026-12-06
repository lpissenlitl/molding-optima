<!-- DefectTopList - 缺陷分布 TOP：按试模反馈条数排序的条形榜（占比相对最高项） -->

<template>
  <div class="defect-list">
    <div class="defect-list__title">缺陷分布 TOP</div>

    <div v-if="items.length === 0" class="defect-list__empty">暂无缺陷数据</div>

    <div v-for="item in items" :key="item.name" class="defect-list__item">
      <span class="defect-list__name" :title="item.name">{{ item.name }}</span>
      <span class="defect-list__bar">
        <span class="defect-list__fill" :style="{ width: barWidth(item.count) }" />
      </span>
      <span class="defect-list__count">{{ item.count }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { EffectDefectItem } from '@/types/effect-metrics'

const props = defineProps<{
  items: EffectDefectItem[]
}>()

const max_count = computed(() =>
  props.items.reduce((max, it) => Math.max(max, it.count || 0), 0),
)

// 条宽相对最高项归一（全 0 时不画条，避免除零）
function barWidth(count: number): string {
  if (!max_count.value) return '0%'
  return `${Math.round(((count || 0) / max_count.value) * 100)}%`
}
</script>

<style scoped lang="scss">
.defect-list {
  background: var(--color-bg-base);
  border: 1px solid var(--color-border-lighter);
  border-radius: var(--radius-md);
  padding: var(--spacing-3);
  display: flex;
  flex-direction: column;
  gap: var(--spacing-1);

  &__title {
    font-size: var(--font-size-sm);
    font-weight: var(--font-weight-semibold);
    color: var(--color-text-primary);
    margin-bottom: var(--spacing-1);
  }

  &__empty {
    font-size: var(--font-size-xs);
    color: var(--color-text-placeholder);
    padding: var(--spacing-4) 0;
    text-align: center;
  }

  &__item {
    display: grid;
    grid-template-columns: 9em 1fr 3em;
    align-items: center;
    gap: var(--spacing-2);
    padding: var(--spacing-1) 0;
  }

  &__name {
    font-size: var(--font-size-xs);
    color: var(--color-text-primary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__bar {
    height: 6px;
    border-radius: var(--radius-full);
    background: var(--color-bg-page);
    overflow: hidden;
  }

  &__fill {
    display: block;
    height: 100%;
    border-radius: var(--radius-full);
    background: var(--theme-primary);
    transition: width var(--transition-base);
  }

  &__count {
    font-size: var(--font-size-xs);
    color: var(--color-text-secondary);
    font-family: 'Courier New', Consolas, monospace;
    text-align: right;
  }
}
</style>