<!-- VersionTimeline - 工艺档案版本时间轴：condition 内的版本序列 + 建档血缘 -->
<template>
  <el-card class="version-timeline" shadow="never" style="margin-top: 16px">
    <template #header>
      <div class="version-timeline__header">
        <AppIcon icon="mdi:history" class="version-timeline__icon" />
        <span class="custom-form__title">版本时间轴</span>
        <span class="version-timeline__summary">{{ active_summary }}</span>
      </div>
    </template>

    <!-- 建档血缘：来源档案 + 来源版本 -->
    <div class="version-timeline__lineage">
      <AppIcon icon="mdi:source-branch" class="version-timeline__lineage-icon" />
      <template v-if="!lineage">
        <span class="version-timeline__lineage-label">来源</span>
        <span class="version-timeline__lineage-text">手工新建（无外部源头）</span>
      </template>
      <template v-else-if="lineage.is_deleted">
        <span class="version-timeline__lineage-label">来源</span>
        <el-tag type="info" size="small">来源已删除</el-tag>
        <span class="version-timeline__lineage-text">
          {{ lineage.parameter_no || `参数 #${lineage.parameter_id}` }}
        </span>
      </template>
      <template v-else>
        <span class="version-timeline__lineage-label">来源</span>
        <span class="version-timeline__lineage-text">
          {{ lineage.condition_no || `档案 #${lineage.condition_id}` }}
        </span>
        <span class="version-timeline__lineage-sep">·</span>
        <span class="version-timeline__lineage-text">
          {{ lineage.parameter_no || `参数 #${lineage.parameter_id}` }}
        </span>
        <el-tag size="small" type="info" effect="plain">
          {{ paramSourceLabel(lineage.param_source) }}
        </el-tag>
      </template>
    </div>

    <el-timeline v-if="ordered_versions.length">
      <el-timeline-item
        v-for="item in display_versions"
        :key="item.id"
        :timestamp="item.created_at"
        placement="top"
        :type="item.id === activeParameterId ? 'primary' : undefined"
      >
        <div class="version-item">
          <div class="version-item__head">
            <span class="version-item__title">第 {{ version_no(item) }} 版</span>
            <el-tag
              v-if="item.id === activeParameterId"
              type="primary"
              size="small"
              effect="dark"
            >
              当前使用
            </el-tag>
            <el-tag size="small" effect="plain">
              {{ paramSourceLabel(item.param_source) }}
            </el-tag>
            <span class="version-item__no">{{ item.parameter_no || '-' }}</span>
          </div>

          <div v-if="item.change_note" class="version-item__note">
            {{ item.change_note }}
          </div>

          <div v-if="changed_of(item).length" class="version-item__diff">
            <span
              v-for="row in changed_of(item).slice(0, 6)"
              :key="row.label"
              class="version-item__diff-item"
            >
              {{ row.label }} {{ row.old }} → {{ row.new }}
            </span>
            <span v-if="changed_of(item).length > 6" class="version-item__diff-item">
              … 等 {{ changed_of(item).length }} 项
            </span>
          </div>

          <div class="version-item__actions">
            <el-button type="text" @click="openView(item)">
              <AppIcon icon="mdi:eye-outline" style="margin-right: 4px; font-size: 14px;" />
              查看
            </el-button>
            <el-button type="text" @click="emit('adjust', item)">
              <AppIcon icon="mdi:source-fork" style="margin-right: 4px; font-size: 14px;" />
              基于此版调整
            </el-button>
            <el-button type="text" @click="emit('derive', item)">
              <AppIcon icon="mdi:file-plus-outline" style="margin-right: 4px; font-size: 14px;" />
              另建工艺档案
            </el-button>
          </div>
        </div>
      </el-timeline-item>
    </el-timeline>
    <el-empty v-else description="暂无版本记录" :image-size="80" />

    <!-- 历史版本查看：只读展示该版参数 -->
    <el-drawer
      v-model="view_visible"
      :title="view_title"
      direction="rtl"
      size="90%"
      append-to-body
      destroy-on-close
    >
      <el-alert v-if="view_item" type="info" :closable="false" show-icon style="margin-bottom: 12px">
        {{ view_meta }}
      </el-alert>
      <LibraryParameterForm
        v-if="view_setting_process"
        :setting-process="view_setting_process"
        :machine-info="machineInfo ?? {}"
        :readonly="true"
      />
    </el-drawer>
  </el-card>
</template>

<script setup lang="ts">
/** VersionTimeline 工艺档案版本时间轴
 *  - 版本序：后端按 seq_idx 升序返回，seq_idx 为空时回落 id 升序
 *  - 历史版本只读：可查看、可基于它追加新版本，但不可就地修改（后端护栏兜底） */
import { ref, computed } from 'vue'
import { paramSourceLabel } from '@/views/process/shared/process-const'
import { parameterFromFlat } from '@/views/process/optimization/components/parameterTransform'
import LibraryParameterForm from './LibraryParameterForm.vue'

const props = defineProps<{
  /** 版本列表（flat parameter dict） */
  parameters: any[]
  /** 当前使用版 ID（后端 active_parameter_id） */
  activeParameterId?: number | null
  /** 建档血缘（后端 lineage，可能为 null） */
  lineage?: any
  /** 机台信息（决定参数单位显示） */
  machineInfo?: any
}>()

const emit = defineEmits<{
  /** 请求基于某一版追加新版本 */
  (e: 'adjust', base: any): void
  /** 请求以某一版为建档血缘源另建工艺档案 */
  (e: 'derive', base: any): void
}>()

// 版本序：seq_idx 升序（空值排末尾），同值按 id 升序
const ordered_versions = computed(() => {
  const list = [...(props.parameters ?? [])]
  list.sort((a: any, b: any) => {
    const sa = a.seq_idx ?? Number.MAX_SAFE_INTEGER
    const sb = b.seq_idx ?? Number.MAX_SAFE_INTEGER
    if (sa !== sb) return sa - sb
    return (a.id ?? 0) - (b.id ?? 0)
  })
  return list
})

/** 展示顺序：最新在上（时间轴倒序阅读） */
const display_versions = computed(() => [...ordered_versions.value].reverse())

/** 版本号：优先 seq_idx，缺失时按序位兜底 */
function version_no(item: any): number {
  const idx = ordered_versions.value.findIndex((v: any) => v.id === item.id)
  return item.seq_idx ?? idx + 1
}

/** 顶部元信息：当前使用第几版 · 共几版 */
const active_summary = computed(() => {
  const total = ordered_versions.value.length
  if (!total) return '暂无版本'
  const active = ordered_versions.value.find((v: any) => v.id === props.activeParameterId)
  if (!active) return `共 ${total} 版 · 当前使用版指针缺失`
  return `当前使用：第 ${version_no(active)} 版 · 共 ${total} 版`
})

// 变更摘要：客户端按相邻版本的关键字段做数值对比（后端只在追加时返回一次 diff，不落库）

/** 参与摘要对比的字段（flat 名 → 中文标签）：各段首段 + 关键标量 */
const DIFF_FIELDS: Array<[string, string]> = [
  ['inj_pres_1', '注射一段压力'],
  ['inj_spd_1', '注射一段速度'],
  ['inj_pos_1', '注射一段位置'],
  ['inj_t', '注射时间'],
  ['inj_dly_t', '注射延时'],
  ['cool_t', '冷却时间'],
  ['vps_mode', 'VP切换方式'],
  ['vps_pos', 'VP切换位置'],
  ['vps_t', 'VP切换时间'],
  ['vps_pres', 'VP切换压力'],
  ['vps_spd', 'VP切换速度'],
  ['hold_pres_1', '保压一段压力'],
  ['hold_spd_1', '保压一段速度'],
  ['hold_t_1', '保压一段时间'],
  ['met_pres_1', '熔胶一段压力'],
  ['met_rot_spd_1', '熔胶一段转速'],
  ['met_back_pres_1', '熔胶一段背压'],
  ['met_pos_1', '熔胶一段位置'],
  ['met_lim_t', '储料延迟'],
  ['met_end_pos', '终止位置'],
  ['noz_temp', '喷嘴温度'],
  ['brl_temp_1', '料筒一段温度'],
]

/** 某版本相对上一版的变更摘要 */
function changed_of(item: any): Array<{ label: string; old: any; new: any }> {
  const idx = ordered_versions.value.findIndex((v: any) => v.id === item.id)
  if (idx <= 0) return []
  const current = ordered_versions.value[idx]
  const previous = ordered_versions.value[idx - 1]
  const out: Array<{ label: string; old: any; new: any }> = []
  for (const [field, label] of DIFF_FIELDS) {
    const oldValue = previous[field]
    const newValue = current[field]
    if (oldValue === newValue) continue
    if (oldValue == null && newValue == null) continue
    out.push({ label, old: oldValue ?? '—', new: newValue ?? '—' })
  }
  return out
}

// 历史版本查看

const view_visible = ref(false)
const view_setting_process = ref<any>(null)
const view_version_no = ref<number>(1)
const view_item = ref<any>(null)
const view_title = computed(() =>
  view_setting_process.value ? `第 ${view_version_no.value} 版参数（只读）` : '版本参数',
)

/** 查看抽屉的版本元信息：来源 · 创建时间 · 调整说明 */
const view_meta = computed(() => {
  const item = view_item.value
  if (!item) return ''
  const meta = [paramSourceLabel(item.param_source), item.created_at].filter(Boolean).join(' · ')
  return item.change_note ? `${meta}。调整说明：${item.change_note}` : meta
})

function openView(item: any) {
  view_version_no.value = version_no(item)
  view_item.value = item
  view_setting_process.value = parameterFromFlat(item)
  view_visible.value = true
}
</script>

<style scoped lang="scss">
.version-timeline {
  &__header {
    display: flex;
    align-items: center;
    gap: 8px;
    min-height: 32px;
  }

  &__icon {
    width: 18px;
    height: 18px;
    color: #606266;
  }

  &__summary {
    margin-left: auto;
    font-size: 13px;
    color: #909399;
  }

  &__lineage {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    padding: 8px 12px;
    margin-bottom: 12px;
    font-size: 13px;
    color: #606266;
    background-color: var(--el-fill-color-light, #f5f7fa);
    border-radius: 4px;
  }

  &__lineage-icon {
    width: 15px;
    height: 15px;
    color: #909399;
  }

  &__lineage-label {
    color: #909399;
  }

  &__lineage-text {
    color: #303133;
  }

  &__lineage-sep {
    color: #c0c4cc;
  }
}

.version-item {
  &__head {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
  }

  &__title {
    font-size: 14px;
    font-weight: 600;
    color: #303133;
  }

  &__no {
    font-size: 12px;
    color: #909399;
  }

  &__note {
    margin-top: 6px;
    font-size: 13px;
    color: #606266;
  }

  &__diff {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 6px;
  }

  &__diff-item {
    padding: 1px 8px;
    font-size: 12px;
    color: #67c23a;
    background-color: var(--el-color-success-light-9, #f0f9eb);
    border-radius: 10px;
  }

  &__actions {
    margin-top: 4px;
  }
}
</style>
