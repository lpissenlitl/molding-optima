<!-- SourceProcessPicker - 源工艺选择器：挑一条归档工艺 + 该工艺下的某一轮参数 -->
<template>
  <el-card class="box-card" shadow="never">
    <template #header>
      <div class="picker-header">
        <AppIcon icon="mdi:file-document-outline" class="picker-header__icon" />
        <span class="custom-form__title">源工艺</span>
      </div>
    </template>

    <el-form size="small" label-width="76px" @submit.prevent>
      <el-form-item label="源工艺">
        <el-select
          v-model="condition_id"
          filterable
          :loading="condition_loading"
          placeholder="按工艺编号 / 模具 / 机台检索"
          style="width: 100%"
          @change="onConditionChange"
        >
          <el-option
            v-for="item in conditions"
            :key="item.id"
            :label="conditionLabel(item)"
            :value="item.id"
          />
        </el-select>
      </el-form-item>

      <el-form-item label="工艺版本">
        <el-select
          v-model="parameter_id"
          :loading="parameter_loading"
          :disabled="!condition_id"
          placeholder="选择要移植的工艺版本（默认当前使用版）"
          style="width: 100%"
          @change="onParameterChange"
        >
          <el-option
            v-for="item in parameters"
            :key="item.id"
            :label="parameterLabel(item)"
            :value="item.id"
          />
        </el-select>
      </el-form-item>
    </el-form>

    <el-descriptions v-if="summary" :column="2" size="small" border>
      <el-descriptions-item label="工艺编号">
        {{ summary.condition_no ?? '—' }}
      </el-descriptions-item>
      <el-descriptions-item label="模具">
        {{ summary.mold_no ?? '—' }}
      </el-descriptions-item>
      <el-descriptions-item label="材料">
        {{ summary.polymer ?? '—' }}
      </el-descriptions-item>
      <el-descriptions-item label="源机台">
        {{ summary.machine_label }}
      </el-descriptions-item>
      <el-descriptions-item label="螺杆直径">
        {{ summary.screw_diameter ?? '—' }} mm
      </el-descriptions-item>
      <el-descriptions-item label="驱动方式">
        {{ summary.drive_system ?? '—' }}
      </el-descriptions-item>
    </el-descriptions>
  </el-card>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import {
  processRecordMethod,
  processRecordParameterList,
  processConditionDetail,
  machineMethod,
} from '@/api'
import { parameterFromFlat } from '@/views/process/optimization/components/parameterTransform'
import { paramSourceLabel } from '@/views/process/shared/process-const'
import type { SourceSelection } from '../types'

const emit = defineEmits<{
  (e: 'change', payload: SourceSelection | null): void
}>()

// 状态

const conditions = ref<any[]>([])
const condition_loading = ref(false)
const condition_id = ref<number | null>(null)

const parameters = ref<any[]>([])
const parameter_loading = ref(false)
const parameter_id = ref<number | null>(null)

const condition_detail = ref<any>(null)
const machine_detail = ref<any>(null)
const source_unit = ref<any>(null)

// 派生

/** 源机台摘要（无源机台时为空） */
const summary = computed(() => {
  const condition = condition_detail.value
  if (!condition) return null
  const machine = machine_detail.value ?? condition.machine_info ?? null
  const unit = source_unit.value
  const polymer = condition.polymer_info ?? null
  return {
    condition_no: condition.condition_no ?? null,
    mold_no: condition.mold_info?.mold_no ?? null,
    polymer: polymer ? `${polymer.abbreviation ?? ''} ${polymer.grade ?? ''}`.trim() || null : null,
    machine_label: machine ? `${machine.model ?? ''} / ${machine.device_no ?? ''}`.trim() || '—' : '—',
    screw_diameter: unit?.screw_diameter ?? null,
    drive_system: machine?.drive_system ?? null,
  }
})

/** 射台级单位（标准单位口径：MPa / mm/s / rpm / ℃） */
const unit_display = computed<Record<string, string>>(() => ({
  pressure_unit: source_unit.value?.pressure_unit ?? 'MPa',
  speed_unit: source_unit.value?.speed_unit ?? 'mm/s',
  screw_rotation_unit: source_unit.value?.screw_rotation_unit ?? 'rpm',
  back_pressure_unit: source_unit.value?.back_pressure_unit ?? 'MPa',
}))

// 标签

/** 工艺选项文案：工艺编号 · 模具 · 机台 */
function conditionLabel(item: any): string {
  const parts = [
    item.condition_no,
    item.mold_no ? `模具 ${item.mold_no}` : null,
    item.machine_model ? `机台 ${item.machine_model}` : null,
  ].filter(Boolean)
  return parts.length ? parts.join(' · ') : `工艺 #${item.id}`
}

/** 版本选项文案：版本号 · 当前使用标记 · 参数来源 · 参数编号 */
function parameterLabel(item: any): string {
  const source = paramSourceLabel(item.param_source) || '未知'
  const seq = item.seq_idx != null ? `第 ${item.seq_idx} 版` : `版本 #${item.id}`
  const active = item.is_active ? '当前使用' : '历史版本'
  return `${seq} · ${active} · ${source} · ${item.parameter_no ?? '-'}`
}

// 数据加载

/** 加载归档工艺列表：一次取回全部归档工艺，本地按编号 / 模具 / 机台检索 */
async function loadConditions() {
  condition_loading.value = true
  try {
    const res: any = await processRecordMethod.get({
      page_no: 1,
      page_size: 50,
      // 只取归档工艺：排除调机建档记录（origin_type=ai_recommendation）
      exclude_origin_type: 'ai_recommendation',
    } as any)
    if (res?.status === 0) {
      conditions.value = res.data?.items ?? []
    } else {
      ElMessage.error(res?.msg || '工艺列表加载失败')
    }
  } catch {
    // 拦截器已统一 toast
  } finally {
    condition_loading.value = false
  }
}

/**
 * 选中源工艺：并行取工艺详情与该工艺的全部参数轮次
 * - 轮次列表走 records/<id>/parameter-list，一次返回该 condition 下的全部轮次
 */
async function onConditionChange(value: number) {
  parameter_id.value = null
  parameters.value = []
  condition_detail.value = null
  machine_detail.value = null
  source_unit.value = null
  emit('change', null)

  parameter_loading.value = true
  try {
    const [detailRes, paramRes] = await Promise.all([
      processConditionDetail(value),
      processRecordParameterList(value),
    ])
    const detail: any = detailRes?.data ?? {}
    // 详情返回的是扁平 condition（嵌套信息在顶层），兼容 {condition:{...}} 包装形态
    condition_detail.value = detail.condition ?? detail

    const list: any[] = paramRes?.data?.parameters ?? []
    parameters.value = list
    if (list.length) {
      // 默认取当前使用版（档案指针）；指针缺失时回落最后一版
      const active_id = paramRes?.data?.active_parameter_id ?? null
      const active = list.find((p: any) => p.id === active_id || p.is_active)
      const target = active ?? list[list.length - 1]
      parameter_id.value = target.id
      await onParameterChange(target.id)
    }
  } catch {
    // 拦截器已统一 toast
  } finally {
    parameter_loading.value = false
  }
}

/**
 * 选中参数轮次：补齐源射台规格后抛出源选择结果
 * - 射台规格只能走机台详情接口，condition 列表与详情都不带 injection_units
 */
async function onParameterChange(value: number) {
  const parameter = parameters.value.find((item) => item.id === value)
  if (!parameter) {
    emit('change', null)
    return
  }

  const condition = condition_detail.value
  const machine_id = condition?.machine_info?.id ?? condition?.injection_machine_id ?? null
  const injection_index = condition?.injection_index ?? 0

  if (machine_id) {
    try {
      const res: any = await machineMethod.getDetail(machine_id)
      machine_detail.value = res?.data ?? null
      const units: any[] = machine_detail.value?.injection_units ?? []
      source_unit.value = units[injection_index] ?? units[0] ?? null
    } catch {
      // 拦截器已统一 toast：机台规格缺失时只影响单位展示，不阻断选择
      machine_detail.value = null
      source_unit.value = null
    }
  }

  emit('change', {
    condition_id: condition_id.value as number,
    parameter_id: parameter.id,
    condition,
    parameter,
    setting_process: parameterFromFlat(parameter as any),
    machine: machine_detail.value ?? condition?.machine_info ?? null,
    unit: source_unit.value,
    injection_index,
    unit_display: unit_display.value,
  })
}

onMounted(() => {
  loadConditions()
})

/** 对外暴露：清空当前选择（页面重置用） */
defineExpose({
  reset() {
    condition_id.value = null
    parameter_id.value = null
    parameters.value = []
    condition_detail.value = null
    machine_detail.value = null
    source_unit.value = null
  },
})
</script>

<style scoped lang="scss">
.picker-header {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;

  &__icon {
    width: 18px;
    height: 18px;
    color: #606266;
  }
}
</style>
