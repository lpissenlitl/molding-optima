<!-- VersionAppendDrawer - 工艺档案「基于此版本调整」：以基准版本参数为起点追加新版本 -->
<template>
  <el-drawer
    v-model="visible"
    title="基于此版本调整"
    direction="rtl"
    size="90%"
    :close-on-click-modal="false"
    append-to-body
    destroy-on-close
  >
    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px">
      基准版本：{{ base_version_label }}。新版本会追加到本档案并自动成为「当前使用版」；基准版本原样保留为只读历史版本。
    </el-alert>

    <el-form size="small" label-width="90px">
      <el-form-item label="调整说明">
        <el-input
          v-model="change_note"
          type="textarea"
          :rows="2"
          maxlength="200"
          show-word-limit
          placeholder="选填：说明这版改了什么、为什么改"
        />
      </el-form-item>
    </el-form>

    <LibraryParameterForm
      v-if="setting_process"
      ref="parameterRef"
      :setting-process="setting_process"
      :machine-info="machineInfo ?? {}"
    />

    <template #footer>
      <el-button @click="visible = false">
        <AppIcon icon="mdi:close" style="margin-right: 4px; font-size: 14px;" />
        取消
      </el-button>
      <el-button type="primary" :loading="submitting" @click="onSubmit">
        <AppIcon icon="mdi:source-fork" style="margin-right: 4px; font-size: 14px;" />
        生成新版本
      </el-button>
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
/** VersionAppendDrawer 工艺档案追加新版本抽屉
 *  - 基准版本参数预填进表单，用户在此基础上微调后提交
 *  - 提交走 POST /api/processes/records/<condition_id>/parameters/，新版本自动成为当前使用版
 *  - 容器用 el-drawer（与调机历史抽屉同形态）：全量工艺参数表单需要整屏高度铺开 */
import { ref, computed, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { processRecordParameterAppend } from '@/api'
import { parameterFromFlat } from '@/views/process/optimization/components/parameterTransform'
import LibraryParameterForm from './LibraryParameterForm.vue'

const props = defineProps<{
  modelValue: boolean
  /** 档案 ID（condition_id） */
  conditionId: number
  /** 基准版本（flat parameter dict） */
  baseParameter: any
  /** 机台信息（决定参数单位显示） */
  machineInfo?: any
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'success', payload: any): void
}>()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
})

const setting_process = ref<any>(null)
const change_note = ref('')
const submitting = ref(false)

/** 基准版本标识：第 N 版 + 工艺编号（用户需明确「正在基于哪一版调整」） */
const base_version_label = computed(() => {
  const base = props.baseParameter
  if (!base) return '—'
  const no = base.seq_idx ? `第 ${base.seq_idx} 版` : `版本 #${base.id}`
  return base.parameter_no ? `${no}（${base.parameter_no}）` : no
})

// 打开时用基准版本参数预填表单（每次重置，避免沿用上一版的编辑痕迹）
watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    setting_process.value = props.baseParameter ? parameterFromFlat(props.baseParameter) : null
    change_note.value = ''
  },
)

async function onSubmit() {
  if (!props.baseParameter?.id) {
    ElMessage.error('未选择基准版本')
    return
  }
  if (!setting_process.value) {
    ElMessage.error('基准版本参数为空，无法生成新版本')
    return
  }
  submitting.value = true
  try {
    const res: any = await processRecordParameterAppend(props.conditionId, {
      base_parameter_id: props.baseParameter.id,
      parameter: { setting_process: setting_process.value },
      change_note: change_note.value || null,
      param_source: 'manual_adjusted',
    })
    if (res?.status === 0) {
      ElMessage.success('新版本已生成，并成为当前使用版')
      emit('success', res.data)
      visible.value = false
    } else {
      ElMessage.error(res?.msg || '生成新版本失败')
    }
  } catch {
    // 拦截器已统一 toast
  } finally {
    submitting.value = false
  }
}
</script>
