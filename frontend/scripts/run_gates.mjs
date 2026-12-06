/**
 * 本地闸门 —— 前端检查（一条命令跑完）。
 *
 * 【背景】原 `.github/workflows/frontend-ci.yml` 已按决策移除：当前工作方式不推 PR，
 *   而该 workflow 只在 `pull_request` / `workflow_dispatch` 触发 ⇒ **永不执行**。
 *   留着一套完整闸门却从不动，只制造「CI 是绿的 = 验过了」的错觉。
 *   ⇒ **能力保留，外壳去掉**：检查项原样搬到这里，由人本地跑。
 *
 * 跑什么（与原 CI 闸门同口径）：
 *   1. lint  —— ESLint（**只卡 error**，warning 不阻断：存量 warning 是技术债，
 *              逐条整改会淹没真正的新问题）
 *   2. build —— 构建，**已包含类型检查**（`build` = `type-check && vite build`）
 *
 * 用法（在 frontend 目录下跑）：
 *   node scripts/run_gates.mjs
 *   node scripts/run_gates.mjs --skip-build     // 只跑 lint（快）
 */
import { spawnSync } from 'node:child_process'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..')

const STEPS = [
  {
    name: 'lint',
    desc: 'ESLint（只卡 error，warning 不阻断）',
    cmd: 'npm',
    args: ['run', 'lint'],
  },
  {
    name: 'build',
    desc: '构建（含 vue-tsc 类型检查）',
    cmd: 'npm',
    args: ['run', 'build'],
  },
]

/**
 * 跑一步，返回 { name, passed, elapsed }。
 *
 * 【注意】`shell: true` 是为了在 Windows 上找到 `npm.cmd`
 *   （spawnSync 不带 shell 时找不到 npm 的 .cmd 包装）。
 */
function run(step) {
  console.log('='.repeat(72))
  console.log(`▶ ${step.name} —— ${step.desc}`)
  console.log('='.repeat(72))
  const started = Date.now()
  const proc = spawnSync(step.cmd, step.args, {
    cwd: ROOT,
    stdio: 'inherit',
    shell: true,
  })
  const elapsed = (Date.now() - started) / 1000
  const passed = proc.status === 0
  console.log(
    `--- ${step.name}：${passed ? 'PASS' : 'FAIL'}（退出码 ${proc.status}，${elapsed.toFixed(1)}s）---`,
  )
  return { name: step.name, passed, elapsed }
}

function main() {
  const skipBuild = process.argv.includes('--skip-build')
  const steps = skipBuild ? STEPS.filter((s) => s.name !== 'build') : STEPS

  console.log(`前端本地闸门 —— 共 ${steps.length} 步`)
  const results = steps.map(run)

  console.log('\n' + '='.repeat(72))
  console.log('闸门汇总')
  console.log('='.repeat(72))
  for (const r of results) {
    console.log(
      `  ${r.passed ? 'PASS' : 'FAIL'}  ${r.name.padEnd(32)} ${r.elapsed.toFixed(1)}s`,
    )
  }
  const failed = results.filter((r) => !r.passed)
  if (failed.length) {
    console.log(`\n失败步骤：${failed.map((r) => r.name).join('、')}`)
    process.exit(1)
  }
  console.log('\n全部通过。')
  process.exit(0)
}

main()
