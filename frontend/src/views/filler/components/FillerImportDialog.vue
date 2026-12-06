<!-- FillerImportDialog - 填充物离线填表导入弹窗：宽表模板（一行一条填充物），交互流程复用通用 ExcelImportDialog -->

<template>
  <ExcelImportDialog
    v-model:visible="visible"
    title="导入填充物"
    unique-key-label="名称重复时"
    :hint="hint_html"
    upload-tip="勿改动表头行与列"
    key-prop="filler_name"
    key-label="填充物（名称）"
    list-key="fillers"
    location-label="列组"
    :api="api"
    @success="emit('success')"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import ExcelImportDialog from '@/components/ExcelImportDialog.vue'
import {
  commitFillerImport,
  downloadFillerTemplate,
  validateFillerImport,
} from '@/api'

interface Props {
  visible: boolean
}

const props = withDefaults(defineProps<Props>(), {
  visible: false,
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

const hint_html = '模板一张「批量填充物」表，一行一条填充物。<br />'
  + '表头为「填充物-字段名」，勿改动表头行。<br />'
  + '唯一标识：「填充物-名称」每行都要填，漏填该行作废。<br />'
  + '枚举字段（形状）请从下拉里选（填中文）；其余字段按列说明填写。<br />'
  + '覆盖更新以文件内容为准，未填写的字段会被清空；校验不通过时不会写入任何数据。'

/** 填充物相关的后端端点 */
const api = {
  downloadTemplate: downloadFillerTemplate,
  validateImport: validateFillerImport,
  commitImport: commitFillerImport,
}
</script>
