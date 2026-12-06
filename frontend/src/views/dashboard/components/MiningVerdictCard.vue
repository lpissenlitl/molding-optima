<!-- MiningVerdictCard - 挖掘规则有效性（效果看板核心指标）：对比「命中挖掘规则的轮次」与「未命中的轮次」的变差率 -->

<template>
  <div class="verdict-card">
    <div class="verdict-card__title">挖掘规则有效性</div>

    <div class="verdict-card__rows">
      <div class="verdict-card__row">
        <span class="verdict-card__label">参与挖掘规则</span>
        <span class="verdict-card__rate">{{ rate_with }}</span>
        <span class="verdict-card__count">
          {{ mining?.rounds_with_mining_rule ?? 0 }} 轮 · 变差 {{ mining?.worse_rounds ?? 0 }} 轮
        </span>
      </div>
      <div class="verdict-card__row">
        <span class="verdict-card__label">未参与</span>
        <span class="verdict-card__rate">{{ rate_without }}</span>
        <span class="verdict-card__count">
          {{ mining?.rounds_without_mining_rule ?? 0 }} 轮 · 变差 {{ mining?.worse_rounds_without ?? 0 }} 轮
        </span>
      </div>
    </div>

    <div class="verdict-card__verdict" :class="verdict_tone">{{ verdict_text }}</div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { formatPercent } from '@/utils/number'
import type { EffectMiningMetrics } from '@/types/effect-metrics'

const props = defineProps<{
  mining?: EffectMiningMetrics | null
}>()

const rate_with = computed(() => formatPercent(props.mining?.worse_rate ?? null))
const rate_without = computed(() => formatPercent(props.mining?.worse_rate_without ?? null))

const verdict_text = computed(() => props.mining?.verdict || '暂无数据')

/**
 * 结论着色：参与组变差率更低 ⇒ 表现更好（绿）；更高 ⇒ 更差（红）
 * 任一侧无样本（null）⇒ 中性灰，**不硬凑结论**
 */
const verdict_tone = computed(() => {
  const with_rate = props.mining?.worse_rate
  const without_rate = props.mining?.worse_rate_without
  if (with_rate === null || with_rate === undefined) return 'is-neutral'
  if (without_rate === null || without_rate === undefined) return 'is-neutral'
  if (with_rate < without_rate) return 'is-good'
  if (with_rate > without_rate) return 'is-bad'
  return 'is-neutral'
})
</script>

<style scoped lang="scss">
.verdict-card {
  background: var(--color-bg-base);
  border: 1px solid var(--color-border-lighter);
  border-radius: var(--radius-md);
  padding: var(--spacing-3);
  display: flex;
  flex-direction: column;
  gap: var(--spacing-2);

  &__title {
    font-size: var(--font-size-sm);
    font-weight: var(--font-weight-semibold);
    color: var(--color-text-primary);
  }

  &__rows {
    display: flex;
    flex-direction: column;
    gap: var(--spacing-2);
  }

  &__row {
    display: grid;
    grid-template-columns: 6.5em 4.5em 1fr;
    align-items: baseline;
    gap: var(--spacing-2);
  }

  &__label {
    font-size: var(--font-size-xs);
    color: var(--color-text-regular);
  }

  &__rate {
    font-family: 'Courier New', Consolas, monospace;
    font-size: var(--font-size-lg);
    font-weight: var(--font-weight-bold);
    color: var(--color-text-primary);
  }

  &__count {
    font-size: var(--font-size-xs);
    color: var(--color-text-secondary);
    font-family: 'Courier New', Consolas, monospace;
  }

  &__verdict {
    margin-top: auto;
    padding: var(--spacing-2);
    border-radius: var(--radius-base);
    font-size: var(--font-size-xs);
    line-height: var(--line-height-normal);
    background: var(--color-bg-page);
    color: var(--color-text-regular);

    &.is-good {
      background: rgba(103, 194, 58, 0.1);
      color: var(--color-success);
    }

    &.is-bad {
      background: rgba(245, 108, 108, 0.1);
      color: var(--color-danger);
    }
  }
}
</style>