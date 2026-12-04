<!-- TransplantCreate - 工艺移植（/process/transplant）：源工艺 → 目标机台 → 换算 → 对照 → 落库为新工艺 -->
<template>
  <div class="transplant-create">
    <!-- 顶部：源工艺 / 目标机台 两栏并排 -->
    <el-row :gutter="16">
      <el-col :lg="12" :xl="12">
        <SourceProcessPicker ref="source_picker_ref" @change="onSourceChange" />
      </el-col>
      <el-col :lg="12" :xl="12">
        <TargetMachinePicker ref="target_picker_ref" @change="onTargetChange" />
      </el-col>
    </el-row>

    <!-- 参数面板：源参数 / 目标参数 切换显示（同一时刻只渲染一个表单，避免参数被压缩） -->
    <el-card v-if="source" class="box-card" shadow="never" style="margin-top: 16px;">
      <template #header>
        <div class="panel-header">
          <AppIcon icon="mdi:swap-horizontal" class="panel-header__icon" />
          <span class="custom-form__title">工艺参数</span>
          <el-radio-group v-model="active_panel" size="small" class="panel-header__switch">
            <el-radio-button value="source">源参数</el-radio-button>
            <el-radio-button value="target" :disabled="!result">目标参数</el-radio-button>
          </el-radio-group>
        </div>
      </template>

      <!-- 源参数在换算后被改动 ⇒ 换算结果失效 -->
      <el-alert
        v-if="source_dirty"
        type="warning"
        :closable="false"
        show-icon
        title="源参数在换算后被修改，当前换算结果已失效，请重新执行转换"
        style="margin-bottom: 12px;"
      />

      <!-- 源参数：换算输入，可直接改 -->
      <div v-if="active_panel === 'source'">
        <div class="param-hint">
          <el-tag size="small" type="info">换算输入</el-tag>
          <span v-if="source_changed_count">
            已修改 {{ source_changed_count }} 项，{{
              result ? '需重新执行转换后生效' : '执行转换时按修改后的值换算'
            }}
          </span>
          <span v-else>与所选轮次参数一致</span>
        </div>
        <LibraryParameterForm
          :setting-process="source_setting"
          :machine-info="source?.unit_display"
        />
      </div>

      <!-- 目标参数：换算结果，可直接改 -->
      <div v-else>
        <div class="param-hint">
          <el-tag size="small" type="warning">换算结果</el-tag>
          <span v-if="target_changed_count">
            已修改 {{ target_changed_count }} 项，保存时按修改后的值落库
          </span>
          <span v-else>与换算结果一致</span>
        </div>
        <LibraryParameterForm
          :setting-process="target_setting"
          :machine-info="target?.unit_display"
        />
      </div>
    </el-card>

    <!-- 换算明细：体检结论 / 越限清单 / 机台规格 / 参数对照表 -->
    <el-card v-if="result" class="box-card" shadow="never" style="margin-top: 16px;">
      <template #header>
        <div class="panel-header">
          <AppIcon icon="mdi:compare" class="panel-header__icon" />
          <span class="custom-form__title">换算结果对照</span>
        </div>
      </template>

      <TransplantDiffPanel
        :over-limits="over_limits"
        :check-report="result.check_report"
        :source="result.source"
        :target="result.target"
        :source-flat="source_flat"
        :target-flat="target_flat"
      />
    </el-card>

    <!-- 底部固定操作栏 -->
    <div class="form-actions">
      <el-button @click="resetAll">
        <AppIcon icon="mdi:restore" style="margin-right: 4px;" />
        重置
      </el-button>
      <el-button
        type="primary"
        :loading="transplant_loading"
        :disabled="!can_transplant"
        @click="runTransplant"
      >
        <AppIcon icon="mdi:swap-horizontal" style="margin-right: 4px;" />
        执行转换
      </el-button>
      <el-button
        type="success"
        :loading="save_loading"
        :disabled="!can_save"
        @click="saveTransplant"
      >
        <AppIcon icon="mdi:content-save-outline" style="margin-right: 4px;" />
        保存为新工艺
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { processTransplant, processTransplantAndSave } from '@/api'
import {
  parameterToFlat,
  parameterFromFlat,
  PROCESS_FLAT_FIELDS,
  type ProcessParameterFlat,
} from '@/views/process/optimization/components/parameterTransform'
import LibraryParameterForm from '@/views/process/library/components/LibraryParameterForm.vue'
import SourceProcessPicker from '../components/SourceProcessPicker.vue'
import TargetMachinePicker from '../components/TargetMachinePicker.vue'
import TransplantDiffPanel from '../components/TransplantDiffPanel.vue'
import type { SourceSelection, TargetSelection } from '../types'

// 状态

const router = useRouter()

const source = ref<SourceSelection | null>(null)
const target = ref<TargetSelection | null>(null)

/** 后端换算响应（parameter / setting_process / over_limits / check_report / source / target） */
const result = ref<any>(null)
/** 源参数（嵌套结构，可编辑）：换算输入 */
const source_setting = ref<any>(null)
/** 源参数初始快照（flat，归一）：源侧人工修正的比较基准 */
const source_initial_flat = ref<Record<string, number | null>>({})
/** 目标参数（嵌套结构，可编辑）：落库值 */
const target_setting = ref<any>(null)
/** 目标参数初始快照（flat，归一）：目标侧人工修正的比较基准 */
const target_initial_flat = ref<Record<string, number | null>>({})
/** 换算时的源参数快照（flat，归一）：判断源参数是否在换算后又被改动 */
const converted_source_flat = ref<Record<string, number | null>>({})
/** 当前展示的参数面板 */
const active_panel = ref<'source' | 'target'>('source')

const transplant_loading = ref(false)
const save_loading = ref(false)

/** 子组件引用（重置时清空子组件内部选择） */
const source_picker_ref = ref<InstanceType<typeof SourceProcessPicker> | null>(null)
const target_picker_ref = ref<InstanceType<typeof TargetMachinePicker> | null>(null)

// 工具

/** 数值归一：v-number 产出的是字符串，比较与提交前统一转数值；空串归一为 null */
function normalizeValue(value: any): number | null {
  if (value === null || value === undefined) return null
  if (typeof value === 'number') return Number.isNaN(value) ? null : value
  if (typeof value === 'string') {
    const trimmed = value.trim()
    if (!trimmed) return null
    const num = Number(trimmed)
    return Number.isNaN(num) ? null : num
  }
  return null
}

/** flat 归一：白名单字段 → 数值|null（缺失字段补 null，便于逐字段比较） */
function normalizeFlat(flat: Record<string, any> | null | undefined): Record<string, number | null> {
  const source_flat = flat ?? {}
  const out: Record<string, number | null> = {}
  for (const key of PROCESS_FLAT_FIELDS) {
    out[key] = normalizeValue(source_flat[key])
  }
  return out
}

/** 人工修正项：相对基准发生变化的白名单字段（flat 字段名 → 修正值） */
function diffAgainst(
  base: Record<string, any>,
  edited: Record<string, any>,
): Record<string, number | null> {
  const changed: Record<string, number | null> = {}
  for (const key of PROCESS_FLAT_FIELDS) {
    const base_value = normalizeValue(base[key])
    const edited_value = normalizeValue(edited[key])
    if (base_value !== edited_value) changed[key] = edited_value
  }
  return changed
}

// 派生

const can_transplant = computed(() => Boolean(source.value && target.value))

const over_limits = computed<any[]>(() => result.value?.over_limits ?? [])

/** 源参数页面所见值（flat，归一） */
const source_edited_flat = computed(() => normalizeFlat(parameterToFlat(source_setting.value)))

/** 源侧人工修正项（相对源参数初始快照） */
const source_changed = computed(() =>
  diffAgainst(source_initial_flat.value, source_edited_flat.value),
)
const source_changed_count = computed(() => Object.keys(source_changed.value).length)

/** 目标参数页面所见值（flat，归一） */
const target_edited_flat = computed(() => normalizeFlat(parameterToFlat(target_setting.value)))

/** 目标侧人工修正项（相对换算结果快照） */
const target_changed = computed(() =>
  diffAgainst(target_initial_flat.value, target_edited_flat.value),
)
const target_changed_count = computed(() => Object.keys(target_changed.value).length)

/** 源参数在换算之后又被改动 ⇒ 换算结果失效，需重新执行转换 */
const source_dirty = computed(() => {
  if (!result.value) return false
  return (
    Object.keys(diffAgainst(converted_source_flat.value, source_edited_flat.value)).length > 0
  )
})

const can_save = computed(
  () => Boolean(result.value && source.value && target.value) && !source_dirty.value,
)

/** 对照表取值：源值 = 页面所见的源参数，目标值 = 页面所见的目标参数 */
const source_flat = computed(() => source_edited_flat.value)
const target_flat = computed(() => target_edited_flat.value)

// 操作

/** 源工艺变化：重建源参数表单 + 清空换算结果（换算结果与源强相关） */
function onSourceChange(payload: SourceSelection | null) {
  source.value = payload
  source_setting.value = payload ? parameterFromFlat(payload.parameter) : null
  source_initial_flat.value = normalizeFlat(parameterToFlat(source_setting.value))
  clearResult()
  active_panel.value = 'source'
}

/** 目标机台变化：清空换算结果 */
function onTargetChange(payload: TargetSelection | null) {
  target.value = payload
  clearResult()
}

function clearResult() {
  result.value = null
  target_setting.value = null
  target_initial_flat.value = {}
  converted_source_flat.value = {}
  if (active_panel.value === 'target') active_panel.value = 'source'
}

/** 执行转换：后端按目标机台规格换算源参数（源侧人工修正作为换算输入） */
async function runTransplant() {
  if (!source.value || !target.value) return

  transplant_loading.value = true
  try {
    const res: any = await processTransplant({
      source_parameter_id: source.value.parameter_id,
      target_machine_id: target.value.machine_id,
      target_injection_index: target.value.injection_index,
      // 源侧修正落在换算输入上：只提交改过的字段，未改动的沿用库里选中轮次的参数
      source_parameter: source_changed_count.value
        ? (source_changed.value as ProcessParameterFlat)
        : undefined,
    })
    if (res?.status !== 0) {
      ElMessage.error(res?.msg || '换算失败')
      return
    }
    const data = res?.data ?? {}
    result.value = data
    target_setting.value = data.setting_process ?? null
    // 目标侧修正基准 = 表单初始值（与页面上看到的换算结果同源，避免精度规整造成的假差异）
    target_initial_flat.value = normalizeFlat(parameterToFlat(target_setting.value))
    // 记录换算时的源参数快照：之后源参数再被改动 ⇒ 换算结果失效
    converted_source_flat.value = { ...source_edited_flat.value }
    active_panel.value = 'target'
    ElMessage.success('换算完成，可人工修正目标参数后保存')
  } catch {
    // 拦截器已统一 toast
  } finally {
    transplant_loading.value = false
  }
}

/** 保存为新工艺：落库为 draft 状态的工艺条件，落库后跳转智能调机继续优化 */
async function saveTransplant() {
  if (!source.value || !target.value || !result.value) return
  if (source_dirty.value) {
    ElMessage.warning('源参数已修改，请重新执行转换后再保存')
    return
  }

  save_loading.value = true
  try {
    const res: any = await processTransplantAndSave({
      source_parameter_id: source.value.parameter_id,
      target_machine_id: target.value.machine_id,
      target_injection_index: target.value.injection_index,
      strict: false,
      // 源侧修正落在换算输入上，目标侧修正落在落库值上：都只提交改过的字段
      source_parameter: source_changed_count.value
        ? (source_changed.value as ProcessParameterFlat)
        : undefined,
      target_parameter: target_changed_count.value
        ? (target_changed.value as ProcessParameterFlat)
        : undefined,
    })
    if (res?.status !== 0) {
      ElMessage.error(res?.msg || '保存失败')
      return
    }
    const condition_id = res?.data?.condition?.id
    ElMessage.success('已保存为新工艺')
    if (condition_id) {
      router.push(`/process/optimization?condition_id=${condition_id}`)
    }
  } catch {
    // 拦截器已统一 toast
  } finally {
    save_loading.value = false
  }
}

/** 重置页面：清空选择与换算结果 */
function resetAll() {
  source.value = null
  target.value = null
  source_setting.value = null
  source_initial_flat.value = {}
  clearResult()
  active_panel.value = 'source'
  source_picker_ref.value?.reset()
  target_picker_ref.value?.reset()
}
</script>

<style scoped lang="scss">
.transplant-create {
  padding: 16px 16px 96px;
}

.panel-header {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;

  &__icon {
    width: 18px;
    height: 18px;
    color: #606266;
  }

  /* 切换控件靠右 */
  &__switch {
    margin-left: auto;
  }
}

/* 参数面板上方的说明条 */
.param-hint {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--el-text-color-regular, #606266);
  background: var(--el-fill-color-light, #f5f7fa);
  border-left: 3px solid var(--el-color-primary, #409eff);
}
</style>
