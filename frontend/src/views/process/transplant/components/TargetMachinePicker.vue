<!-- TargetMachinePicker - 目标机台选择器：注塑机 + 射台选择 + 目标射台规格摘要 -->
<template>
  <el-card class="box-card" shadow="never">
    <template #header>
      <div class="picker-header">
        <AppIcon icon="mdi:factory" class="picker-header__icon" />
        <span class="custom-form__title">目标机台</span>
      </div>
    </template>

    <el-form size="small" label-width="76px" @submit.prevent>
      <el-form-item label="注塑机">
        <el-select
          v-model="machine_id"
          filterable
          :loading="machine_loading"
          placeholder="按型号 / 设备编号 / 品牌检索"
          style="width: 100%"
          @change="onMachineChange"
        >
          <el-option
            v-for="item in machines"
            :key="item.id"
            :label="machineLabel(item)"
            :value="item.id"
          />
        </el-select>
      </el-form-item>

      <el-form-item label="射台">
        <el-select
          v-model="injection_index"
          :loading="detail_loading"
          :disabled="!units.length"
          placeholder="选择目标射台"
          style="width: 100%"
          @change="emitSelection"
        >
          <el-option
            v-for="(unit, index) in units"
            :key="unit.id ?? index"
            :label="unitLabel(unit, index)"
            :value="index"
          />
        </el-select>
      </el-form-item>
    </el-form>

    <el-descriptions v-if="summary" :column="2" size="small" border>
      <el-descriptions-item label="型号">
        {{ summary.model ?? '—' }}
      </el-descriptions-item>
      <el-descriptions-item label="设备编号">
        {{ summary.device_no ?? '—' }}
      </el-descriptions-item>
      <el-descriptions-item label="驱动方式">
        {{ summary.drive_system ?? '—' }}
      </el-descriptions-item>
      <el-descriptions-item label="螺杆直径">
        {{ summary.screw_diameter ?? '—' }} mm
      </el-descriptions-item>
      <el-descriptions-item label="注射行程">
        {{ summary.max_injection_stroke ?? '—' }} mm
      </el-descriptions-item>
      <el-descriptions-item label="注射压力上限">
        {{ summary.max_set_injection_pressure ?? '—' }} MPa
      </el-descriptions-item>
    </el-descriptions>
  </el-card>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { machineMethod } from '@/api'
import type { TargetSelection } from '../types'

const emit = defineEmits<{
  (e: 'change', payload: TargetSelection | null): void
}>()

// 状态

const machines = ref<any[]>([])
const machine_loading = ref(false)
const machine_id = ref<number | null>(null)

const detail_loading = ref(false)
const machine_detail = ref<any>(null)
const units = ref<any[]>([])
const injection_index = ref(0)

/** 详情请求序号：只有最后一次请求的结果会被采纳 */
let detail_seq = 0

// 派生

const current_unit = computed<any>(() => units.value[injection_index.value] ?? null)

const summary = computed(() => {
  const machine = machine_detail.value
  if (!machine) return null
  const unit = current_unit.value
  return {
    model: machine.model ?? null,
    device_no: machine.device_no ?? null,
    drive_system: machine.drive_system ?? null,
    screw_diameter: unit?.screw_diameter ?? null,
    max_injection_stroke: unit?.max_injection_stroke ?? null,
    max_set_injection_pressure: unit?.max_set_injection_pressure ?? null,
  }
})

/** 射台级单位（标准单位口径：MPa / mm/s / rpm / ℃） */
const unit_display = computed<Record<string, string>>(() => ({
  pressure_unit: current_unit.value?.pressure_unit ?? 'MPa',
  speed_unit: current_unit.value?.speed_unit ?? 'mm/s',
  screw_rotation_unit: current_unit.value?.screw_rotation_unit ?? 'rpm',
  back_pressure_unit: current_unit.value?.back_pressure_unit ?? 'MPa',
}))

// 标签

function machineLabel(item: any): string {
  const parts = [
    item.brand,
    item.model,
    item.device_no ? `编号 ${item.device_no}` : null,
  ].filter(Boolean)
  return parts.length ? parts.join(' · ') : `机台 #${item.id}`
}

function unitLabel(unit: any, index: number): string {
  return unit?.unit_code ? `射台 ${index + 1} · ${unit.unit_code}` : `射台 ${index + 1}`
}

// 数据加载

async function loadMachines() {
  machine_loading.value = true
  try {
    const res: any = await machineMethod.get({ page_no: 1, page_size: 100 } as any)
    if (res?.status === 0) {
      machines.value = res.data?.items ?? []
    } else {
      ElMessage.error(res?.msg || '机台列表加载失败')
    }
  } catch {
    // 拦截器已统一 toast
  } finally {
    machine_loading.value = false
  }
}

/**
 * 选中机台：取机台详情（含射台规格），默认第一个射台
 * - 机台列表接口不返回 injection_units，射台规格只能取机台详情
 */
async function onMachineChange(value: number) {
  const seq = ++detail_seq
  detail_loading.value = true
  machine_detail.value = null
  units.value = []
  injection_index.value = 0
  emit('change', null)

  try {
    const res: any = await machineMethod.getDetail(value)
    if (seq !== detail_seq) return
    machine_detail.value = res?.data ?? null
    units.value = machine_detail.value?.injection_units ?? []
    if (units.value.length) {
      injection_index.value = 0
      emitSelection()
    }
  } catch {
    // 拦截器已统一 toast
    if (seq === detail_seq) {
      machine_detail.value = null
      units.value = []
    }
  } finally {
    if (seq === detail_seq) {
      detail_loading.value = false
    }
  }
}

/** 射台切换：向外抛目标选择结果 */
function emitSelection() {
  if (!machine_id.value || !current_unit.value) {
    emit('change', null)
    return
  }
  emit('change', {
    machine_id: machine_id.value,
    injection_index: injection_index.value,
    machine: machine_detail.value,
    unit: current_unit.value,
    unit_display: unit_display.value,
  })
}

onMounted(() => {
  loadMachines()
})

/** 对外暴露：清空当前选择（页面重置用） */
defineExpose({
  reset() {
    detail_seq += 1
    machine_id.value = null
    machine_detail.value = null
    units.value = []
    injection_index.value = 0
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
