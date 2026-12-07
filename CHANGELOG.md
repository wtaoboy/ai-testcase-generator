# Changelog

## v1.0.0 - 2026-12-07

### Added (v0.9.0 Mutation Testing + v1.0.0 完整测试平台)
- **v0.9.0 Mutation Testing 变异测试引擎**：
  - 新增 `MutationService` 与 `MutationTaskORM` / `MutantResultORM`，支持全部 6 大 AST 变异算子（算术运算符替换、比较运算符替换、布尔逻辑替换、条件判断修改、常量替换、返回值替换）。
  - 基线测试阶段通过 `sys.settrace` 采集精确行覆盖与覆盖用例映射，自动区分 `Killed` / `Survived` / `Error` / `Timeout` / `Not Covered` / `Invalid`，明确统计并展示排除原因与 `Mutation Score`。
  - 针对每个存活变异与未覆盖代码行生成可落地的测试改进建议，内置“优惠券校验模块”一键演练模板。
- **v1.0.0 完整测试平台能力**：
  - **报告中心与趋势分析**：统一汇总 6 大核心报告（需求分析、测试设计、用例质量、需求覆盖、自动化执行、Mutation 有效性）及测试通过率、Mutation Score、自动修复成功率趋势，支持一键导出综合 **Markdown / JSON** 质量报告。
  - **在线系统配置热更新**：新增 `GET/PUT /api/config/llm` 与 `POST /api/config/llm/test` 接口及 Web 顶部「⚙ 模型配置」弹窗，支持 API Key 脱敏显示、备用模型列表（`LLM_FALLBACK_MODELS`）故障转移、连通性探测与免重启热生效。
  - **AI 真实业务代码生成与流式传输**：接入 SSE 流式调用、`pytest + httpx` 双模式接口契约测试生成与精细化 AST 安全门禁。
  - **完整文档与发布质量门禁**：新增 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) 部署运维手册，升级 [docs/USER_GUIDE.md](docs/USER_GUIDE.md) 与端到端 `demo` 全链路演练。

## v0.8.0 - 2026-12-07

### Added (v0.7.0 + v0.8.0)
- **v0.7.0 自动化代码生成与持久化套件管理**：Fixture、参数化、数据与逻辑分离、语法/静态/安全三重门禁与人工审核流转。
- **v0.8.0 隔离测试执行与受控 AI 修复**：独立隔离目录执行、超时强杀、JUnit 解析、全链路反向追溯、AST 断言保护守卫、Unified Diff 与修复后自动重跑。

## v0.6.0 - 2026-12-07

### Added
- 分层架构初始化、项目管理、多格式需求解析（PDF/DOCX/XLSX/CSV/TXT/MD）、AI 测试设计与 8 项静态质量检查、需求覆盖追溯矩阵与 JSON/CSV/Excel 导出。
