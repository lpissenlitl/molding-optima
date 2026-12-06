<!-- EffectMetricsPanel - 调机效果看板：采纳侧两个口径 + 收敛轮次 + 挖掘规则有效性（核心）+ 规则来源 / 缺陷分布；口径唯一真相源在后端 analytic/services/effect_metrics.py -->

<template>
  <section class="effect-panel" v-loading="loading">
    <header class="effect-panel__header">
      <span class="effect-panel__title">调机效果度量</span>
      <div class="effect-panel__actions">
        <span v-if="window_text" class="effect-panel__window">{{ window_text }}</span>
        <el-select
          v-model="days"
          size="small"
          class="effect-panel__select"
          :disabled="loading"
          @change="handleDaysChange"
        >
          <el-option
            v-for="opt in EFFECT_METRIC_DAY_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
      </div>
    </header>

    <div class="effect-panel__kpis">
      <div v-for="kpi in kpi_items" :key="kpi.key" class="effect-kpi">
        <div class="effect-kpi__label">{{ kpi.label }}</div>
        <div class="effect-kpi__value">{{ kpi.value }}</div>
        <div class="effect-kpi__sub">{{ kpi.sub }}</div>
      </div>
    </div>

    <div class="effect-panel__grid">
      <MiningVerdictCard :mining="mining" />
      <RuleSourceDistribution :items="rule_sources" />
      <DefectTopList :items="defects" />
    </div>
  </section>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { getEffectMetrics } from '@/api/analytic'
import {
  EFFECT_METRIC_DAY_OPTIONS,
  DEFAULT_EFFECT_METRIC_DAYS,
} from '@/constants/effect-metrics-const'
import { formatPercent } from '@/utils/number'
import type { EffectMetrics } from '@/types/effect-metrics'
import MiningVerdictCard from './MiningVerdictCard.vue'
import RuleSourceDistribution from './RuleSourceDistribution.vue'
import DefectTopList from './DefectTopList.vue'

const days = ref<number>(DEFAULT_EFFECT_METRIC_DAYS)
const loading = ref(true)
const metrics = ref<EffectMetrics | null>(null)

const mining = computed(() => metrics.value?.mining_effectiveness ?? null)
const rule_sources = computed(() => metrics.value?.rule_sources ?? [])
const defects = computed(() => metrics.value?.defects ?? [])

const window_text = computed(() => {
  const win = metrics.value?.window
  return win ? `${win.start} ~ ${win.end}` : ''
})

/**
 * 三个采纳侧 KPI
 * ⚠️ 比率无样本时后端给 null ⇒ 显示「—」，**不显示 0%**
 */
const kpi_items = computed(() => {
  const adoption = metrics.value?.adoption
  const convergence = metrics.value?.convergence
  const avg_rounds = convergence?.avg_rounds_to_qualified
  return [
    {
      key: 'not_worse',
      label: '未变差率',
      value: formatPercent(adoption?.not_worse_rate ?? null),
      sub: adoption
        ? `已评价 ${adoption.rounds_evaluated}/${adoption.rounds_total} 轮`
        : '—',
    },
    {
      key: 'landed',
      label: '实际落地率',
      value: formatPercent(adoption?.actual_landed_rate ?? null),
      sub: adoption
        ? `落地 ${adoption.landed_suggestions}/${adoption.suggestions_total} 条建议`
        : '—',
    },
    {
      key: 'convergence',
      label: '平均收敛轮次',
      value: avg_rounds === null || avg_rounds === undefined ? '—' : avg_rounds.toFixed(2),
      sub: convergence
        ? `合格 ${convergence.qualified_rounds} 轮（${convergence.min_rounds ?? '-'}~${convergence.max_rounds ?? '-'}）`
        : '—',
    },
  ]
})

async function loadMetrics() {
  loading.value = true
  try {
    const res = await getEffectMetrics(days.value)
    metrics.value = res?.data ?? null
  } catch {
    metrics.value = null
  } finally {
    loading.value = false
  }
}

function handleDaysChange() {
  loadMetrics()
}

onMounted(loadMetrics)
</script>

<style scoped lang="scss">
.effect-panel {
  background: var(--color-bg-base);
  border: 1px solid var(--color-border-lighter);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-sm);
  padding: var(--spacing-3);
  display: flex;
  flex-direction: column;
  gap: var(--spacing-3);

  &__header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--spacing-3);
  }

  &__title {
    font-size: var(--font-size-sm);
    font-weight: var(--font-weight-semibold);
    color: var(--color-text-primary);
  }

  &__actions {
    display: flex;
    align-items: center;
    gap: var(--spacing-2);
  }

  &__window {
    font-size: var(--font-size-xs);
    color: var(--color-text-secondary);
    font-family: 'Courier New', Consolas, monospace;
  }

  &__select {
    width: 7.5em;
  }

  &__kpis {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--spacing-2);
  }

  &__grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--spacing-2);

    > :last-child {
      grid-column: 1 / -1;
    }
  }
}

.effect-kpi {
  background: var(--color-bg-page);
  border-radius: var(--radius-base);
  padding: var(--spacing-2) var(--spacing-3);

  &__label {
    font-size: var(--font-size-xs);
    color: var(--color-text-regular);
  }

  &__value {
    font-size: var(--font-size-xl);
    font-weight: var(--font-weight-bold);
    line-height: 1.2;
    color: var(--color-text-primary);
    font-family: 'Courier New', Consolas, monospace;
  }

  &__sub {
    font-size: var(--font-size-xs);
    color: var(--color-text-secondary);
    font-family: 'Courier New', Consolas, monospace;
  }
}
</style>