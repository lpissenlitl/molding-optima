# molding-optima · 智能工艺系统

> 面向**注射成型工艺**领域的智能工艺优化系统。

**核心使命**：

> 1. **辅助工艺人员设置工艺参数**（从零开始 → 基于规则推荐）
> 2. **缺陷出现后自动调整工艺参数**（人工排查 → 标记缺陷即得建议）

---

## 🏗 架构概览

```
molding-optima/
├── backend/                # Django 5.2 + DRF 后端
│   ├── _moldx/             # Django 脚手架（settings/urls/wsgi）
│   ├── extensions/         # 公共扩展（异常/schema/视图基类）
│   ├── utils/              # 通用工具
│   ├── identity/           # 用户管理（用户/组织/角色）
│   ├── masterdata/         # 基础数据（模具/材料/设备）
│   ├── process/            # 工艺管理（工艺参数/优化引擎/调模/规则）
│   ├── filecenter/         # 文件中心
│   ├── reporting/          # 报表
│   ├── analytic/           # 统计分析（仪表盘）
│   └── bootstrap/          # 初始化脚本
│
├── frontend/               # Vue 3 + Vite 5 + TS 前端
│   ├── src/
│   │   ├── api/            # API 封装
│   │   ├── styles/         # 全局样式（五层架构）
│   │   ├── views/          # 业务页面
│   │   └── ...
│   └── README.md           # 前端详细文档
│
└── architecture.md         # 架构文档（含 ADR）
```

> 详见 [architecture.md](./architecture.md)（架构决策与模块划分）

---

## 🚀 快速开始

### 后端

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

# 使用 pip-tools 双文件依赖管理：
#   requirements.in      = 顶层依赖（手工维护）
#   requirements.txt     = lock file（pip-compile 生成；**生产装这个**）
#   requirements-dev.in  = 开发额外依赖（引用 requirements.in + pytest）
#   requirements-dev.txt = 开发 lock file
pip install pip-tools
pip-sync requirements.txt requirements-dev.txt   # 开发/测试环境装全套

# 本地环境变量（可选）：复制模板后按需修改
cp .env.example .env              # Windows: Copy-Item .env.example .env

# 数据库迁移
python manage.py migrate

# 创建超级用户
python manage.py createsuperuser

# 启动开发服务器（默认端口 8200）
python manage.py runserver 0.0.0.0:8200
```

> **依赖管理**（pip-tools）：
> - 加新包：编辑 `requirements.in` → `pip-compile requirements.in` → `pip-sync`
> - 升级包：`pip-compile --upgrade-package <name>` in requirements.in` → `pip-sync`
> - **开发/测试环境**装 `requirements-dev.txt`（含 pytest）；**生产**只装 `requirements.txt`（不带测试框架）
> - 生产部署（Linux）：`pip install -r requirements.txt` + `pip install 'uwsgi>=2.0.21'`（uwsgi 不进 lock file，部署层单独处理）
>
> **配置分层**（`backend/_moldx/settings/`）：
> - `base.py` = 所有环境一致的值；`dev.py` = 开发便利（`DEBUG=True`、宽松域名、读 `.env`）；`prod.py` = 生产收紧（密钥必填、**缺失即崩**）
> - 运行环境由环境变量 `DJANGO_ENV` 决定（缺省 `development`）；**模块路径恒为 `_moldx.settings`**
> - 生产环境**不读 `.env` 文件** —— 值由 systemd `EnvironmentFile` / `docker --env-file` / 平台 Secret 注入进程环境
> - 生产必填变量：`SECRET_KEY`、`TENANT_TOKEN_SECRET`、`ALLOWED_HOSTS`、`DB_HOST`、`DB_NAME`、`DB_USER`、`DB_PASSWORD`（清单见 `backend/.env.example`）
>
> **镜像源配置**（如需国内镜像加速）：
> - pip 全局配置位置：`C:\Users\<user>\pip\pip.ini`（Windows）或 `~/.config/pip/pip.conf`（Linux）
> - 配置示例：`global.index-url = https://mirrors.aliyun.com/pypi/simple/`
> - pip-compile 默认会把 `index-url` 写入生成的 lock file。加 `--no-emit-index-url` 开关让 `requirements.txt` 保持纯依赖列表（推荐）。

### 前端

```bash
cd frontend
npm install
npm run dev  # 默认端口 9527，自动代理 /api → 8200
```

启动后访问 http://localhost:9527/

---

## 🛠 技术栈

### 后端
- **Python** 3.11
- **Django** 5.2
- **Django REST Framework**
- **MySQL**（单库，与 molding-expert 主线对齐）
- **Pydantic**（Schema 校验）

### 前端
- **Vue 3** + **Vite 5** + **TypeScript**
- **Pinia**（状态）+ **Vue Router 4**（路由）
- **Element Plus**（UI 库，CSS 变量驱动主题）
- **SCSS**（设计令牌 + Mixin，详见 [frontend/README.md](./frontend/README.md)）

---

## 📦 业务模块

| 模块 | 后端 app | 前端目录 | 职责 |
|---|---|---|---|
| **用户管理** | `identity/` | `views/identity/` | 用户/组织/角色权限 |
| **基础数据** | `masterdata/` | `views/masterdata/` | 模具/材料/设备 |
| **工艺管理** | `process/` | `views/process/` | 工艺参数/优化引擎/调模/规则（各算法落地状态见 architecture.md §3.6）|
| **文件中心** | `filecenter/` | （融入各模块）| 文件上传/下载 |
| **报表** | `reporting/` | （融入工艺模块）| 工艺参数 / 列表数据 Excel 导出 |
| **初始化** | `bootstrap/` | - | 数据库初始化/字典/默认账号 |

---

## 📥 模具 Excel 导入 / 导出

模具是多层嵌套结构（模具 → 浇注系统 → 型腔 → 浇口），现场常见「离线填表 → 批量入库」的诉求。
因此提供**后端生成模板**的导入导出能力，入口在**模具列表页**（弹窗式，不占页面布局）。

**工作流**

1. 列表页点「导入模具」→ 弹窗里「下载模板」
2. 离线填表（枚举字段从下拉里选中文，模板已逐格挂 Excel 下拉）
3. 回系统「上传并校验」→ 逐项校验；不通过会给出逐条错误（定位到模块块 / 行号 / 字段），并可**下载错误清单**
4. 校验通过后「确认导入」→ 服务端重新解析原文件后事务入库

**模板结构（1 张数据表 + 填写说明 + 枚举字典）**

一个模具一张工作表，表内按**模块块**分段：每块首行是标记行（如 `【浇注系统 1】`），块内每行一个字段
（A 列 = 字段名，勿改动；B 列 = 填写值）。层次直接写在标记行里，**不需要手填任何关联键**：

```
【模具基本信息】   ← 顶层模块，无路径
【冷却系统】       ← 顶层模块，无路径
【顶出系统】       ← 顶层模块，无路径
【浇注系统 1】     ← 第 1 射（路径 1 段）
【型腔 1-1】       ← 第 1 射的第 1 个型腔（路径 2 段）
【浇口 1-1-1】     ← 第 1 射第 1 型腔的第 1 个浇口（路径 3 段）
```

| 模块块 | 基数 | 层次路径段数 |
|---|---|---|
| 模具基本信息 | 1（一次只导入一个模具）| 无 |
| 冷却系统 / 顶出系统 | 0..1 | 无 |
| 浇注系统 | 0..N | 1（射）|
| 型腔 | 0..N | 2（射-型腔）|
| 浇口 | 0..N | 3（射-型腔-浇口）|

**加更多射 / 型腔 / 浇口**：把对应块（含标记行与字段行）整块复制一份，只改标记里的序号
（`【浇注系统 1】` → `【浇注系统 2】`）。下拉与格式随复制一起带走。空块会被自动跳过。

**导出**：模具列表行操作「导出」→ 导出当前模具的 Excel，**与模板同构** ⇒ 改完可原样导回。

**导入模式**：`create`（默认，编号已存在即报错）/ `update`（编号已存在则覆盖更新，对应「导出→改→导回」）。

**端点**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/molds/actions/import-template/` | 下载导入模板 |
| GET | `/api/molds/actions/export/<mold_id>/` | 导出单模具详情 |
| POST | `/api/molds/actions/import-validate/` | 上传校验（不写库），返回 `import_id` 或错误清单 |
| POST | `/api/molds/actions/import-commit/` | 确认导入（重新解析后事务入库）|

> 列规范（单一真理源）见 `backend/masterdata/services/excel/mold_excel_spec.py`，
> 实现见 `backend/masterdata/services/excel/mold_excel_service.py`，
> 护栏见 `backend/tests/pytest/test_mold_excel.py` 与 `test_mold_excel_views.py`。

---

## 📊 批量模具 Excel 导入 / 导出（宽表）

上一节的块状模板一次导一套模具，适合单套精填；现场还有「一次录几十套」的诉求，
因此另提供一套**宽表（批量）**格式：**一张工作表放多套模具**，入口在模具列表页工具栏的
「批量导入」/「批量导出」。

> 两套格式**并存**，各有解析器：块状 = 层次用标记行显式表达；宽表 = 层次由列分组隐含表达。

**两条核心规则（导出与解析互为镜像）**

1. **列**：横向一次铺开全部 116 个字段，按 6 个列组顺序固定：

   | 列组 | 列数 | 基数 | 填写时机 |
   |---|---|---|---|
   | 模具 | 45 | 1（每套模具一行开始）| 换一套模具时重新填（模具编号必填且公司内唯一）|
   | 冷却 | 16 | 0..1 | 与模具 1:1，只在该套模具的第一行填一次 |
   | 顶出 | 11 | 0..1 | 同上 |
   | 浇注 | 20 | 0..N | 一「射」一组；换射时重新填，同一射的后续行留空表示沿用 |
   | 型腔 | 11 | 0..N | 换型腔时重新填，同一型腔的后续行留空表示沿用 |
   | 浇口 | 13 | 0..N | 换浇口时重新填；同一型腔的多个浇口，除第一行外只填浇口组 |

   表头文本 = **「组前缀-字段名」**（如 `模具-模具编号`、`浇口-浇口形状`）。前缀用于消除同名字段歧义：
   模具有「型腔数量」，型腔也有「型腔数量」，不加前缀无法区分。加前缀后表头仍是**普通数据行**，
   可直接用 Excel 的筛选 / 排序 / 冻结窗格。

2. **行**：一行代表一个叶子实体。从粗到细逐组扫描，**某组出现非空值 = 切换到该层的新实例**，
   细一级的组留空 = **沿用上一行的父级**。所以父级字段只在切换时填一次，续行只补更细的字段，
   **不需要手打任何关联键**。

**分层补充示例**（1 射 2 型腔，型腔 1 有 5 浇口、型腔 2 有 3 浇口）：

| 模具-模具编号 | 模具-模具名称 | 浇注-流道类型 | 型腔-制品名称 | 浇口-浇口形状 | 含义 |
|---|---|---|---|---|---|
| M-001 | 模具A | 全冷流道 | 外壳 | 矩形截面 | 第 1 行：完整 1-1-1 |
|  |  |  |  | 圆形截面 | 第 2 行：只补浇口 |
|  |  |  |  | 矩形截面 | 第 3 行：只补浇口 |
|  |  |  | 内框 | 矩形截面 | 第 4 行：换型腔（浇注列留空 ⇒ 同一射）|
|  |  |  |  | 圆形截面 | 第 5 行：只补浇口 |
| M-002 | 模具B | 全热流道 | 外壳 | 圆形截面 | 第 6 行：换模具 |

> **不需要额外的标记行**：行本身就是记录，层次由「列分组」隐含表达。

**导出**：列表页「批量导出」→ 选中则导出选中的，未选中则导出全部（上限 1000 套）。
导出格式与批量模板**同构** ⇒ 改完可原样导回（对应 `update` 模式）。

**表头严格校验**：未知表头 / 缺失列都会直接报错并拒绝导入（列名写错或删列会造成「值静默落错列」，
宁可让用户回模板重填，也不静默丢数据）。

**端点**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/molds/actions/import-template/batch/` | 下载批量导入模板（宽表）|
| GET | `/api/molds/actions/export/batch/` | 批量导出（`?mold_ids=1,2` 可选，默认全部）|
| POST | `/api/molds/actions/import-validate/batch/` | 上传校验（不写库），返回 `import_id` 或错误清单 |
| POST | `/api/molds/actions/import-commit/batch/` | 确认导入（重新解析后事务入库）|

> 宽表列规范（单一真理源）见 `backend/masterdata/services/excel/mold_excel_batch_spec.py`，
> 实现见 `backend/masterdata/services/excel/mold_excel_batch_service.py`，
> 两套格式共用的底层（枚举映射 / 模型反射 / 单元格解析 / 错误构造）见 `excel/mold_excel_common.py`，
> 护栏见 `backend/tests/pytest/test_mold_excel_batch.py` 与 `test_mold_excel_batch_views.py`。

---

## 🎯 项目边界（明确不做什么）

- ❌ **不替代工艺师最终决策**（系统建议，决策权在人）
- ❌ **不做实时闭环控制**（不直连注塑机）
- ❌ **不做生产排程/设备监控/模流仿真/试模管理**（与 molding-expert 业务边界对齐）

---

## 🔗 与上游系统关系

`molding-optima` 是 `molding-expert` 的独立子模块：

- **数据契约一致**：通过同一份后端 API 契约对齐
- **技术栈独立**：molding-optima（Vue 3 + Django 5.2）与 molding-expert（Vue 2 + Django 5.2）各自演进
- **不强制融合**：独立共存是长期状态

详见 [architecture.md §6 与上游系统的关系](./architecture.md#六架构演进路线)

---

## 📚 文档索引

| 文档 | 用途 |
|---|---|
| [architecture.md](./architecture.md) | **架构文档**（模块划分 + ADR 决策记录 + 算法落地状态）|
| [code-comment-standard.md](./code-comment-standard.md) | **代码注释规范**（注释的唯一真相源，写/评/清理注释均以此为准）|
| [frontend/README.md](./frontend/README.md) | 前端详细文档 |

---

## 📝 版本

**当前版本**：v0.6
**最后更新**：2026-11-04