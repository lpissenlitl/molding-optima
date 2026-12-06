<!-- RuleSourceDistribution - 规则来源分布：各来源的命中规则条数 / 命中建议条数 / 命中率 -->

<template>
  <div class="source-dist">
    <div class="source-dist__title">规则来源分布</div>

    <div v-if="items.length === 0" class="source-dist__empty">暂无来源数据</div>

    <div v-else class="source-dist__head">
      <span class="source-dist__name">来源</span>
      <span class="source-dist__meta">命中规则 / 建议</span>
      <span class="source-dist__rate">建议命中率</span>
    </div>

    <div v-for="item in items" :key="item.source" class="source-dist__item">
      <span class="source-dist__name" :title="item.source">{{ item.label }}</span>
      <span class="source-dist__meta">{{ item.rule_count }} / {{ item.hit_count }}</span>
      <span class="source-dist__rate">{{ formatPercent(item.hit_rate) }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { formatPercent } from '@/utils/number'
import type { EffectRuleSourceItem } from '@/types/effect-metrics'

defineProps<{
  items: EffectRuleSourceItem[]
}>()
</script>

<style scoped lang="scss">
.source-dist {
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

  &__head,
  &__item {
    display: grid;
    grid-template-columns: 1fr 7em 5em;
    align-items: center;
    gap: var(--spacing-2);
    padding: var(--spacing-1) 0;
  }

  &__head {
    font-size: var(--font-size-xs);
    color: var(--color-text-secondary);
    border-bottom: 1px solid var(--color-border-lighter);
  }

  &__item {
    font-size: var(--font-size-xs);
    border-bottom: 1px dashed var(--color-border-lighter);

    &:last-child {
      border-bottom: none;
    }
  }

  &__name {
    color: var(--color-text-primary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  &__meta {
    color: var(--color-text-secondary);
    font-family: 'Courier New', Consolas, monospace;
    text-align: right;
  }

  &__rate {
    color: var(--theme-primary);
    font-family: 'Courier New', Consolas, monospace;
    font-weight: var(--font-weight-medium);
    text-align: right;
  }
}
</style>