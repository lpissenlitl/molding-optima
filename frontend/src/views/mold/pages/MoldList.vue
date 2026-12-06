<!-- MoldList - 模具列表页：BaseTable（列定义/密度切换/列筛选/偏好持久化 view-name="mold_list"）+ 路由跳转编辑新建 + 操作列编辑/删除 -->

<template>
  <div class="page-stack">
    <!-- 搜索表单 -->
    <MoldSearchForm
      :query-detail="query"
      @search="onSearch"
      @reset="onReset"
    />

    <!-- 表格 -->
    <BaseTable
      :data="list_data.items"
      :total="list_data.total"
      :query="query"
      :columns.sync="table_columns"
      :loading="list_loading"
      :table-size.sync="table_size"
      :height-offset="220"
      view-name="mold_list"
      @size-change="(v: number) => { query.page_size = v; query.page_no = 1; fetchList() }"
      @current-change="(v: number) => { query.page_no = v; fetchList() }"
      @row-dblclick="goEdit"
      @selection-change="(rows: any[]) => selected_rows = rows"
    >
      <!-- 顶部工具栏 -->
      <template #toolbar>
        <el-button
          type="success"
          :disabled="!hasPermission('create_mold')"
          @click="goCreate"
        >
          <AppIcon icon="mdi:plus" style="margin-right: 4px; font-size: 14px;" />
          新建模具
        </el-button>
        <el-button
          type="danger"
          :disabled="selected_rows.length === 0"
          @click="batchDelete"
        >
          <AppIcon icon="mdi:delete-outline" style="margin-right: 4px; font-size: 14px;" />
          批量删除
          <span v-if="selected_rows.length > 0" style="margin-left: 4px;">
            ({{ selected_rows.length }})
          </span>
        </el-button>
        <el-button
          type="primary"
          plain
          :disabled="!hasPermission('create_mold')"
          @click="import_dialog_visible = true"
        >
          <AppIcon icon="mdi:file-upload-outline" style="margin-right: 4px; font-size: 14px;" />
          导入模具
        </el-button>
        <el-button
          type="primary"
          plain
          :disabled="!hasPermission('create_mold')"
          @click="batch_import_dialog_visible = true"
        >
          <AppIcon icon="mdi:table-plus" style="margin-right: 4px; font-size: 14px;" />
          批量导入
        </el-button>
        <el-button
          type="primary"
          plain
          :disabled="!hasPermission('view_mold')"
          @click="exportMoldsBatch"
        >
          <AppIcon icon="mdi:file-export-outline" style="margin-right: 4px; font-size: 14px;" />
          批量导出
        </el-button>
      </template>

      <!-- 模具编号列：可点击跳编辑 -->
      <template #cell-mold_no="{ row }">
        <el-link
          v-if="row.mold_no"
          type="primary"
          @click="goEdit(row)"
          :disabled="!hasPermission('view_mold')"
        >
          {{ row.mold_no }}
        </el-link>
        <span v-else style="color: #c0c4cc;">—</span>
      </template>

      <!-- 行操作列 -->
      <template #append-columns>
        <el-table-column label="操作" width="250" align="center" fixed="right">
          <template #default="{ row }">
            <span class="row-action-buttons">
              <el-button type="text"
                @click="goEdit(row)"
                :disabled="!hasPermission('view_mold')"
              >
                <AppIcon icon="mdi:pencil-outline" style="margin-right: 4px; font-size: 14px;" />
                编辑
              </el-button>
              <el-button type="text"
                @click="exportMold(row)"
                :disabled="!hasPermission('view_mold')"
              >
                <AppIcon icon="mdi:file-export-outline" style="margin-right: 4px; font-size: 14px;" />
                导出
              </el-button>
              <el-button type="text"
                class="text-danger"
                @click="deleteMold(row)"
                :disabled="!hasPermission('delete_mold')"
              >
                <AppIcon icon="mdi:delete-outline" style="margin-right: 4px; font-size: 14px;" />
                删除
              </el-button>
            </span>
          </template>
        </el-table-column>
      </template>
    </BaseTable>

    <!-- 离线填表导入弹窗 -->
    <MoldImportDialog
      v-model:visible="import_dialog_visible"
      @success="fetchList"
    />

    <!-- 批量离线填表导入弹窗（宽表：一行一条记录，一套模具多行） -->
    <MoldImportDialog
      v-model:visible="batch_import_dialog_visible"
      batch
      @success="fetchList"
    />
  </div>
</template>

<script setup lang="ts">
/** MoldList 数据流：编辑/新建走 router.push('/mold/new') 或 router.push('/mold/:id/edit')，MoldForm 自身处理详情加载、保存提交、保存后 router.push('/mold/list') 返回，列表通过 activated / onMounted 自动重新拉取；列表字段顺序 / 列显隐 / 密度 / pageSize 通过 view-name="mold_list" 自动持久化 */

import { ref, reactive, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { hasPermission } from '@/utils/permission'
import BaseTable, { type BaseTableColumn } from '@/components/BaseTable.vue'
import MoldSearchForm from '../components/MoldSearchForm.vue'
import MoldImportDialog from '../components/MoldImportDialog.vue'
import { moldMethod, exportMoldExcel, exportMoldsBatchExcel } from '@/api'
import {
  moldTypeOptions,
  moldCategoryOptions,
  moldStructureOptions,
  partRemovalActionOptions,
  liftingTypeOptions,
} from '@/constants/mold-const'
import { getOptionLabel, type OptionItem } from '@/utils/array-utils'

// 类型

interface ListData {
  total: number
  items: any[]
}

// 状态

const router = useRouter()

// 查询参数（与 MoldSearchForm 的 queryDetail 字段保持一致）
const query = reactive({
  page_no: 1,
  page_size: 20,
  mold_no: undefined as string | undefined,
  mold_name: undefined as string | undefined,
  category: undefined as string | undefined,
  structure: undefined as string | undefined,
  cavity_layout: undefined as string | undefined,
  manufacturing_method: undefined as string | undefined,
})

const list_data = ref<ListData>({ total: 0, items: [] })
const list_loading = ref(false)
const table_size = ref<'small' | 'default' | 'large'>('default')
const selected_rows = ref<any[]>([])
// 导入弹窗可见性（弹窗式，不占用页面布局）
const import_dialog_visible = ref(false)
// 批量导入弹窗可见性（宽表结构）
const batch_import_dialog_visible = ref(false)

// 列定义：visible: true → 默认显示；visible: false → 默认隐藏（高级列，用户可手动打开列筛选启用）；filterable: true → 启用 BaseTable 列筛选（漏斗），从 BaseTableColumn.filterable 读取

/** 枚举列格式化：后端存 const 的 code，列表展示中文标签 */
function enumFormatter(options: OptionItem[]) {
  return (value: any) => (value ? getOptionLabel(value, options) : '')
}

const table_columns = ref<BaseTableColumn[]>([
  { visible: true, label: '模具编号', prop: 'mold_no', minWidth: 120, align: 'center', sortable: true, tooltip: false, filterable: false },
  { visible: true, label: '模具名称', prop: 'mold_name', minWidth: 200, align: 'left', header_align: 'center', sortable: false, tooltip: true, filterable: false },
  { visible: true, label: '模具类型', prop: 'mold_type', minWidth: 110, align: 'center', sortable: false, tooltip: false, filterable: false, formatLabel: enumFormatter(moldTypeOptions) },
  { visible: true, label: '模具类别', prop: 'category', minWidth: 100, align: 'center', sortable: false, tooltip: false, filterable: false, formatLabel: enumFormatter(moldCategoryOptions) },
  { visible: true, label: '制作方式', prop: 'manufacturing_method', minWidth: 100, align: 'center', sortable: false, tooltip: false, filterable: false },
  { visible: true, label: '模具结构', prop: 'structure', minWidth: 100, align: 'center', sortable: false, tooltip: false, filterable: false, formatLabel: enumFormatter(moldStructureOptions) },
  { visible: true, label: '模腔布局', prop: 'cavity_layout', minWidth: 100, align: 'center', sortable: false, tooltip: false, filterable: false },
  { visible: true, label: '注射次数', prop: 'shot_count', minWidth: 100, align: 'center', sortable: false, tooltip: false, filterable: false },
  { visible: true, label: '产品大类', prop: 'product_category', minWidth: 120, align: 'center', sortable: false, tooltip: false, filterable: false },
  { visible: true, label: '产品中类', prop: 'product_subcategory', minWidth: 120, align: 'center', sortable: false, tooltip: false, filterable: false },
  { visible: true, label: '产品小类', prop: 'product_model', minWidth: 120, align: 'center', sortable: false, tooltip: false, filterable: false },
  { visible: true, label: '注塑周期[s]', prop: 'target_cycle_time', minWidth: 120, align: 'center', sortable: true, tooltip: false, filterable: false },
  { visible: true, label: '推荐吨位[Ton]', prop: 'recommended_tonnage', minWidth: 150, align: 'center', sortable: true, tooltip: false, filterable: false },
  { visible: true, label: '最小锁模力[Ton]', prop: 'min_clamping_force', minWidth: 140, align: 'center', sortable: false, tooltip: false, filterable: false },
  // 结构与工艺参数列（默认隐藏，可在列筛选中开启）
  { visible: false, label: '取件方式', prop: 'part_removal_action', minWidth: 110, align: 'center', sortable: false, tooltip: false, filterable: false, formatLabel: enumFormatter(partRemovalActionOptions) },
  { visible: false, label: '开模行程[mm]', prop: 'recommended_opening_stroke', minWidth: 130, align: 'center', sortable: false, tooltip: false, filterable: false },
  { visible: false, label: '流道分离距离[mm]', prop: 'runner_separation_distance', minWidth: 150, align: 'center', sortable: false, tooltip: false, filterable: false },
  { visible: false, label: '吊装类型', prop: 'handling_type', minWidth: 110, align: 'center', sortable: false, tooltip: false, filterable: false, formatLabel: enumFormatter(liftingTypeOptions) },
  // 尺寸列（默认隐藏）
  { visible: false, label: '模具长度[mm]', prop: 'mold_length', minWidth: 120, align: 'center', sortable: true, tooltip: false, filterable: false },
  { visible: false, label: '模具宽度[mm]', prop: 'mold_width', minWidth: 120, align: 'center', sortable: true, tooltip: false, filterable: false },
  { visible: false, label: '模具厚度[mm]', prop: 'mold_thickness', minWidth: 120, align: 'center', sortable: true, tooltip: false, filterable: false },
  { visible: false, label: '模具重量[kg]', prop: 'mold_weight', minWidth: 120, align: 'center', sortable: true, tooltip: false, filterable: false },
  { visible: true, label: '创建日期', prop: 'created_at', minWidth: 170, align: 'center', sortable: true, tooltip: true, filterable: false },
])

// 编辑/新建走路由跳转（/mold/new 与 /mold/:id/edit），不用抽屉

// 数据加载

async function fetchList() {
  list_loading.value = true
  try {
    const res: any = await moldMethod.get({
      page_no: query.page_no,
      page_size: query.page_size,
      mold_no: query.mold_no || undefined,
      mold_name: query.mold_name || undefined,
      category: query.category,
      structure: query.structure,
      cavity_layout: query.cavity_layout || undefined,
      manufacturing_method: query.manufacturing_method || undefined,
    } as any)
    if (res.status === 0) {
      list_data.value = res.data
    } else {
      ElMessage.error(res.msg || '查询失败')
    }
  } catch {
    // 拦截器已统一 toast
  } finally {
    list_loading.value = false
  }
}

function onSearch() {
  query.page_no = 1
  fetchList()
}

function onReset() {
  query.page_no = 1
  fetchList()
}

// 操作

function goCreate() {
  router.push('/mold/new')
}

function goEdit(row: any) {
  router.push(`/mold/${row.id}/edit`)
}

/** 导出单个模具详情（与导入模板同构，可改后回导） */
async function exportMold(row: any) {
  await exportMoldExcel(row.id, row.mold_no)
}

/** 批量导出：选中则导出选中的，未选中则导出全部（一张宽表，可改后回导） */
async function exportMoldsBatch() {
  const ids = selected_rows.value.map((r) => r.id)
  const ok = await exportMoldsBatchExcel(ids.length > 0 ? ids : undefined)
  if (ok) {
    ElMessage.success(ids.length > 0 ? `已导出 ${ids.length} 套模具` : '已导出全部模具')
  }
}

async function deleteMold(row: any) {
  try {
    await ElMessageBox.confirm(
      `确认删除以下模具信息？\n${row.mold_no}`,
      '删除模具',
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    const res: any = await moldMethod.delete(row.id)
    if (res.status === 0) {
      ElMessage.success('删除成功')
      fetchList()
    } else {
      ElMessage.error(res.msg || '删除失败')
    }
  } catch {
    // 拦截器已统一 toast
  }
}

async function batchDelete() {
  const ids = selected_rows.value.map((r) => r.id)
  if (ids.length === 0) return
  try {
    await ElMessageBox.confirm(
      `确定删除选中的 ${ids.length} 个模具吗？此操作不可恢复！`,
      '批量删除确认',
      { type: 'error' }
    )
  } catch {
    return
  }
  try {
    const res: any = await moldMethod.batchDelete({ ids })
    if (res.status === 0) {
      ElMessage.success(`成功删除 ${ids.length} 个模具`)
      selected_rows.value = []
      fetchList()
    } else {
      ElMessage.error(res.msg || '批量删除失败')
    }
  } catch {
    // 拦截器已统一 toast
  }
}

// 生命周期

onMounted(() => {
  fetchList()
})
</script>

<style scoped lang="scss">
</style>