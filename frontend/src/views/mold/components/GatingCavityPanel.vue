<!-- GatingCavityPanel - 单个 Cavity 的折叠面板（被 GatingSystemForm 引用）：单文件封装 1 个 Cavity + 1:N Gates，props.cavity 直接双向绑定，字段数组由 GatingSystemForm 传入，Gate 折叠状态用本地 ref（不放数据对象上，避免被序列化到后端），删除 Cavity 通过 emit('remove') 通知父级（父级要同步 activeCavityMap） -->

<template>
  <!-- cavity 块：边框 + 浅背景色与其他 cavity 块视觉分隔，标题行为产品 #N + 条件显示的删除按钮；单 cavity 时只一块保持简洁，多 cavity 时平铺便于横向对比 -->

  <div class="cavity-block">
    <div class="cavity-block__header">
      <span class="cavity-block__title">
        <AppIcon icon="mdi:cube-outline" />
        #{{ Number(cavityIndex) + 1 }}
        <!-- 产品名称：有值时正常显示，未填写时显示灰色"未命名"占位 —— 多 cavity 场景下最关键的区分信息（家族模具的多个产品），单 cavity 场景也展示让用户看到自己填了啥 -->

        <span
          :class="[
            'cavity-block__name',
            { 'is-placeholder': !cavity.product_name }
          ]"
        >
          {{ cavity.product_name || '未命名' }}
        </span>
        <span class="cavity-block__meta">
          · {{ cavity.cavity_count_per_shot ?? '?' }} 腔
        </span>
      </span>
      <!-- 删除按钮：仅 showRemove=true 时显示（父组件控制） -->
      <el-popconfirm
        v-if="showRemove"
        title="确定删除此产品及其所有浇口？"
        @confirm="emit('remove')"
      >
        <template #reference>
          <el-button text type="danger" size="small">
            <AppIcon icon="mdi:trash-can-outline" style="margin-right: 4px;" />
            删除产品
          </el-button>
        </template>
      </el-popconfirm>
    </div>

    <!-- Cavity 字段 -->
    <el-row :gutter="24">
      <el-col
        v-for="(item, iIdx) in cavityItems"
        :key="`cav_field_${iIdx}`"
        :span="item.span || 6"
      >
        <FormFieldRenderer :item="item" :model="cavity" label-width="120px" />
      </el-col>
    </el-row>

    <!-- ============ Gate 列表（平铺）============ -->
    <div class="gate-list">
      <div
        v-for="(gate, gIdx) in cavity.gates"
        :key="`gate_${gIdx}`"
        class="gate-block"
      >
        <!-- Gate 标题行：编号 + 形状图标 + 形状文字 + 右上角删除，几何图标按形状区分（替代 el-tag 以降低视觉权重），未选形状时图标和文字都用 is-placeholder 灰斜体 -->

        <div class="gate-block__header">
          <span class="gate-block__title">
            <AppIcon
              :icon="shapeIcon(gate.gate_shape)"
              :class="{ 'is-placeholder': !gate.gate_shape }"
            />
            浇口 #{{ Number(gIdx) + 1 }}
            <span
              :class="['gate-block__shape', { 'is-placeholder': !gate.gate_shape }]"
            >
              {{ shapeLabel(gate) || '未选择形状' }}
            </span>
          </span>
          <!-- 删除按钮：gate > 1 才显示（最少保留一个浇口） -->
          <el-popconfirm
            v-if="showGateRemove"
            title="确定删除此浇口？"
            @confirm="removeGate(Number(gIdx))"
          >
            <template #reference>
              <el-button text type="danger" size="small">
                <AppIcon icon="mdi:trash-can-outline" style="margin-right: 4px;" />
                删除浇口
              </el-button>
            </template>
          </el-popconfirm>
        </div>

        <!-- Gate 基础字段（4 个字段：浇口类型/形状/数量/位置）============ -->
        <el-row :gutter="24">
          <el-col
            v-for="(item, iIdx) in gateBaseItems"
            :key="`gate_base_${gIdx}_${iIdx}`"
            :span="item.span || 6"
          >
            <FormFieldRenderer :item="item" :model="gate" label-width="110px" />
          </el-col>
        </el-row>

        <!-- Gate 尺寸字段（按 gate_shape 条件显示）============ -->
        <template v-if="shapeCode(gate) === 'rectangular'">
          <div class="gate-block__subsection">
            <el-row :gutter="24">
              <el-col
                v-for="(item, iIdx) in gateRectItems"
                :key="`gate_rect_${gIdx}_${iIdx}`"
                :span="item.span || 6"
              >
                <FormFieldRenderer :item="item" :model="gate" label-width="110px" />
              </el-col>
            </el-row>
          </div>
        </template>

        <template v-else-if="shapeCode(gate) === 'trapezoid'">
          <div class="gate-block__subsection">
            <el-row :gutter="24">
              <el-col
                v-for="(item, iIdx) in gateTrapezoidItems"
                :key="`gate_trapezoid_${gIdx}_${iIdx}`"
                :span="item.span || 6"
              >
                <FormFieldRenderer :item="item" :model="gate" label-width="110px" />
              </el-col>
            </el-row>
          </div>
        </template>

        <template v-else-if="shapeCode(gate) === 'circular'">
          <div class="gate-block__subsection">
            <el-row :gutter="24">
              <el-col
                v-for="(item, iIdx) in gateCircleItems"
                :key="`gate_circle_${gIdx}_${iIdx}`"
                :span="item.span || 6"
              >
                <FormFieldRenderer :item="item" :model="gate" label-width="110px" />
              </el-col>
            </el-row>
          </div>
        </template>

        <template v-else-if="shapeCode(gate) === 'annular'">
          <div class="gate-block__subsection">
            <el-row :gutter="24">
              <el-col
                v-for="(item, iIdx) in gateAnnulusItems"
                :key="`gate_annulus_${gIdx}_${iIdx}`"
                :span="item.span || 6"
              >
                <FormFieldRenderer :item="item" :model="gate" label-width="110px" />
              </el-col>
            </el-row>
          </div>
        </template>
      </div>
    </div>

    <!-- 添加 Gate -->
    <div class="add-button-wrapper">
      <el-button text type="primary" size="small" @click="addGate">
        <AppIcon icon="mdi:plus" style="margin-right: 4px;" />
        添加浇口
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
/** props 数据双向绑定：props.cavity 即 gatingSystem.cavities[cIdx] 的 reactive 引用，gates 是 cavity.gates 数组，通过 push / splice 增删，子组件不建本地 ref 镜像，保持单向数据流 */

import { computed } from 'vue'
import { ElMessage } from 'element-plus'
import type { FormItem } from '@/utils/form-types'
import { gateForm, gateShapeOptions, normalizeEnumValue } from '@/constants/mold-const'
import { getOptionLabel } from '@/utils/array-utils'
import FormFieldRenderer from './FormFieldRenderer.vue'

const props = defineProps<{
  cavity: Record<string, any>
  cavityItems: FormItem[]
  gateBaseItems: FormItem[]
  gateRectItems: FormItem[]
  gateCircleItems: FormItem[]
  gateAnnulusItems: FormItem[]
  gateTrapezoidItems: FormItem[]
  /** 是否显示"删除产品"按钮：多 cavity 时（父组件传入 gatingSystem.cavities.length > 1）为 true，单 cavity 时为 false（默认）；用户明确要求"删除按钮条件出现"，不做自动判断以外的逻辑 */

  showRemove?: boolean
  /** Cavity 索引（用于标题显示"产品 #N"） */
  cavityIndex?: number
}>()

const emit = defineEmits<{
  remove: []
}>()

/** Cavity 索引：父组件未传入时兜底为 0，用于标题显示"产品 #N" */

const cavityIndex = computed(() => props.cavityIndex ?? 0)

/** 是否显示"删除浇口"按钮：gate > 1 时为 true（多浇口才显示删除），gate == 1 时为 false（必须保留至少一个浇口，gate 是 cavity 的强制依赖）；子组件内部计算（与 cavity 删除不同：cavity 删除要 emit 通知父级，gate 删除内部 splice） */

const showGateRemove = computed(() => props.cavity.gates.length > 1)

/** 添加浇口（gate 是 cavity 的强制依赖，可无限添加） */
function addGate() {
  props.cavity.gates.push(structuredClone(gateForm))
  ElMessage.success('已添加浇口')
}

/** 删除浇口：守卫 gate <= 1 时拒绝删除（最少保留一个浇口），守卫由 showGateRemove computed 在 UI 层面控制（按钮不出现），这里再加一道保险防止 v-if 误判 */

function removeGate(gIdx: number) {
  if (props.cavity.gates.length <= 1) {
    ElMessage.warning('至少保留一个浇口')
    return
  }
  props.cavity.gates.splice(gIdx, 1)
  ElMessage.success('已删除浇口')
}

/** Gate 形状 → Material Design Icon */
function shapeIcon(shape?: string): string {
  switch (normalizeEnumValue('gate_shape', shape, gateShapeOptions)) {
    case 'rectangular': return 'mdi:rectangle-outline'
    case 'trapezoid': return 'mdi:triangle-outline'
    case 'circular': return 'mdi:circle-outline'
    case 'annular': return 'mdi:ring'
    default: return 'mdi:circle-medium'
  }
}

/** 浇口形状规范化：后端存 const 的 code，历史数据可能存中文标签 */
function shapeCode(gate: Record<string, any>): string {
  return normalizeEnumValue('gate_shape', gate.gate_shape, gateShapeOptions)
}

/** 浇口形状中文标签（未选择时返回空串） */
function shapeLabel(gate: Record<string, any>): string {
  const code = shapeCode(gate)
  return code ? getOptionLabel(code, gateShapeOptions) : ''
}
</script>

<style scoped lang="scss">
/* cavity 块样式：边框 + 浅背景色，与其他 cavity 块视觉分隔 */
.cavity-block {
  border: 1px solid var(--color-border-light, #e4e7ed);
  border-radius: 6px;
  padding: 16px;
  background-color: var(--color-bg-overlay, #f5f7fa);

  &__header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 12px;
  }

  &__title {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 14px;
    font-weight: 600;
    color: var(--el-text-color-primary, #303133);
  }

  /* 产品名称：主信息，字重中等 */
  &__name {
    font-size: 14px;
    font-weight: 500;
    color: var(--el-text-color-primary, #303133);
    margin-left: 4px;

    &.is-placeholder {
      color: var(--el-text-color-placeholder, #c0c4cc);
      font-weight: 400;
      font-style: italic;
    }
  }

  /* meta 信息（如"· 4 腔"）：次要颜色、正常字重 */
  &__meta {
    font-size: 13px;
    font-weight: 400;
    color: var(--el-text-color-regular, #606266);
    margin-left: 2px;
  }

  /* cavity 内的 divider text 背景覆盖（局部）：Element Plus divider text 默认 var(--el-bg-color, #fff)，cavity-block 背景是 var(--color-bg-overlay, #f5f7fa)，白底突兀，用 :deep() 局部覆盖（不影响 cavity 外的白底页面）；这里写 background-color: var(--color-bg-overlay) 而不是 inherit，因为 inherit 在 Element Plus divider 上无效（text 直接父级 .el-divider 是 transparent） */

  :deep(.custom-form__divider .el-divider__text) {
    background-color: var(--color-bg-overlay, #faf5f6);
  }
}

/* Gate 列表容器 */
.gate-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin: 12px 0;
}

/* gate 块：边框 + 浅背景色 */
.gate-block {
  border: 1px solid var(--color-border-lighter, #ebeef5);
  border-radius: 4px;
  padding: 12px 16px;
  background-color: #fff;

  &__header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 8px;
  }

  &__title {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    font-weight: 600;
    color: var(--el-text-color-primary, #303133);
  }

  /* gate 元信息（"未选择形状"）：次要颜色、正常字重 */
  &__meta {
    font-size: 13px;
    font-weight: 400;
    color: var(--el-text-color-regular, #606266);
    margin-left: 4px;

    &.is-placeholder {
      color: var(--el-text-color-placeholder, #c0c4cc);
      font-style: italic;
    }
  }

  /* 形状文字标签（如"矩形""梯形""圆形""环形"） */
  &__shape {
    font-size: 13px;
    font-weight: 500;
    color: var(--el-text-color-primary, #303133);
    margin-left: 4px;

    &.is-placeholder {
      color: var(--el-text-color-placeholder, #c0c4cc);
      font-weight: 400;
      font-style: italic;
    }
  }

  /* 尺寸字段容器（rect / trapezoid / circle / annulus）：与基础字段用 dashed border 隔开，视觉分组 */

  &__subsection {
    padding-top: 16px;
    border-top: 1px dashed var(--color-border-lighter, #ebeef5);
  }
}

.add-button-wrapper {
  display: flex;
  justify-content: flex-start;
  margin: 4px 0 0;
  padding: 0;
}
</style>