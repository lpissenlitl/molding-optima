<!-- LibraryForm.vue - 工艺档案表单（new / edit / detail 三模式共用） -->
<template>
  <div class="process-condition-form">
    <div v-if="!loaded" v-loading="true" class="loading-placeholder" />

    <template v-else>
      <!-- 工艺条件卡：编辑/详情模式默认折叠 -->
      <ProcessCondition
        ref="conditionRef"
        :process-condition="form.condition"
        :mode="mode === 'detail' ? 'view' : mode"
        :default-expanded="mode === 'new'"
      />

      <!-- 工艺参数卡：视觉对齐 OptimizationCreate 的“工作台”风格 -->
      <el-card
        v-if="form.parameter.setting_process"
        class="parameter-card"
        shadow="never"
        style="margin-top: 16px"
      >
        <template #header>
          <div class="parameter-card__header">
            <AppIcon icon="mdi:cog-outline" class="parameter-card__header-icon" />
            <span class="custom-form__title">工艺参数</span>
            <span v-if="mode === 'edit'" class="parameter-card__hint">
              保存将修改当前使用版（第 {{ active_version_no }} 版）
            </span>
            <div v-if="mode !== 'new' && active_version" class="parameter-card__actions">
              <el-button
                type="primary"
                plain
                size="small"
                @click="openAppend(active_version)"
              >
                <AppIcon icon="mdi:source-fork" style="margin-right: 4px; font-size: 14px;" />
                基于此版本调整
              </el-button>
              <el-button size="small" @click="goDerive(active_version)">
                <AppIcon icon="mdi:file-plus-outline" style="margin-right: 4px; font-size: 14px;" />
                另建工艺档案
              </el-button>
            </div>
          </div>
        </template>
        <LibraryParameterForm
          ref="parameterRef"
          :setting-process="form.parameter.setting_process"
          :machine-info="form.condition.machine_info ?? {}"
          :readonly="mode === 'detail'"
        />
      </el-card>

      <!-- 另建工艺档案：提示建档血缘来源 -->
      <el-alert
        v-if="derivation_hint"
        type="info"
        :closable="false"
        show-icon
        style="margin-top: 16px"
      >
        {{ derivation_hint }}
      </el-alert>

      <!-- 详情模式：版本时间轴（历史版本只读 + 基于此版调整入口） -->
      <VersionTimeline
        v-if="mode === 'detail'"
        :parameters="version_list"
        :active-parameter-id="active_parameter_id"
        :lineage="lineage"
        :machine-info="form.condition.machine_info"
        @adjust="openAppend"
        @derive="goDerive"
      />

      <!-- 基于此版本调整：追加新版本（基准版保留为只读历史版） -->
      <VersionAppendDrawer
        v-model="append_visible"
        :condition-id="condition_id"
        :base-parameter="append_base"
        :machine-info="form.condition.machine_info"
        @success="onAppendSuccess"
      />
    </template>

    <!-- 底部操作（全局 .form-actions）：详情态只提供「返回」 -->
    <div v-if="loaded" class="form-actions">
      <!-- 详情态：只读展示，无保存动作，只给返回 -->
      <el-button v-if="mode === 'detail'" @click="goBack">
        <AppIcon icon="mdi:arrow-left" style="margin-right: 4px; font-size: 14px;" />
        返回
      </el-button>
      <template v-else>
        <el-button @click="goBack">
          <AppIcon icon="mdi:close" style="margin-right: 4px; font-size: 14px;" />
          取消
        </el-button>
        <el-button v-if="mode === 'new'" @click="resetForm">
          <AppIcon icon="mdi:refresh" style="margin-right: 4px; font-size: 14px;" />
          重置
        </el-button>
        <el-button
          type="primary"
          :loading="save_loading"
          @click="onSubmit"
        >
          <AppIcon icon="mdi:content-save-outline" style="margin-right: 4px; font-size: 14px;" />
          {{ mode === 'new' ? '保存' : '更新' }}
        </el-button>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
// 工艺条件和工艺参数解耦：独立校验、独立 ref
import { ref, reactive, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ProcessCondition from '@/views/process/shared/ProcessCondition.vue'
import LibraryParameterForm from '../components/LibraryParameterForm.vue'
import { injectionProcessForm, settingProcessForm } from '@/constants/process-const'
import { processRecordMethod, processRecordParameterList, processConditionDetail } from '@/api'
import { parameterFromFlat } from '@/views/process/optimization/components/parameterTransform'
import VersionTimeline from '../components/VersionTimeline.vue'
import VersionAppendDrawer from '../components/VersionAppendDrawer.vue'

// 路由

const route = useRoute()
const router = useRouter()

/** mode 派生（由 route 决定） */
const mode = computed<'new' | 'edit' | 'detail'>(() => {
  if (route.name === 'process-library-detail') return 'detail'
  if (route.params?.id) return 'edit'
  return 'new'
})

// 状态

const form = reactive<{
  condition: any
  parameter: any
}>(structuredClone(injectionProcessForm))

const loaded = ref(false)
const save_loading = ref(false)

// 版本数据（detail / edit 模式）：版本列表 + 当前使用版指针 + 建档血缘
const version_list = ref<any[]>([])
const active_parameter_id = ref<number | null>(null)
const lineage = ref<any>(null)
const append_visible = ref(false)
const append_base = ref<any>(null)
const derivation_hint = ref('')

const conditionRef = ref<InstanceType<typeof ProcessCondition> | null>(null)
const parameterRef = ref<InstanceType<typeof LibraryParameterForm> | null>(null)

// 派生

/** 档案 ID（condition_id） */
const condition_id = computed(() => Number(route.params.id) || 0)

/** 另建工艺档案的源：源档案 ID + 源版本 ID（来自路由 query） */
const derivation_source = computed(() => ({
  condition_id: Number(route.query.source_condition_id) || 0,
  parameter_id: Number(route.query.source_parameter_id) || 0,
}))

/** 当前使用版（flat 版本对象） */
const active_version = computed(
  () => version_list.value.find((v: any) => v.id === active_parameter_id.value) ?? null,
)

/** 当前使用版序号（seq_idx 优先，缺失时按序位兜底） */
const active_version_no = computed(() => {
  const idx = version_list.value.findIndex((v: any) => v.id === active_parameter_id.value)
  return active_version.value?.seq_idx ?? (idx >= 0 ? idx + 1 : 1)
})

// 数据加载

async function loadForm() {
  loaded.value = false
  try {
    if (mode.value === 'new') {
      Object.assign(form, structuredClone(injectionProcessForm))
      await loadDerivationSource()
    } else {
      const id = Number(route.params.id)
      if (!id) {
        ElMessage.error('无效的工艺 ID')
        goBack()
        return
      }
      const res: any = await processRecordMethod.getDetail(id)
      if (res?.status === 0 && res.data) {
        const { condition, parameter } = res.data
        // condition 字段深合并（保留 form 初始字段）
        // *_info.id 是 id 的唯一来源（嵌套结构，校验规则走 prop="*_info.id"）
        form.condition = { ...form.condition, ...(condition ?? {}) }
        form.parameter = {
          ...form.parameter,
          ...(parameter ?? {}),
          setting_process: parameter?.setting_process ?? structuredClone(settingProcessForm),
        }
      } else {
        ElMessage.error(res?.msg || '加载失败')
        goBack()
        return
      }
      await loadVersions(id)
    }
  } catch {
    // 拦截器已统一 toast + console
    goBack()
    return
  } finally {
    loaded.value = true
  }
}

function resetForm() {
  if (mode.value === 'new') {
    Object.assign(form, structuredClone(injectionProcessForm))
  }
}

/** 加载版本列表：版本时间轴数据 + 当前使用版指针 + 建档血缘 */
async function loadVersions(id: number) {
  try {
    const res: any = await processRecordParameterList(id)
    if (res?.status === 0) {
      version_list.value = res.data?.parameters ?? []
      active_parameter_id.value = res.data?.active_parameter_id ?? null
      lineage.value = res.data?.lineage ?? null
    }
  } catch {
    // 拦截器已统一 toast：版本列表缺失不阻断详情展示
  }
}

/** 另建工艺档案：预填源档案的工艺条件与源版本参数（建档血缘 = 源版本） */
async function loadDerivationSource() {
  const source_condition_id = derivation_source.value.condition_id
  const source_parameter_id = derivation_source.value.parameter_id
  if (!source_condition_id || !source_parameter_id) return
  try {
    const detail_res: any = await processConditionDetail(source_condition_id)
    const list_res: any = await processRecordParameterList(source_condition_id)
    const detail = detail_res?.data?.condition ?? detail_res?.data ?? {}
    form.condition = {
      ...form.condition,
      mold_info: detail.mold_info ?? form.condition.mold_info,
      shot_index: detail.shot_index ?? form.condition.shot_index,
      machine_info: detail.machine_info ?? form.condition.machine_info,
      injection_index: detail.injection_index ?? form.condition.injection_index,
      polymer_info: detail.polymer_info ?? form.condition.polymer_info,
    }
    const source = (list_res?.data?.parameters ?? []).find(
      (p: any) => p.id === source_parameter_id,
    )
    if (source) {
      form.parameter.setting_process = parameterFromFlat(source)
    }
    derivation_hint.value = `基于档案 ${detail.condition_no || `#${source_condition_id}`} 的第 ${source?.seq_idx ?? 1} 版另建工艺档案，新档继承自该源版本。`
  } catch {
    // 拦截器已统一 toast：预填失败时按普通新建处理
  }
}

// 提交

async function onSubmit() {
  // 校验工艺条件 5 项必填外键：模具 / 工艺射次 / 注塑机 / 射台 / 材料
  // 这 5 项选中即可，不用填完各基础表的所有字段——各基础表的字段由基础模块自己负责
  const condValid = await conditionRef.value?.checkFormDataValid()
  if (!condValid) {
    return
  }

  // 2. 构造后端 payload
  const payload = buildPayload()

  save_loading.value = true
  try {
    if (mode.value === 'new') {
      const res: any = await processRecordMethod.add(payload)
      if (res?.status === 0) {
        ElMessage.success('工艺保存成功')
        // 跳转到列表：list 看到刚刚创建的记录
        goBack()
      } else {
        ElMessage.error(res?.msg || '保存失败')
      }
    } else if (mode.value === 'edit') {
      const id = Number(route.params.id)
      const res: any = await processRecordMethod.edit(payload, id)
      if (res?.status === 0) {
        ElMessage.success('工艺更新成功')
        // 跳转到列表：list 看到刚刚更新的记录
        goBack()
      } else {
        ElMessage.error(res?.msg || '更新失败')
      }
    }
  } catch {
    // 拦截器已统一 toast + console
  } finally {
    save_loading.value = false
  }
}

// 仅回传后端可识别的字段；condition.*_info 是前端缓存不需要回传
// （业务身份锁字段 mold_id/machine_id/polymer_id 等发到后端后由 service.update_condition 处理；
//  process_context 由后端管理，前端不构造空 dict）
function buildPayload() {
  const deriving = mode.value === 'new' && derivation_source.value.parameter_id > 0
  return {
    condition: {
      status: form.condition.status || 'active',
      // 另建档案的起源固定为「基于现有档案派生」，其余按用户选择
      origin_type: deriving
        ? 'archive_derivation'
        : form.condition.origin_type || 'manual_creation',
      mold_id: form.condition.mold_info?.id ?? null,
      shot_index: Number(form.condition.shot_index ?? 0),
      injection_machine_id: form.condition.machine_info?.id ?? null,
      injection_index: Number(form.condition.injection_index ?? 0),
      polymer_id: form.condition.polymer_info?.id ?? null,
    },
    // 后端 service 调 _frontend_to_condition_dict 转平铺 130+ 字段
    parameter: {
      // 编辑态带上目标版本 ID：后端据此校验「只能就地改当前使用版」
      ...(mode.value === 'edit' && active_parameter_id.value
        ? { parameter_id: active_parameter_id.value }
        : {}),
      setting_process: form.parameter.setting_process,
    },
    // 另建工艺档案：把源版本作为建档血缘
    ...(deriving ? { parent_parameter_id: derivation_source.value.parameter_id } : {}),
  }
}

/** 另建工艺档案：以指定版本为建档血缘源，跳新建页预填 */
async function goDerive(base: any) {
  if (!base?.id) {
    ElMessage.warning('未找到源版本')
    return
  }
  // 编辑态的源取已保存的当前使用版：未保存的表单修改不进入新档
  if (mode.value === 'edit') {
    try {
      await ElMessageBox.confirm(
        `将以已保存的当前使用版（第 ${active_version_no.value} 版）为来源另建工艺档案，当前未保存的修改不会带入。是否继续？`,
        '另建工艺档案',
        { type: 'info' },
      )
    } catch {
      return
    }
  }
  router.push({
    path: '/process/library/new',
    query: {
      source_condition_id: String(condition_id.value),
      source_parameter_id: String(base.id),
    },
  })
}

/** 打开「基于此版本调整」弹窗 */
function openAppend(base: any) {
  if (!base?.id) {
    ElMessage.warning('未找到基准版本')
    return
  }
  append_base.value = base
  append_visible.value = true
}

/** 新版本生成成功：重新加载档案（当前使用版已切换） */
async function onAppendSuccess() {
  if (mode.value === 'new') return
  await loadForm()
}

// 导航

function goBack() {
  router.push('/process/library')
}

// 生命周期

onMounted(() => {
  loadForm()
})
</script>

<style lang="scss" scoped>
// 容器遵守全局表单规范（padding 由 .process-condition-form 决定）
// 不要在本文件加 display: flex / gap / 自定义背景色
.process-condition-form {
  padding: 16px 16px 96px;
  box-sizing: border-box;
}

// 工艺参数卡 header：视觉对齐 OptimizationCreate
.parameter-card__header {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  padding: 4px 0;

  &-icon {
    width: 18px;
    height: 18px;
    flex-shrink: 0;
    color: #606266;
  }

  &-hint {
    font-size: 12px;
    color: #909399;
  }

  &__actions {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-left: auto;
  }
}
</style>
