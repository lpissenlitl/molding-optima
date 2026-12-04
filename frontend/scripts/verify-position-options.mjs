/**
 * verify-position-options.mjs
 *
 * 用**真实前端代码**验证「缺陷位置候选」的生成行为。
 *
 * 背景（2026-12-02 位置契约实施）：
 *   位置候选按缺陷分流（缺陷码 → 位置组），段位上界取工艺参数记录表的最大段号，
 *   再按本轮实际段数（inj_stg / hold_stg）截断 ⇒ 用户只能选到本轮真实存在的段。
 *   前端无单元测试框架 ⇒ 用脚本把交互口径钉死。
 *
 * 用法：
 *   node scripts/verify-position-options.mjs
 *
 * ⚠️ 用 esbuild 在内存里把 TS 契约打成 ESM 后以 data URL 载入，
 *    **零临时文件**，跑完不留痕。
 */

import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const __dirname = dirname(fileURLToPath(import.meta.url))
const root = resolve(__dirname, '..')

function fail(msg) {
  console.error(`FAIL  ${msg}`)
  process.exit(1)
}

function assert(cond, msg) {
  if (!cond) fail(msg)
}

// ---- 载入前端位置契约（真实代码）----
const bundled = await build({
  entryPoints: [resolve(root, 'src/constants/defect-const.ts')],
  bundle: true,
  format: 'esm',
  write: false,
  platform: 'node',
  alias: { '@': resolve(root, 'src') },
})
const mod = await import(
  'data:text/javascript;base64,' +
    Buffer.from(bundled.outputFiles[0].text).toString('base64')
)
const { getDefectPositionOptions, isKnownDefectPosition } = mod

if (typeof getDefectPositionOptions !== 'function') fail('getDefectPositionOptions 未导出')

const values = (code, ctx) => getDefectPositionOptions(code, ctx).map((o) => o.value)
const labels = (code, ctx) => getDefectPositionOptions(code, ctx).map((o) => o.label)

// ---- 断言 1：缩水只出保压序候选，且不超过本轮 hold_stg ----
const shrink = values('SHRINKAGE', { inj_stg: 4, hold_stg: 3 })
assert(
  shrink.every((v) => v.startsWith('POS_PACK_')),
  `缩水应只出保压序候选，实为 ${JSON.stringify(shrink)}`
)
assert(
  shrink.length === 3,
  `缩水候选应按 hold_stg=3 截断为 3 个，实为 ${shrink.length}：${JSON.stringify(shrink)}`
)
assert(
  shrink.join(',') === 'POS_PACK_1,POS_PACK_2,POS_PACK_3',
  `缩水候选应为 POS_PACK_1..3，实为 ${JSON.stringify(shrink)}`
)
console.log(`OK  缩水只出保压序且截断到 hold_stg=3: ${JSON.stringify(shrink)}`)

// ---- 断言 2：变形只出充填序候选 ----
const warping = values('WARPING', { inj_stg: 4, hold_stg: 3 })
assert(
  warping.every((v) => v.startsWith('POS_FILL_')),
  `变形应只出充填序候选，实为 ${JSON.stringify(warping)}`
)
assert(
  warping.length === 4,
  `变形候选应按 inj_stg=4 截断为 4 个，实为 ${warping.length}`
)
console.log(`OK  变形只出充填序且截断到 inj_stg=4: ${JSON.stringify(warping)}`)

// ---- 断言 3：飞边只出充填序，不再出现「浇口侧」「阀口间」 ----
const flashLabels = labels('FLASH', { inj_stg: 6, hold_stg: 5 })
assert(
  flashLabels.every((l) => l.startsWith('充填')),
  `飞边候选应全为充填序，实为 ${JSON.stringify(flashLabels)}`
)
assert(
  !flashLabels.some((l) => l.includes('浇口侧') || l.includes('阀口间')),
  `飞边候选不应出现「浇口侧」「阀口间」，实为 ${JSON.stringify(flashLabels)}`
)
console.log(`OK  飞边只出充填序，无「浇口侧」「阀口间」: ${JSON.stringify(flashLabels)}`)

// ---- 断言 4：本轮段数缺失 ⇒ 给满静态上界（不把用户挡在门外） ----
const fillFull = values('SHORTSHOT', {})
const packFull = values('SHRINKAGE', {})
assert(fillFull.length === 6, `注射段数缺失时充填序应给满 6 段，实为 ${fillFull.length}`)
assert(packFull.length === 5, `保压段数缺失时保压序应给满 5 段，实为 ${packFull.length}`)
console.log(`OK  段数缺失给满静态上界: fill=${fillFull.length} pack=${packFull.length}`)

// ---- 断言 5：本轮段数为 0 ⇒ 同样不构成约束 ----
assert(
  values('SHRINKAGE', { hold_stg: 0 }).length === 5,
  'hold_stg=0 时不应截断候选'
)
console.log('OK  本轮段数为 0 不构成约束')

// ---- 断言 6：本轮段数超过静态上界 ⇒ 以静态上界封顶 ----
assert(
  values('SHORTSHOT', { inj_stg: 99 }).length === 6,
  'inj_stg 超过参数表最大段号时应以静态上界封顶'
)
console.log('OK  超静态上界以参数表封顶')

// ---- 断言 7：未登记的缺陷码不出预设候选 ----
assert(
  values('NOT_A_DEFECT', { inj_stg: 4 }).length === 0,
  '未登记缺陷码不应出预设候选'
)
console.log('OK  未登记缺陷码不出预设候选')

// ---- 断言 8：契约位置值识别 ----
assert(isKnownDefectPosition('POS_FILL_3') === true, 'POS_FILL_3 应是契约位置值')
assert(isKnownDefectPosition('POS_PACK_2') === true, 'POS_PACK_2 应是契约位置值')
assert(isKnownDefectPosition('浇口附近发白') === false, '自定义描述不应被当作契约位置值')
assert(isKnownDefectPosition('') === true, '空值不应判为非法')
console.log('OK  契约位置值识别正确')

console.log('\n=== verify-position-options PASSED ===')
