# 前端代码规范

> **版本**：2.0.0
> **更新时间**：2026-12-04
> **适用范围**：`frontend/`（Vue 3 + Vite 5 + TypeScript + Pinia + Element Plus）
> **技术栈**：Vue 3 Composition API（`<script setup>`）、TypeScript strict、Pinia、Vue Router 4、Element Plus、SCSS
>
> **与其他规范的关系**：
> - 本文件是**前端注释规范的唯一真相源**（后端注释规范见 [`../code-comment-standard.md`](../code-comment-standard.md)）；
> - 模块边界 / 依赖方向 / 函数契约见 [`../code-structure-standard.md`](../code-structure-standard.md)；
> - 样式分层架构（ADR-004）见 [`../architecture.md`](../architecture.md)。
>
> **2.0.0 变更**：全文重写为 Vue 3 + TypeScript 口径 —— 原 1.x 版基于 Vue 2 + Options API + JavaScript
> （`data()` / `methods:` / `beforeDestroy` / `this.$emit` / `src/api/*.js` / 全局 `index.scss`），
> 与本项目实际技术栈不符；命名规范原则、组件拆分原则、注释规范分级予以保留并改为本项目写法。

---

## 0. 速查表

### 命名

| 类型 | 规则 | 示例 |
|------|------|------|
| 变量 / 响应式状态 | `snake_case` | `list_data`、`query`、`table_columns`、`selected_rows` |
| 方法 / 函数 | `camelCase` | `fetchList`、`handleSearch`、`toggleExpand` |
| 组件文件名 | `PascalCase` | `MoldSearchForm.vue`、`BaseTable.vue` |
| 类型 / 接口 | `PascalCase` | `ListData`、`BaseTableColumn` |
| 常量 | `UPPER_SNAKE_CASE` | `MAX_RETRY_COUNT`、`MOLD_CATEGORY_OPTIONS` |
| Props | `camelCase` | `queryDetail` |
| 事件名 | `kebab-case` | `@expand-change` |
| CSS 类名 | `kebab-case` | `.search-container` |

> **变量为什么用 `snake_case`**：前端状态字段名与后端 Django ORM 字段名**逐字一致**（`mold_no`、`page_size`、`defect_code`），
> 省掉一层心智映射，也避免接口字段与表单字段各叫各的。方法名用 `camelCase` 是 JS/TS 惯例，两者不冲突 —— **状态用蛇形、动作用驼峰**。

### 组件结构（`<script setup>`）

```
<template> → <script setup lang="ts"> → <style scoped lang="scss">
```

`<script setup>` 内部顺序：**类型 → 导入 → props/emits → 状态 → computed → watch → 生命周期 → 方法**。

### 样式三原则

1. 颜色 / 尺寸 / 间距 → 一律走 `tokens.scss` 的 CSS 变量，**不写死值**；
2. 布局 / 响应式 → 一律走 `mixins.scss` 的 mixin；
3. `<style>` **必须** `scoped` + `lang="scss"`。

### 提交前必过

```bash
npm run type-check   # vue-tsc --noEmit
npm run lint         # eslint
npm run build        # 含 type-check
```

---

## 1. 命名规范

### 1.1 变量命名

状态与数据用 `snake_case`，与后端字段保持同名。

```typescript
// 正确
const list_data = ref<ListData>({ total: 0, items: [] })
const list_loading = ref(false)
const table_columns = ref<BaseTableColumn[]>([])
const selected_rows = ref<any[]>([])

const query = reactive({
  page_no: 1,
  page_size: 20,
  mold_no: undefined as string | undefined,
})

// 错误：驼峰状态
const listData = ref(...)
const queryParams = reactive({ pageNo: 1 })
```

### 1.2 方法命名

`camelCase`，动词开头。

```typescript
// 正确
async function fetchList() { ... }
function handleSearch() { ... }
function handleReset() { ... }
function toggleExpand() { ... }
function buildColumns() { ... }
```

### 1.3 组件命名

文件名 `PascalCase`，与后端模块名解耦、按前端语义命名：

```
正确：MoldSearchForm.vue、BaseTable.vue、InjectionMachineList.vue、TuningParameterPanel.vue
错误：mold-search-form.vue、moldSearchForm.vue
```

`<script setup>` **不需要** `name` 选项（组件名由文件名推导）；需要递归引用或 `devtools` 显示名时才在 `defineOptions({ name })` 里显式声明。

### 1.4 Props 与 Events

**Props 用 `camelCase`**，语义简洁通用，不迎合后端字段风格：

```typescript
const props = defineProps<{
  query: Record<string, any>
  items?: any[]
  expandable?: boolean
}>()
```

**事件名用 `kebab-case`**：

```typescript
const emit = defineEmits<{
  (e: 'search'): void
  (e: 'reset'): void
  (e: 'expand-change', expanded: boolean): void
}>()
```

```vue
<BaseSearchForm @search="handleSearch" @reset="handleReset" @expand-change="onExpandChange" />
```

### 1.5 常量命名

`UPPER_SNAKE_CASE`，集中放 `src/constants/*.ts`：

```typescript
// src/constants/mold-const.ts
export const MOLD_CATEGORY_OPTIONS = [
  { label: '注塑模', value: 'injection' },
  { label: '压铸模', value: 'diecasting' },
]
```

---

## 2. 组件开发规范

### 2.1 拆分原则

**单一职责**：一个组件只做一件事。

```
推荐：
views/mold/pages/MoldList.vue        # 列表页编排
views/mold/components/MoldSearchForm.vue   # 搜索表单
components/BaseTable.vue              # 通用表格

避免：
views/mold/pages/MoldList.vue        # 表格 + 搜索 + 详情弹窗 + 表单校验 全塞一起
```

**可复用上提**：跨模块复用的放 `src/components/`（`BaseTable`、`BaseSearchForm`、`ColumnFilter`、`TableSetting`、`SettingsDrawer`、`UnitConversionDrawer`）；仅单模块用的放 `views/{module}/components/`。

### 2.2 组件通信

**Props 向下**：

```vue
<!-- 父 -->
<MoldSearchForm :query-detail="query" @search="fetchList" />
```

```typescript
// 子
const props = defineProps<{ queryDetail: Record<string, any> }>()
```

**事件向上**：

```typescript
const emit = defineEmits<{ (e: 'search'): void }>()

function handleSearch() {
  emit('search')
}
```

**禁止直接修改 props**（违反单向数据流）：

```typescript
// 错误
props.query.page_no = 2

// 正确：改本地副本并 emit
const local_query = reactive({ ...props.query })
function handlePageChange(page_no: number) {
  local_query.page_no = page_no
  emit('update:query', { ...local_query })
}
```

### 2.3 生命周期

Composition API 对应关系（**Vue 2 写法在本项目不适用**）：

| Vue 2（不适用） | Vue 3（本项目） |
|---|---|
| `created` / `mounted` | `onMounted` |
| `beforeDestroy` | `onUnmounted` |
| `watch: { x }` | `watch(x, cb)` |
| `data()` | `ref` / `reactive` |
| `methods` | 普通函数声明 |

```typescript
import { ref, onMounted, onUnmounted } from 'vue'

const timer = ref<number | null>(null)

onMounted(() => {
  timer.value = window.setInterval(refreshData, 5000)
})

onUnmounted(() => {
  if (timer.value !== null) {
    window.clearInterval(timer.value)
    timer.value = null
  }
})
```

**定时器、事件监听、WebSocket 必须在 `onUnmounted` 清理** —— 否则组件切换后仍在跑。

### 2.4 全局方法

`src/plugins/global-methods.ts` 通过 `app.config.globalProperties` 挂载常用工具（`$hasPermission`、`$formatNumber`、`$formatDateTime`、`$querySuggestions`、`$dayjs` 等）。

- **新代码优先显式 `import`** —— 全局方法是为兼容既有模板降低改造成本而存在的；
- 确需挂全局时：在 `global-methods.ts` 里注册，并在本文件同步登记。

---

## 3. 组件结构规范

### 3.1 标准组件结构

```vue
<template>
  <div class="mold-list">
    <BaseSearchForm :query-detail="query" @search="fetchList" />
    <BaseTable :columns="table_columns" :data="list_data.items" />
  </div>
</template>

<script setup lang="ts">
/** MoldList 数据流：列表由 BaseSearchForm 触发 fetchList 拉取；列顺序/显隐/密度由 view-name 持久化 */

import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import BaseSearchForm from '../components/MoldSearchForm.vue'
import BaseTable, { type BaseTableColumn } from '@/components/BaseTable.vue'
import { moldMethod } from '@/api'

// 类型

interface ListData {
  total: number
  items: any[]
}

// 状态

const query = reactive({
  page_no: 1,
  page_size: 20,
  mold_no: undefined as string | undefined,
})

const list_data = ref<ListData>({ total: 0, items: [] })
const list_loading = ref(false)
const table_columns = ref<BaseTableColumn[]>([])

// 方法

async function fetchList() {
  list_loading.value = true
  try {
    const res: any = await moldMethod.get({ ...query })
    list_data.value = { total: res.total, items: res.items }
  } catch (error) {
    ElMessage.error('获取数据失败')
  } finally {
    list_loading.value = false
  }
}

// 生命周期

onMounted(fetchList)
</script>

<style scoped lang="scss">
.mold-list {
  padding: var(--spacing-4);
}
</style>
```

### 3.2 代码顺序

| 顺序 | 部分 | 说明 |
|---|---|---|
| 1 | 文件头注释 | 一行职责说明 |
| 2 | 类型 | `interface` / `type` 声明 |
| 3 | 导入 | 依赖（组件、工具、类型） |
| 4 | props / emits | 组件契约 |
| 5 | 状态 | `ref` / `reactive` |
| 6 | computed | 派生值 |
| 7 | watch | 监听 |
| 8 | 生命周期 | `onMounted` / `onUnmounted` |
| 9 | 方法 | 业务函数 |
| 10 | 样式 | `<style scoped lang="scss">` |

> 小组件可以省略空小节；**顺序不要打乱** —— 读代码的人按这个顺序定位。

---

## 4. 样式规范

### 4.1 样式分层（五层架构，ADR-004）

| 文件 | 职责 | 时机 |
|---|---|---|
| `src/styles/tokens.scss` | 设计令牌（CSS 变量）| 运行时 |
| `src/styles/mixins.scss` | SCSS 工具集（mixin）| 编译时 |
| `src/styles/element-plus.scss` | Element Plus 主题覆盖 | 运行时 |
| `src/styles/reset.scss` | CSS Reset | 全局 |
| `src/styles/transition.scss` | Vue 过渡动画 | 运行时 |
| `src/styles/themes.scss` | 主题变体 | 运行时 |
| `src/styles/utilities/` | 工具类 | 全局 |

**新增样式前先查令牌、再查 mixin，两者都不够才写新代码。**

### 4.2 Scoped

**必须** `scoped`，避免污染：

```vue
<!-- 正确 -->
<style scoped lang="scss">
.mold-list { padding: var(--spacing-4); }
</style>

<!-- 错误 -->
<style lang="scss">
.mold-list { padding: var(--spacing-4); }
</style>
```

### 4.3 颜色与尺寸

一律走 CSS 变量，**不写死值**：

```scss
// 正确
.card {
  padding: var(--spacing-4);
  border-radius: var(--radius-md);
  color: var(--color-text-primary);
}

// 错误
.card {
  padding: 16px;
  border-radius: 4px;
  color: #333;
}
```

> token 名以 `src/styles/tokens.scss` 为准，用之前查一遍，不要凭印象拼。

### 4.4 Element Plus 覆盖

全局覆盖写进 `src/styles/element-plus.scss`（或对应 `styles/` 下的全局文件），**不在业务组件里用 `:deep()` 打补丁**：

```scss
// 正确：放在 styles/ 的全局文件里
.el-form-item {
  margin-bottom: 8px;
}
```

业务组件确有局部覆写需求时，用 `:deep()` 并**注明原因**。

---

## 5. API 调用规范

### 5.1 请求封装

统一走 `src/utils/request.ts`（axios 实例），**业务代码不新建 axios 实例**：

- 请求拦截器自动注入 `X-Auth-Token` header（与后端 `@require_login` 对齐）；
- 响应体约定 `{ status, msg, timestamp, data }`；
- 错误默认由拦截器统一 toast，文案以端 `msg` 为准；调用方要自己处理时传 `errorMessageMode: 'none'`；
- 未授权（`status === 101001`）自动清 user store 并跳登录页。

### 5.2 API 封装位置

| 形式 | 位置 | 适用 |
|---|---|---|
| 类式 CRUD | `src/api/index.ts`（`BaseRequest` 子类）| 标准 REST 资源（列表/详情/增改删/批量删）|
| 函数式 | `src/api/login.ts`、`src/api/rule.ts`、`src/api/mining.ts` | 路径不规则、需要强类型、特殊 Content-Type |

```typescript
// 类式：src/api/index.ts
export const moldMethod = new BaseRequest('/api/molds/')
```

```typescript
// 函数式：src/api/rule.ts
export function getRuleLibrary(id: number): Promise<RuleLibrary> {
  return request({ url: `/api/processes/rule-libraries/${id}/`, method: 'get' })
}
```

### 5.3 组件中调用

```typescript
async function fetchList() {
  try {
    const res: any = await moldMethod.get({ ...query })
    list_data.value = { total: res.total, items: res.items }
  } catch (error) {
    // 拦截器已 toast；这里只在需要额外处理时补
  }
}
```

**约定**：

- 分页响应统一读 `res.total` / `res.items`（后端 `PaginationResponse`）；
- 需要内联展示后端错误（如表单字段）时读 `error.responseData`；
- 不在组件里拼 URL 字符串 —— URL 归 `src/api/`。

---

## 6. 注释规范

> 本节是**前端注释的唯一真相源**。写注释、评审注释、清理存量注释，都以此为准。
> 后端注释规范见 [`../code-comment-standard.md`](../code-comment-standard.md)（四轴判据同源）。

### 6.1 读者分层

| 位置 | 读者 | 写什么 |
|---|---|---|
| 源码（注释 / 类型）| 使用方 —— 调用方、同事 | **怎么用**：字段语义、必填性、形状、约束、陷阱 |
| `docs/` | 设计者本人 | **为什么**：思路过程、设计取舍、决策背景 |

设计理由不进源码，最多 1 行指向 `docs/`。**对话痕迹不进源码** —— 「用户口径」「用户原话」这类内容搬 `docs/`。

### 6.2 组件注释

组件文件顶部用**一行**说明职责即可，不写多行文档块。

```vue
<!-- BaseSearchForm - 通用搜索表单：配置驱动 + 可展开收起，业务组件只声明 search_items 配置 -->
<script setup lang="ts">
```

**禁止**在文件头写多行 HTML / JSDoc 文档块（路由说明、数据流、响应结构、设计要点罗列）—— 这类内容靠人工维护必然过期，应沉淀到独立 Markdown，代码里只留一句指针。

### 6.3 方法注释

简单方法用**一行摘要**，不罗列 `@param`：

```typescript
// 正确：一行摘要
const resetQuery = () => {
  Object.assign(query, default_query)
}
```

```typescript
// 错误：信息量与代码重复，还带无用的 @param
/**
 * 重置查询条件
 * @param {boolean} reset - 是否重置查询条件
 */
```

只有当参数语义**无法从签名和类型上看出来**时，才补 `@param`：

```typescript
/**
 * 提交表单
 * @param silent true 时不弹成功提示（用于自动保存场景）
 */
const submit = async (silent = false) => {
  // ...
}
```

### 6.4 复杂逻辑注释

逻辑绕、存在坑、有隐含约束时，用多行 JSDoc 列要点 —— **这是鼓励的写法**：

```typescript
/**
 * 应用列筛选后的列表（纯前端过滤）
 * - 筛选语义：include 非空 → 行值必须在 include 列表中；exclude 非空 → 行值不能在 exclude 列表中
 * - 空值匹配：row 值为 null/undefined/"" 均视为空值，与后端 `isnull | empty` 匹配
 */
const filtered_data = computed(() => {
  // ...
})
```

要点控制在 2~5 条，每条一行；写「为什么」和「边界」，不写「做了什么」。

### 6.5 契约型注释（必须保留）

以下内容属于「读代码推导不出来」的契约，**完整保留**，允许写得详细：

| 类型 | 例子 |
|---|---|
| 字段语义表 | `FormItem` 的 label / prop / type / span 逐项含义 |
| 枚举取值语义 | 状态枚举每个取值对应的业务含义 |
| 外部接口约定 | 请求与响应的字段形态、兼容旧格式的说明 |
| 兼容性约定 | 向后兼容旧 props、字段重命名映射关系 |
| 框架踩坑记录 | 如 Element Plus `labelWidth='auto'` 卸载时触发宽度为 0 的警告 |

判断标准：**删掉它，别人就写不对** —— 那就保留；删掉也不影响使用，那就删。

### 6.6 禁止事项

| 禁止 | 理由 |
|---|---|
| `@author` / `@version` / `@date` | 由 Git 记录，不写在代码里 |
| `@example` 代码块 | 示例会过期，且示例代码本身也要维护 |
| 变更历史 / 日期标记（如「2026-09-08 引入」）| 变更历史属于 Git commit |
| 被注释掉的代码 | 直接删除，需要保留的历史由 Git 承担 |
| 注释掉的 `console.log` | 改用日志级别控制或 debugger |
| `// =====` 三行分隔块 | 用单行 `// 小节标题` 代替 |
| 复述代码含义（如 `// i++ 自增`）| 代码本身已经说明 |
| 注释与代码之间夹空行 | 注释紧贴所属代码 |
| 图标 / emoji 作小节标记 | 用纯文本标题 |

### 6.7 注释密度参考

| 位置 | 期望 |
|---|---|
| 文件头 | 0~1 行 |
| 函数 / 属性 | 0~1 行 |
| 复杂分支、约定、坑 | 2~5 行 JSDoc |
| 常量表每一项 | 1 行 |

---

## 7. 文件组织规范

### 7.1 目录结构

```
frontend/src/
├── api/                  # API 封装（index.ts / login.ts / rule.ts / mining.ts）
├── assets/               # 静态资源、图标
├── components/           # 公共组件（BaseTable / BaseSearchForm / ColumnFilter ...）
├── constants/            # 常量定义（*.ts）
├── directives/           # 自定义指令
├── plugins/              # 全局注册（components / directives / global-methods）
├── router/               # 路由配置（路由是菜单唯一真理之源）
├── storage/              # 存储封装
├── stores/               # Pinia（app / settings / user）
├── styles/               # 五层样式架构
├── types/                # TS 类型定义
├── utils/                # 工具函数（request / storage / datetime / number ...）
├── views/                # 页面（按模块：pages/ + components/）
├── App.vue
├── main.ts
└── permission.ts         # 路由守卫
```

### 7.2 组件存放位置

| 类型 | 位置 | 示例 |
|---|---|---|
| 公共组件 | `src/components/` | `BaseTable.vue` |
| 页面组件 | `src/views/{module}/pages/` | `MoldList.vue` |
| 页面子组件 | `src/views/{module}/components/` | `MoldSearchForm.vue` |
| 模块内共享组件 | `src/views/{module}/shared/` | `MoldSection.vue` |

### 7.3 命名与引用

- 组件内引用用 `@/` 别名，不用 `../../../../`；
- 类型定义集中放 `src/types/`，组件内不重复声明公共类型；
- 常量集中放 `src/constants/`，不硬编码在组件里。

---

## 8. 最佳实践

### 8.1 模板中不写复杂逻辑

```vue
<!-- 错误 -->
<div v-if="items.filter(item => item.level === 'basic').length > 0"> ... </div>

<!-- 正确 -->
<div v-if="has_basic_items"> ... </div>
```

```typescript
const has_basic_items = computed(() => items.value.some(item => item.level === 'basic'))
```

### 8.2 可选链

```typescript
// 正确
const mold_name = mold_info.value?.mold_name || '未知'

// 错误
const mold_name = mold_info.value && mold_info.value.mold_name ? mold_info.value.mold_name : '未知'
```

### 8.3 异步用 async/await

```typescript
// 正确
async function fetchList() {
  try {
    const res: any = await moldMethod.get({ ...query })
    list_data.value = { total: res.total, items: res.items }
  } catch (error) {
    ElMessage.error('获取数据失败')
  }
}

// 错误
function fetchList() {
  moldMethod.get({ ...query }).then(res => { ... }).catch(() => { ... })
}
```

### 8.4 解构取值

```typescript
// 正确
const { total, items } = await moldMethod.get({ ...query })
list_data.value = { total, items }
```

### 8.5 清理资源

见 §2.3 —— `onUnmounted` 清理定时器、事件监听、订阅。

### 8.6 权限控制

- 按钮级：用 `hasPermission('update_mold')`（`src/utils/permission.ts`）禁用或隐藏；
- 路由级：`meta.adminOnly` + `src/permission.ts` 守卫；
- ⚠️ **前端权限只是提示层**，后端接口必须自行校验（当前后端业务接口仅校验登录态，权限码落地属待办项）。

---

## 9. 更新记录

| 版本 | 日期 | 更新内容 |
|---|---|---|
| 2.0.0 | 2026-12-04 | 全文重写为 Vue 3 + TypeScript 口径（`script setup` / Pinia / Element Plus / 五层样式 / `request.ts` + `api/index.ts`）；删除 Vue 2 + Options API 残留；注释规范分级保留并对齐根级注释规范 |
| 1.2.0 | 2026-11-04 | 重写「注释规范」章节 —— 按「该写什么 / 不该写什么」分级，明确禁止项 |
| 1.1.0 | 2026-09-08 | 合并速查表到顶部「快速参考」区；适用范围扩展至 molding-optima |
| 1.0.0 | 2026-06-10 | 初始版本 |

---

*维护者：molding-optima 团队*
