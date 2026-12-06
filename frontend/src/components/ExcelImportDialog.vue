<!-- ExcelImportDialog - 通用 Excel 离线填表导入弹窗：下载模板 → 选择文件 → 上传校验 → 确认入库；校验不通过时给出逐条错误与可下载的错误清单 -->

<template>
  <el-dialog
    v-model="visible"
    :title="title"
    width="700px"
    :close-on-click-modal="false"
    append-to-body
    @closed="resetState"
  >
    <el-alert type="info" :closable="false" show-icon class="import-dialog__alert">
      <template #title>离线填表 → 上传校验 → 确认入库</template>
      <div class="import-dialog__hint" v-html="hint" />
    </el-alert>

    <!-- 模板下载 + 导入模式 -->
    <div class="import-dialog__toolbar">
      <el-button size="small" @click="onDownloadTemplate">
        <AppIcon icon="mdi:download" style="margin-right: 4px; font-size: 14px;" />
        下载模板
      </el-button>
      <div class="import-dialog__mode">
        <span class="import-dialog__mode-label">{{ uniqueKeyLabel }}</span>
        <el-radio-group v-model="mode" size="small">
          <el-radio-button value="create">报错</el-radio-button>
          <el-radio-button value="update">覆盖更新</el-radio-button>
        </el-radio-group>
      </div>
    </div>

    <!-- 覆盖更新：以文件内容为准，未填写的内容会被清空 -->
    <el-alert
      v-if="mode === 'update'"
      type="warning"
      :closable="false"
      show-icon
      class="import-dialog__warning"
    >
      <template #title>覆盖更新以文件内容为准：文件中未填写的字段与子项将被清空，请谨慎操作</template>
    </el-alert>

    <!-- 选文件 -->
    <el-upload
      ref="upload_ref"
      action="#"
      accept=".xlsx"
      :auto-upload="false"
      :limit="1"
      v-model:file-list="file_list"
      :on-change="onFileChange"
      :on-remove="onFileRemove"
      :on-exceed="onExceed"
    >
      <el-button size="small" :disabled="validating">
        <AppIcon icon="mdi:file-upload-outline" style="margin-right: 4px; font-size: 14px;" />
        选择 Excel 文件
      </el-button>
      <template #tip>
        <div class="el-upload__tip">
          仅支持 .xlsx（≤ 20MB）；请使用最新模板，{{ uploadTip }}
        </div>
      </template>
    </el-upload>

    <!-- 校验通过：待导入清单 -->
    <div v-if="status === 'ok'" class="import-dialog__result">
      <el-alert type="success" :closable="false" show-icon>
        <template #title>校验通过，共 {{ count }} 条待导入</template>
      </el-alert>
      <el-table :data="pending_list" size="small" border max-height="220">
        <el-table-column :prop="keyProp" :label="keyLabel" min-width="180" align="center" />
        <el-table-column prop="row" label="所在行" width="100" align="center" />
      </el-table>
    </div>

    <!-- 校验不通过：错误清单 -->
    <div v-else-if="status === 'error'" class="import-dialog__result">
      <el-alert type="error" :closable="false" show-icon>
        <template #title>发现 {{ error_count }} 处错误，本次未写入任何数据</template>
        <div class="import-dialog__result-actions">
          <el-button size="small" type="primary" plain @click="onDownloadErrors">
            <AppIcon icon="mdi:download" style="margin-right: 4px; font-size: 14px;" />
            下载错误清单
          </el-button>
        </div>
      </el-alert>
      <el-table :data="errors" size="small" border max-height="240">
        <el-table-column prop="block" :label="locationLabel" min-width="120" align="center" />
        <el-table-column prop="row" label="行" width="70" align="center" />
        <el-table-column prop="column" label="字段" min-width="130" align="center" />
        <el-table-column prop="value" label="填写值" min-width="140" show-overflow-tooltip />
        <el-table-column prop="message" label="问题" min-width="240" show-overflow-tooltip />
      </el-table>
    </div>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button
        v-if="status !== 'ok'"
        type="primary"
        :loading="validating"
        :disabled="!selected_file"
        @click="onValidate"
      >
        上传并校验
      </el-button>
      <el-button v-else type="primary" :loading="committing" @click="onCommit">
        确认导入 {{ count }} 条
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
/** ExcelImportDialog 数据流：本地选文件 → 上传校验（不写库）→ 通过则拿 import_id → 确认导入（服务端重新解析后事务入库）；校验失败给出错误表 + 错误清单下载入口 */

import { ref, computed } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadFile } from 'element-plus'
import type { ExcelImportMode } from '@/api'
import { getReportDownloadUrl } from '@/utils/assert'

// 类型

/** 实体相关的后端调用（由各业务模块注入，弹窗本身不关心具体端点） */
interface ExcelImportApi {
  /** 下载导入模板 */
  downloadTemplate: () => Promise<boolean>
  /** 上传校验（不写库），返回 { status, data } 形态的响应 */
  validateImport: (file: File, mode: ExcelImportMode) => Promise<any>
  /** 确认导入（事务入库），返回 { status, data } 形态的响应 */
  commitImport: (importId: string, mode: ExcelImportMode) => Promise<any>
}

interface Props {
  visible: boolean
  /** 弹窗标题 */
  title: string
  /** 导入模式标签的前缀（如「编号重复时」「缩写 + 牌号重复时」） */
  uniqueKeyLabel: string
  /** 顶部提示（HTML） */
  hint: string
  /** 选文件区的补充提示 */
  uploadTip?: string
  /** 待导入清单的主键列（prop / label） */
  keyProp: string
  keyLabel: string
  /** 待导入清单在响应体里的字段名 */
  listKey: string
  /** 错误表「位置」列表头 */
  locationLabel: string
  /** 实体相关的后端调用 */
  api: ExcelImportApi
}

// 导入

const props = withDefaults(defineProps<Props>(), {
  visible: false,
  uploadTip: '勿改动表头行与列',
})

const emit = defineEmits<{
  'update:visible': [val: boolean]
  success: []
}>()

// 状态

/** 同步可见性给外部 */
const visible = computed({
  get: () => props.visible,
  set: (val: boolean) => emit('update:visible', val),
})

// 导入模式：唯一键重复报错（新建）/ 唯一键已存在则覆盖更新
const mode = ref<ExcelImportMode>('create')

// 文件与校验状态
const file_list = ref<UploadFile[]>([])
const selected_file = ref<File | null>(null)
const validating = ref(false)
const committing = ref(false)
const status = ref<'idle' | 'ok' | 'error'>('idle')
const count = ref(0)
const import_id = ref('')
const pending_list = ref<Array<Record<string, any>>>([])
const errors = ref<Array<Record<string, any>>>([])
const error_count = ref(0)
const error_file_url = ref('')

// 方法

/** 清空校验结果（换文件 / 重新打开弹窗时调用） */
function resetResult() {
  status.value = 'idle'
  count.value = 0
  import_id.value = ''
  pending_list.value = []
  errors.value = []
  error_count.value = 0
  error_file_url.value = ''
}

/** 关闭弹窗后清空全部状态（下次打开是干净的） */
function resetState() {
  resetResult()
  file_list.value = []
  selected_file.value = null
  mode.value = 'create'
}

function onFileChange(file: UploadFile) {
  selected_file.value = (file.raw as File) ?? null
  resetResult()
}

function onFileRemove() {
  selected_file.value = null
  resetResult()
}

function onExceed() {
  ElMessage.warning('一次只能导入一个文件，请先移除已选文件')
}

async function onDownloadTemplate() {
  const ok = await props.api.downloadTemplate()
  if (ok) {
    ElMessage.success('模板下载完成')
  }
}

function onDownloadErrors() {
  if (!error_file_url.value) return
  window.location.href = getReportDownloadUrl(error_file_url.value)
}

/** 上传校验（不写库） */
async function onValidate() {
  if (!selected_file.value) return
  validating.value = true
  resetResult()
  try {
    const res: any = await props.api.validateImport(selected_file.value, mode.value)
    if (res.status !== 0) {
      ElMessage.error(res.msg || '校验失败')
      return
    }
    const data = res.data || {}
    if (data.status === 'ok') {
      status.value = 'ok'
      count.value = data.count || 0
      import_id.value = data.import_id || ''
      pending_list.value = data[props.listKey] || []
      ElMessage.success(`校验通过，共 ${count.value} 条待导入`)
    } else {
      status.value = 'error'
      error_count.value = data.error_count || 0
      error_file_url.value = data.error_file_url || ''
      errors.value = data.errors || []
      ElMessage.error(`发现 ${error_count.value} 处错误，请修正后重新上传`)
    }
  } catch {
    // 拦截器已统一 toast
  } finally {
    validating.value = false
  }
}

/** 确认导入（服务端事务入库） */
async function onCommit() {
  if (!import_id.value) return
  // 覆盖更新会清掉文件里没写的内容 ⇒ 提交前再拦一道，避免误操作
  if (mode.value === 'update') {
    try {
      await ElMessageBox.confirm(
        '覆盖更新以文件内容为准，文件中未填写的内容将被清空。确定继续吗？',
        '请谨慎操作',
        {
          type: 'warning',
          confirmButtonText: '确定覆盖',
          cancelButtonText: '再想想',
        },
      )
    } catch {
      return
    }
  }
  committing.value = true
  try {
    const res: any = await props.api.commitImport(import_id.value, mode.value)
    if (res.status !== 0) {
      ElMessage.error(res.msg || '导入失败')
      return
    }
    const data = res.data || {}
    if (data.status === 'error') {
      // 校验到入库之间唯一键被占用等 ⇒ 回到错误态，让用户改完再导
      status.value = 'error'
      error_count.value = data.error_count || 0
      error_file_url.value = data.error_file_url || ''
      errors.value = data.errors || []
      ElMessage.error(`导入被拒绝：发现 ${error_count.value} 处错误`)
      return
    }
    ElMessage.success(`导入成功：新增 ${(data.created || []).length} 条，更新 ${(data.updated || []).length} 条`)
    visible.value = false
    emit('success')
  } catch {
    // 拦截器已统一 toast
  } finally {
    committing.value = false
  }
}
</script>

<style scoped lang="scss">
.import-dialog__alert {
  margin-bottom: 12px;
}

.import-dialog__hint {
  font-size: 12px;
  line-height: 1.7;
}

.import-dialog__warning {
  margin-bottom: 12px;
}

.import-dialog__toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.import-dialog__mode {
  display: flex;
  align-items: center;
  gap: 8px;
}

.import-dialog__mode-label {
  font-size: 13px;
  color: var(--color-text-secondary);
}

.import-dialog__result {
  margin-top: 16px;
}

.import-dialog__result-actions {
  margin-top: 8px;
}
</style>