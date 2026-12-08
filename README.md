# AI Testcase Generator (v1.1.0)

[![Quality Gate CI](https://github.com/wtaoboy/ai-testcase-generator/actions/workflows/ci.yml/badge.svg)](https://github.com/wtaoboy/ai-testcase-generator/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Release](https://img.shields.io/badge/release-v1.1.0-brightgreen.svg)](https://github.com/wtaoboy/ai-testcase-generator/releases/tag/v1.1.0)

**AI 智能自动化测试设计与质量评估平台（完整本地可部署版）**

基于《AI 智能自动化测试设计与质量评估平台 PRD V1.0》持续演进至 **v1.1.0**，形成涵盖服务端与 Android 移动端的端到端可追溯测试闭环：

**需求解析 → 测试点分析 → 用例生成与质量评估 → 自动化代码生成（v0.7.0）→ 隔离执行与受控 AI 修复（v0.8.0）→ Mutation Testing 变异测试（v0.9.0）→ 综合报告中心与在线模型配置（v1.0.0）→ Android 自动化扩展（v1.1.0）**

---

## 核心功能模块（v1.1.0）

| 模块 | 核心能力 |
|---|---|
| **项目管理** | 多项目隔离、配置管理、级联删除与操作审计日志 |
| **多格式需求解析** | 支持 `.pdf` / `.docx` / `.xlsx` / `.csv` / `.txt` / `.md` 与文本粘贴，保留来源位置并自动标记歧义 |
| **AI 测试设计** | 10 大测试维度 + 7 种设计方法，结构化用例生成、版本管理、审核流转与 JSON/CSV/Excel 导出 |
| **用例质量与覆盖追溯** | 8 项静态质量检查、可解释评分、`需求 → 测试点 → 用例` 覆盖追溯矩阵 |
| **自动化代码生成 (v0.7.0)** | 支持真实源码单元测试（`unit_source`）与真实后端接口测试（`api_real`）双模式，内建语法/静态/安全门禁、交付前隔离预跑与人工审核 |
| **隔离执行与受控修复 (v0.8.0)** | 隔离目录 + 脱敏环境 + 超时控制、5 种执行范围、全链路反向追溯、AST 断言守卫与 Diff 审计重跑 |
| **Mutation Testing (v0.9.0)** | 6 大 AST 变异算子、基线行覆盖追踪、`Killed/Survived/Not Covered/Invalid` 分类、Mutation Score 与测试改进建议 |
| **报告中心与热配置 (v1.0.0)** | 6 大汇总报告、通过率/变异分趋势图、Markdown/JSON 报告导出、Web 模型配置热更新与连通性测试 |
| **Android 自动化扩展 (v1.1.0)** | ADB 设备发现与纳管、Android UI 层级 XML 分析与智能定位推荐、AI UI 测试步骤设计、Appium/UIAutomator2 双框架代码生成与执行、Logcat 日志与 Java/Native Crash/ANR 深度诊断、AI 自动化失败融合归因 |

---

## 快速启动

### Windows（CMD / PowerShell 通用，支持双击）

```bat
.\scripts\start.bat
```

### Linux / macOS

```bash
chmod +x scripts/start.sh
./scripts/start.sh
```

### Docker Compose

```bash
docker compose up --build -d
```

启动后访问：
- **Web 控制台**：http://127.0.0.1:8000 （右上角点击 **「⚙ 模型配置」** 可在线切换本地引擎 / Gemini / DeepSeek / 智谱 / 通义千问 / Ollama，免重启热生效）
- **Swagger API 文档**：http://127.0.0.1:8000/docs

---

## 文档与质量门禁

- 详细操作手册：[docs/USER_GUIDE.md](docs/USER_GUIDE.md)
- 部署与安全运维指南：[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)
- 版本变更记录：[CHANGELOG.md](CHANGELOG.md)

运行统一质量门禁（校验 `uv.lock`、版本一致性、`ruff`、`mypy`、`pytest` 全量测试与 v1.0.0 端到端 `demo`）：

```powershell
uv run python scripts/quality_check.py
```

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
