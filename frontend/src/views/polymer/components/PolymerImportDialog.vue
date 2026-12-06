<!-- PolymerImportDialog - 材料离线填表导入弹窗：宽表模板（一行一条材料），交互流程复用通用 ExcelImportDialog -->

<template>
  <ExcelImportDialog
    v-model:visible="visible"
    title="导入材料"
    unique-key-label="缩写 + 牌号重复时"
    :hint="hint_html"
    upload-tip="勿改动表头行与列"
    key-prop="material_key"
    key-label="材料（缩写 / 牌号）"
    list-key="materials"
    location-label="列组"
    :api="api"
    @success="emit('success')"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import ExcelImportDialog from '@/components/ExcelImportDialog.vue'
import {
  commitPolymerImport,
  downloadPolymerTemplate,
  validatePolymerImport,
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

const hint_html = '模板一张「批量材料」表，一行一条材料。<br />'
  + '表头按「组前缀-字段名」分为 材料 / 流变 / PVT / 机械 / 收缩 五组，勿改动表头行。<br />'
  + '唯一标识：「材料-缩写」+「材料-牌号」每行都要填，漏填该行作废。<br />'
  + '参数组与材料 1:1，整组留空 = 没有该组参数；枚举字段请从下拉里选（填中文）。<br />'
  + '校验不通过时不会写入任何数据。'

/** 材料相关的后端端点 */
const api = {
  downloadTemplate: downloadPolymerTemplate,
  validateImport: validatePolymerImport,
  commitImport: commitPolymerImport,
}
</script>