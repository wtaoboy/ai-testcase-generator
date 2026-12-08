# Changelog

## v1.1.0 - 2026-12-08

### Added (Android 自动化扩展)
- **ADB 设备管理**：新增 `AdbClient` 与 `AndroidDeviceService`，支持 ADB/Appium/UIAutomator2 环境预检、本地设备自动扫描（型号/系统版本/API/分辨率/电量/前台 Activity）、离线设备登记、安全命令执行（启动 Activity、清数据、抓取 UI XML、采集 Logcat）与严格命令注入防线。
- **Android 页面结构分析**：新增 `AndroidPageService`，支持解析 UIAutomator XML 层级树（内建 XXE 安全拦截）、控件角色推断、多定位器稳定度评分推荐（`resource-id` > `accessibility_id` > `UiSelector` > `text` > `xpath`）及可测试性/无障碍缺陷提醒。
- **UI 测试步骤设计**：新增 `AndroidUIService.design_ui_flow`，基于页面控件自动设计结构化 UI 交互步骤流（含正向与异常前置校验），支持本地离线引擎与外部 LLM 增强。
- **UI 自动化代码生成**：支持一键生成 **Appium (UIAutomator2)** 与 **UIAutomator2 (Python)** 双框架 pytest 自动化脚本，内建语法/静态/安全门禁与人工审核流转。
- **Appium / UIAutomator2 执行**：新增 `AndroidExecutionService`，支持 `Dry-Run`（语法门禁 + 页面 XML 定位符一致性预检）、`Appium` 与 `UIAutomator2` 隔离执行、JUnit 解析与执行后自动关联 Logcat 崩溃/ANR 统计。
- **Logcat 日志与崩溃/ANR 分析**：新增 `AndroidLogService`，支持 `threadtime`/`brief`/`time` 多格式解析、级别与高频错误 Tag 聚合、网络与权限异常识别，以及 **Java Fatal Exception**、**Native Crash (SIGSEGV/SIGABRT)** 与 **ANR** 堆栈指纹提取和修复建议。
- **AI 自动化失败分析**：融合执行报错、页面层级 XML 与 Logcat 崩溃/ANR 证据，精准归因 `APP_CRASH` / `APP_ANR` / `LOCATOR_NOT_FOUND`（含相近 `resource-id` 推荐）/ `PERMISSION_OR_POPUP` / `TIMEOUT_WAIT` / `ENVIRONMENT_ERROR` / `ASSERTION_MISMATCH`。
- **Web 控制台、报告中心与 CLI 演练**：新增「Android 自动化」6 子页签工作台、示例文件（`samples/android_login_hierarchy.xml`、`samples/android_sample_logcat.log`）、报告中心 Android 汇总模块及 `demo` 全链路演练。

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
