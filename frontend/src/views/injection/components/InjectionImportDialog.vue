<!-- InjectionImportDialog - 注塑机离线填表导入弹窗：宽表模板（机台 + 射台分层，一个射台占一行），交互流程复用通用 ExcelImportDialog -->

<template>
  <ExcelImportDialog
    v-model:visible="visible"
    title="导入注塑机"
    unique-key-label="设备编号重复时"
    :hint="hint_html"
    upload-tip="勿改动表头行与列"
    key-prop="device_no"
    key-label="注塑机（设备编号）"
    list-key="machines"
    location-label="列组"
    :api="api"
    @success="emit('success')"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import ExcelImportDialog from '@/components/ExcelImportDialog.vue'
import {
  commitInjectionImport,
  downloadInjectionTemplate,
  validateInjectionImport,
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

const hint_html = '模板一张「批量注塑机」表，表头分为 机台 / 射台 两组，勿改动表头行。<br />'
  + '一台机台至少一行：机台列填了任何值就表示切换到新机台，此时「机台-设备编号」必填。<br />'
  + '射台与机台 1:N（默认一台机台一个射台），一个射台占一行。<br />'
  + '每台注塑机至少要有一个射台行，射台编号必填。<br />'
  + '同一机台的续行把机台列留空，即沿用上一行的机台；机台组的「射台数量」要与该机台的射台行数一致。<br />'
  + '枚举字段（通讯协议 / 锁模方式 / 顶出方式等）按文本填写，词表与设备详情页下拉一致。<br />'
  + '覆盖更新以文件内容为准：未填写的字段会被清空，没有射台行的机台会清空原有射台。'

/** 注塑机相关的后端端点 */
const api = {
  downloadTemplate: downloadInjectionTemplate,
  validateImport: validateInjectionImport,
  commitImport: commitInjectionImport,
}
</script>
