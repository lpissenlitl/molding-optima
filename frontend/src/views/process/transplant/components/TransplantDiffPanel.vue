<!-- TransplantDiffPanel - 移植结果对照面板：体检结论 + 越限清单 + 源/目标参数差异 -->
<template>
  <div class="diff-panel">
    <!-- 体检结论 -->
    <div class="diff-panel__summary">
      <el-tag :type="over_limits.length ? 'warning' : 'success'" size="small">
        <AppIcon
          :icon="over_limits.length ? 'mdi:alert-outline' : 'mdi:check-circle-outline'"
          style="margin-right: 2px;"
        />
        {{ over_limits.length ? `${over_limits.length} 项超出目标机台上限` : '参数体检通过' }}
      </el-tag>
      <span v-if="check_report?.summary" class="diff-panel__summary-text">
        {{ check_report.summary }}
      </span>
    </div>

    <!-- 越限清单 -->
    <div v-if="over_limits.length" class="diff-panel__block">
      <div class="diff-panel__block-title">越限项</div>
      <el-table :data="over_limits" size="small" class="simple-table" border>
        <el-table-column label="参数" min-width="160" align="left">
          <template #default="scope">
            {{ paramLabel(scope.row.param) }}
            <span class="diff-panel__param-key">{{ scope.row.param }}</span>
          </template>
        </el-table-column>
        <el-table-column label="当前值" min-width="100" align="center">
          <template #default="scope">
            <span class="diff-panel__over-value">{{ scope.row.current_value }}</span>
          </template>
        </el-table-column>
        <el-table-column label="可设定上限" min-width="110" align="center">
          <template #default="scope">{{ scope.row.limit }}</template>
        </el-table-column>
        <el-table-column label="上限来源" min-width="160" align="left">
          <template #default="scope">
            <span class="diff-panel__param-key">{{ scope.row.limit_field }}</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 源/目标机台规格对照 -->
    <div class="diff-panel__block">
      <div class="diff-panel__block-title">机台规格对照</div>
      <el-table :data="machine_rows" size="small" class="simple-table" border>
        <el-table-column prop="label" label="项目" min-width="140" align="left" />
        <el-table-column prop="source" label="源机台" min-width="140" align="center" />
        <el-table-column prop="target" label="目标机台" min-width="140" align="center" />
      </el-table>
    </div>

    <!-- 参数差异对照 -->
    <div class="diff-panel__block">
      <div class="diff-panel__block-title">
        参数对照
        <el-radio-group v-model="diff_scope" size="small" style="margin-left: 12px;">
          <el-radio-button value="diff">仅差异</el-radio-button>
          <el-radio-button value="all">全部</el-radio-button>
        </el-radio-group>
      </div>
      <el-table :data="diff_rows" size="small" class="simple-table" border max-height="360">
        <el-table-column label="参数" min-width="170" align="left">
          <template #default="scope">
            {{ paramLabel(scope.row.name) }}
            <span class="diff-panel__param-key">{{ scope.row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column label="源值" min-width="110" align="center">
          <template #default="scope">{{ scope.row.source ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="目标值" min-width="110" align="center">
          <template #default="scope">
            <span :class="scope.row.changed ? 'diff-panel__changed' : ''">
              {{ scope.row.target ?? '—' }}
            </span>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'

const props = defineProps<{
  /** 越限清单（后端 detect_over_limits 的留痕结构） */
  over_limits?: any[]
  /** 体检结论（后端 judge_param_validity 的摘要） */
  check_report?: { ok?: boolean; summary?: string } | null
  /** 源机台规格（后端 transplant 响应 source 段） */
  source?: any
  /** 目标机台规格（后端 transplant 响应 target 段） */
  target?: any
  /** 源参数（flat 字段名 → 值） */
  source_flat?: Record<string, any>
  /** 目标参数（flat 字段名 → 值，页面所见值） */
  target_flat?: Record<string, any>
}>()

/** 参数名 → 中文标签（按业务前缀，段号后缀单独拼） */
const PARAM_LABELS: Record<string, string> = {
  inj_stg: '注射段数',
  inj_t: '注射时间',
  inj_dly_t: '注射延时',
  inj_pres: '注射压力',
  inj_spd: '注射速度',
  inj_pos: '注射位置',
  cool_t: '冷却时间',
  vps_mode: 'VP 切换模式',
  vps_pos: 'VP 切换位置',
  vps_t: 'VP 切换时间',
  vps_pres: 'VP 切换压力',
  vps_spd: 'VP 切换速度',
  hold_stg: '保压段数',
  hold_pres: '保压压力',
  hold_spd: '保压速度',
  hold_t: '保压时间',
  met_stg: '计量段数',
  met_pres: '计量压力',
  met_rot_spd: '计量螺杆转速',
  met_back_pres: '计量背压',
  met_pos: '计量位置',
  pre_met_decomp_mode: '储前松退模式',
  pre_met_decomp_pres: '储前松退压力',
  pre_met_decomp_spd: '储前松退速度',
  pre_met_decomp_t: '储前松退时间',
  pre_met_decomp_dist: '储前松退距离',
  pst_met_decomp_mode: '储后松退模式',
  pst_met_decomp_pres: '储后松退压力',
  pst_met_decomp_spd: '储后松退速度',
  pst_met_decomp_t: '储后松退时间',
  pst_met_decomp_dist: '储后松退距离',
  met_lim_t: '计量延时',
  met_end_pos: '计量终止位置',
  brl_temp_stg: '温度档数',
  noz_temp: '喷嘴温度',
  brl_temp: '料筒温度',
}

/** 参数名 → 中文标签 */
function paramLabel(name: string): string {
  const matched = /^(.*?)_(\d+)$/.exec(name)
  if (matched && PARAM_LABELS[matched[1]]) {
    return `${PARAM_LABELS[matched[1]]} ${matched[2]} 段`
  }
  return PARAM_LABELS[name] ?? name
}

// 状态

const diff_scope = ref<'diff' | 'all'>('diff')

// 派生

const over_limits = computed<any[]>(() => props.over_limits ?? [])

const check_report = computed(() => props.check_report ?? null)

/** 机台规格对照行 */
const machine_rows = computed(() => {
  const s = props.source ?? {}
  const t = props.target ?? {}
  return [
    {
      label: '螺杆直径',
      source: s.screw_diameter != null ? `${s.screw_diameter} mm` : '—',
      target: t.screw_diameter != null ? `${t.screw_diameter} mm` : '—',
    },
    {
      label: '驱动方式',
      source: s.drive_system ?? '—',
      target: t.drive_system ?? '—',
    },
    {
      label: '注射行程',
      source: s.max_injection_stroke != null ? `${s.max_injection_stroke} mm` : '—',
      target: t.max_injection_stroke != null ? `${t.max_injection_stroke} mm` : '—',
    },
  ]
})

/**
 * 参数差异行（两侧至少一侧有值才入表）
 * - 只做展示，不在前端做任何换算；差异判定 = 源值与目标值不相等
 */
const diff_rows = computed(() => {
  const source = props.source_flat ?? {}
  const target = props.target_flat ?? {}
  const names = new Set([...Object.keys(source), ...Object.keys(target)])
  const rows: Array<{ name: string; source: any; target: any; changed: boolean }> = []
  for (const name of Array.from(names).sort()) {
    const source_value = source[name] ?? null
    const target_value = target[name] ?? null
    if (source_value === null && target_value === null) continue
    const changed = source_value !== target_value
    if (diff_scope.value === 'diff' && !changed) continue
    rows.push({ name, source: source_value, target: target_value, changed })
  }
  return rows
})
</script>

<style scoped lang="scss">
.diff-panel {
  &__summary {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 12px;

    &-text {
      font-size: 12px;
      color: var(--el-text-color-secondary, #909399);
    }
  }

  &__block {
    margin-bottom: 16px;

    &-title {
      display: flex;
      align-items: center;
      padding: 6px 12px;
      margin-bottom: 8px;
      font-size: 13px;
      font-weight: 600;
      background: var(--el-fill-color-light, #f5f7fa);
      border-left: 3px solid var(--el-color-primary, #409eff);
    }
  }

  &__param-key {
    margin-left: 6px;
    font-size: 11px;
    color: var(--el-text-color-secondary, #909399);
  }

  &__over-value {
    color: var(--el-color-danger, #f56c6c);
    font-weight: 600;
  }

  &__changed {
    color: var(--el-color-primary, #409eff);
    font-weight: 600;
  }
}
</style>
