# 部署运维手册（v1.0.0）

本文档说明 **AI Testcase Generator v1.0.0** 的本地原生部署、Docker 容器化部署、安全规范与数据备份方法。

---

## 1. 本地原生部署（推荐）

### 系统要求
- 操作系统：Windows 10/11、macOS 或主流 Linux
- 工具：[uv](https://docs.astral.sh/uv/)（自动托管 Python 3.12 及所有锁定依赖，无需手动配置 Python）

### 启动步骤
- **Windows（CMD / PowerShell 通用）**：
  ```bat
  .\scripts\start.bat
  ```
- **macOS / Linux**：
  ```bash
  chmod +x scripts/start.sh
  ./scripts/start.sh
  ```

### 验证部署成功
访问 `http://127.0.0.1:8000/api/health`，预期返回：
```json
{
  "status": "ok",
  "version": "1.0.0",
  "env": "local"
}
```

---

## 2. Docker Compose 部署

```bash
docker compose up --build -d
```

- 默认映射宿主机端口 `8000`；
- 本地数据卷 `./data` 挂载至容器 `/app/data`，确保 SQLite 数据库持久化不丢失；
- 查看日志：`docker compose logs -f`。

---

## 3. 环境变量与安全规范

所有配置集中在项目根目录 `.env`（模板见 `.env.example`），也可直接在 Web 页面右上角 **「⚙ 模型配置」** 中热更新（自动写入 `.env` 且无需重启）：

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `APP_HOST` | `127.0.0.1` | 监听地址（容器部署改为 `0.0.0.0`） |
| `APP_PORT` | `8000` | 服务端口 |
| `DATABASE_URL` | `sqlite:///./data/app.db` | 数据库连接串（支持平滑迁移至 PostgreSQL） |
| `MAX_UPLOAD_SIZE_MB` | `10` | 需求文档最大上传大小 |
| `LLM_PROVIDER` | `local` | `local`（离线引擎）或 `openai_compatible` |
| `LLM_API_KEY` | 空 | 外部大模型密钥（日志与界面均脱敏，禁止提交到 Git） |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI 兼容接口地址 |
| `LLM_MODEL` | `gpt-4o-mini` | 主模型名称 |
| `LLM_FALLBACK_MODELS` | 空 | 逗号分隔的备用模型列表（主模型 429/503 时自动切换） |
| `LLM_TIMEOUT_SECONDS` | `120` | 流式单块读取超时（秒） |
| `LLM_MAX_RETRIES` | `1` | 瞬时错误退避重试次数 |
| `EXECUTION_TIMEOUT_SECONDS` | `30` | 隔离测试执行最大超时上限（秒） |

### 执行隔离安全机制
1. **人工审核门禁**：AI 生成或手动编辑后的测试套件默认处于 `Draft`，仅 `Approved` 且通过 AST 语法/静态/安全检查的代码允许执行。
2. **进程环境隔离**：`pytest` 执行与 Mutation Testing 均运行在独立临时目录，自动剥离 `API_KEY` / `SECRET` / `TOKEN` / `PASSWORD` 环境变量并强制执行超时限制。
3. **受控修复守卫**：自动修复前由 AST 守卫强制比对，禁止删减断言、禁止引入恒真断言或 `pytest.skip`/`xfail` 掩盖失败。

---

## 4. 数据备份与迁移

- **备份**：直接复制 `data/app.db` 即可完成全量项目、需求、测试点、用例、套件、执行记录、修复记录与变异报告备份。
- **迁移至 PostgreSQL**：安装驱动后将 `.env` 中 `DATABASE_URL` 修改为 `postgresql+psycopg://user:pass@host:5432/dbname` 并运行 `uv run ai-testcase-generator init-db`。

---

## 5. 发布前质量门禁

每次更新代码后执行统一质量门禁脚本：

```powershell
uv run python scripts/quality_check.py
```

必须全部通过：`uv sync --locked`、版本号一致性、`ruff`、`mypy`、`pytest --collect-only`、`pytest -v` 全量测试、以及端到端 `demo` 闭环演练。
