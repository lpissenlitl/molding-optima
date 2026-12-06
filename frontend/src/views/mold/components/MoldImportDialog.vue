<!-- MoldImportDialog - 模具离线填表导入弹窗：单套（模块块模板）与批量（宽表模板）两种模式，交互流程复用通用 ExcelImportDialog -->

<template>
  <ExcelImportDialog
    v-model:visible="visible"
    :title="dialog_title"
    :unique-key-label="unique_key_label"
    :hint="hint_html"
    :upload-tip="upload_tip"
    key-prop="mold_no"
    key-label="模具编号"
    list-key="molds"
    :location-label="is_batch ? '列组' : '模块块'"
    :api="api"
    @success="emit('success')"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import ExcelImportDialog from '@/components/ExcelImportDialog.vue'
import {
  commitMoldBatchImport,
  commitMoldImport,
  downloadMoldBatchTemplate,
  downloadMoldTemplate,
  validateMoldBatchImport,
  validateMoldImport,
} from '@/api'

interface Props {
  visible: boolean
  /** 批量模式：宽表结构（一张工作表放多套模具） */
  batch?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  visible: false,
  batch: false,
})

const emit = defineEmits<{
  'update:visible': [val: boolean]
  success: []
}>()

/** 同步可见性给外部 */
const visible = computed({
  get: () => props.visible,
  set: (val: boolean) => emit('update:visible', val),
})

/** 是否批量模式（宽表：一行一条记录，一套模具多行） */
const is_batch = computed(() => props.batch)

const dialog_title = computed(() => (is_batch.value ? '批量导入模具' : '导入模具'))

const unique_key_label = '编号重复时'

const hint_html = computed(() =>
  is_batch.value
    ? '模板一张「批量模具」表，一行一条记录，可放多套模具。<br />'
      + '表头按「组前缀-字段名」分为 模具 / 冷却 / 顶出 / 浇注 / 型腔 / 浇口 六组，勿改动表头行。<br />'
      + '分层补充：父级字段只在切换时填一次，后续行留空即沿用上一行（同一型腔的多个浇口只填浇口组）。<br />'
      + '枚举字段请从下拉里选（填中文）；校验不通过时不会写入任何数据。'
    : '模板一张「模具信息」表，内含 6 个模块块：模具基本信息 / 冷却系统 / 顶出系统 / 浇注系统 / 型腔 / 浇口。<br />'
      + 'A 列是字段名（勿改动），B 列填内容；层次写在标记行里（【浇注系统 1】→【型腔 1-1】→【浇口 1-1-1】），无需手填关联键。<br />'
      + '枚举字段请从下拉里选（填中文）；一次导入一个模具；校验不通过时不会写入任何数据。'
)

const upload_tip = computed(() =>
  is_batch.value ? '勿改动表头行与列' : '勿改动标记行与字段名'
)

/** 两种模式各自的后端端点（单套走模块块模板，批量走宽表模板） */
const api = computed(() =>
  is_batch.value
    ? {
        downloadTemplate: downloadMoldBatchTemplate,
        validateImport: validateMoldBatchImport,
        commitImport: commitMoldBatchImport,
      }
    : {
        downloadTemplate: downloadMoldTemplate,
        validateImport: validateMoldImport,
        commitImport: commitMoldImport,
      }
)
</script>