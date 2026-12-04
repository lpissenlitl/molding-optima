"""服务层共用件 —— **被多条链路（初始化 / 优化）共用**的件。

按**角色**分组（对照 ``optimize_chain/`` 的按领域分组）：本目录的件被多条链路引用，
与「一个业务用例一个文件」的根目录平铺分开。

- ``param_limits`` —— 参数限值：**准备允许区间 + 校验参数**
  （**有配置则校验、没有配置则不校验**）；
- ``param_naming`` —— ORM 工艺字段的识别与中文标签；
- ``outside_fields`` —— **表外字段登记表**：规则库引用了、但工艺参数表没有的
  字段（注射位置 / 残留量 / 锁模力 / 下料口温度 / 模具温度 / 减压速度）
  ⇒ 登记「是什么 / 应用场景 / 接入状态 / 接入前提」，等需要使用时按表接入；
- ``param_precision`` —— 数值精度：各设定工艺参数保留几位小数
  （机台设定支持小数 ⇒ **统一 2 位**，不按字段分档）
  ⇒ 按档位把数值字段规整成对应小数位，**只规小数位、不改量级、不取整**；
- ``spec_extract`` —— 按 spec 契约把原始数据取成算法入参。

【注意】**依赖方向**：``param_limits`` / ``param_naming`` / ``param_precision``
**零算法层依赖**（不 import ``process.algorithms.*``）⇒ 限值域、命名域、精度域是
纯 service 层的公共底座；
只有 ``spec_extract`` 引算法层的 **spec 契约**（``algorithms.expert.specs`` /
``algorithms.fuzzy.specs``）—— 契约归算法层，取值归 service 层。
算法层不反向依赖本目录（``algorithms/fuzzy/examples/export_case.py`` 与
``run_demo.py`` 是开发期工具、已声明的例外）。

【注意】本包**不 re-export 任何模块**：包初始化期就 import 算法子包会拖重
离线 runner 的「不碰 service 层启动期」⇒ 调用方一律写**完整模块路径**。
"""
