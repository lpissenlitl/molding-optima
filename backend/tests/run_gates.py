# -*- coding: utf-8 -*-
"""本地闸门 —— 后端全量检查（一条命令跑完）。

【背景】原 `.github/workflows/backend-ci.yml` 已按决策移除：当前工作方式不推 PR，
  而该 workflow 只在 `pull_request` / `workflow_dispatch` 触发 ⇒ **永不执行**。
  留着一套「迁移漂移 + pytest + 护栏」的完整闸门却从不动，只制造
  「CI 是绿的 = 验过了」的错觉 —— 比没有闸门更危险。
  ⇒ **能力保留，外壳去掉**：检查项原样搬到这里，由人本地跑。

跑什么（与原 CI 闸门**同口径**）：

1. ``manage.py check``                  —— Django 系统检查
2. ``makemigrations --check --dry-run`` —— **迁移漂移闸门**（模型改了忘生成迁移 ⇒ 红）
3. ``pytest tests process -q``          —— 全量用例
4. ``tests/guards/verify_*.py``         —— 护栏脚本（pytest 不收集，自带退出码）

用法（必须在 ``backend`` 目录下跑）::

    ..\\.venv\\Scripts\\python.exe tests\\run_gates.py
    ..\\.venv\\Scripts\\python.exe tests\\run_gates.py --only pytest
    ..\\.venv\\Scripts\\python.exe tests\\run_gates.py --skip guards
    ..\\.venv\\Scripts\\python.exe tests\\run_gates.py --fail-fast

【注意】**pytest 那步刻意不设 ``DJANGO_SETTINGS_MODULE``**：设上它会启用
  pytest-django 的 DB blocker ⇒ 未标 ``@pytest.mark.django_db`` 的连库用例会被拦
  （``Database access not allowed``）⇒ 用例都自建 ``django.setup()``，
  跑全量时**不要设**（见 ``tests/README.md``）。``manage.py`` 与护栏那几步
  则**需要**它（要连库）。

【注意】**护栏失败要自己判因**：部分护栏依赖「有工艺档案」的完整库
  （conditions / machines 齐备），本地库不完整时会失败 ⇒ 那是环境问题，
  不是代码问题 —— 看报错栈落在哪一步再下结论。
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
GUARD_DIR = BACKEND / 'tests' / 'guards'
PYTHON = sys.executable


class Step:
    """一道闸门检查。"""

    def __init__(self, name, desc, cmd, need_settings=True):
        self.name = name
        self.desc = desc
        self.cmd = cmd
        self.need_settings = need_settings


def _env(need_settings, settings_module):
    """子进程环境变量。

    【注意】**pytest 那步要剔除** ``DJANGO_SETTINGS_MODULE``（见模块 docstring）。
    """
    env = dict(os.environ)
    env.pop('DJANGO_SETTINGS_MODULE', None)
    if need_settings:
        env['DJANGO_SETTINGS_MODULE'] = settings_module
    return env


def _django_check_steps(settings_module):
    """``manage.py`` 侧的两步（都要连库配置）。"""
    return [
        Step('django-check', 'Django 系统检查',
             [PYTHON, 'manage.py', 'check']),
        Step('migration-drift', '迁移漂移检查（模型改了却没生成迁移 ⇒ 红）',
             [PYTHON, 'manage.py', 'makemigrations', '--check', '--dry-run']),
    ]


def _pytest_step():
    """全量 pytest —— **两个路径都要**。

    【注意】``process/`` 下有模糊推理的内核与转换层用例（含推理口径回归锁）
      ⇒ 只跑 ``tests`` 会漏掉它们。
    """
    return Step(
        'pytest', '全量 pytest 用例（tests + process）',
        [PYTHON, '-m', 'pytest', 'tests', 'process', '-q'],
        need_settings=False,
    )


def _guard_steps():
    """护栏脚本 —— 每个文件自带退出码，pytest 不收集。"""
    steps = []
    for path in sorted(GUARD_DIR.glob('verify_*.py')):
        steps.append(Step(
            'guard:%s' % path.stem,
            '护栏 %s' % path.name,
            [PYTHON, str(path)],
        ))
    return steps


def _all_steps(settings_module):
    return (_django_check_steps(settings_module)
            + [_pytest_step()]
            + _guard_steps())


def _run(step, settings_module):
    """跑一步，返回 ``(是否通过, 耗时秒)``。"""
    print('=' * 72)
    print('▶ %s —— %s' % (step.name, step.desc))
    print('=' * 72)
    started = time.time()
    code = subprocess.call(
        step.cmd,
        cwd=str(BACKEND),
        env=_env(step.need_settings, settings_module),
    )
    elapsed = time.time() - started
    passed = code == 0
    print('--- %s：%s（退出码 %d，%.1fs）---'
          % (step.name, 'PASS' if passed else 'FAIL', code, elapsed))
    return passed, elapsed


def main():
    parser = argparse.ArgumentParser(
        description='后端本地闸门（迁移漂移 + pytest + 护栏）')
    parser.add_argument('--only', action='append', default=[],
                        help='只跑指定步骤（可重复）：django-check / '
                             'migration-drift / pytest / guard:<name>')
    parser.add_argument('--skip', action='append', default=[],
                        help='跳过指定步骤（可重复），同上')
    parser.add_argument('--settings', default='_moldx.settings',
                        help='DJANGO_SETTINGS_MODULE（仅 manage.py 与护栏用，'
                             '默认 %(_moldx.settings)s）')
    parser.add_argument('--fail-fast', action='store_true',
                        help='首个失败即停（默认跑完全部再汇总）')
    args = parser.parse_args()

    steps = _all_steps(args.settings)
    if args.only:
        steps = [s for s in steps
                 if any(s.name == o or s.name.startswith(o + ':')
                        for o in args.only)]
    if args.skip:
        steps = [s for s in steps
                 if not any(s.name == k or s.name.startswith(k + ':')
                            for k in args.skip)]
    if not steps:
        print('没有匹配的步骤（--only / --skip 过滤后为空）')
        return 2

    print('后端本地闸门 —— 共 %d 步' % len(steps))
    results = []
    for step in steps:
        passed, elapsed = _run(step, args.settings)
        results.append((step.name, passed, elapsed))
        if not passed and args.fail_fast:
            print('\n【--fail-fast】首个失败已停。')
            break

    print('\n' + '=' * 72)
    print('闸门汇总')
    print('=' * 72)
    failed = [name for name, ok, _ in results if not ok]
    for name, ok, elapsed in results:
        print('  %-4s %-32s %6.1fs' % ('PASS' if ok else 'FAIL', name, elapsed))
    if failed:
        print('\n失败步骤：%s' % '、'.join(failed))
        print('【注意】若失败原因为「本地库数据不完整」（缺工艺档案 / 设备设定上限），')
        print('  那是环境问题不是代码问题 —— 看报错栈落在哪一步再下结论。')
        return 1
    print('\n全部通过。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
