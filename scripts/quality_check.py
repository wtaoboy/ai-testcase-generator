"""Unified quality gate script aligned with PRD Section 10."""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_step(title: str, cmd: list[str]) -> None:
    print(f"\n=== [GATE] {title} ===")
    print("+", " ".join(cmd))
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        print(f"[FAILED] {title} (exit={result.returncode})")
        sys.exit(result.returncode)
    print(f"[PASSED] {title}")


def check_version_consistency() -> None:
    print("\n=== [GATE] 版本一致性检查 ===")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]

    init_text = (ROOT / "src" / "ai_testcase_generator" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', init_text)
    assert m and m.group(1) == version, f"__init__.py 版本不一致: expected {version}"

    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"v{version}" in readme_text, f"README.md 未包含当前版本 v{version}"

    lock_text = (ROOT / "uv.lock").read_text(encoding="utf-8")
    assert f'name = "ai-testcase-generator"\nversion = "{version}"' in lock_text, (
        f"uv.lock 版本不一致: expected {version}"
    )
    print(f"[PASSED] 版本一致: v{version}")


def main() -> int:
    run_step("依赖锁校验 (uv sync --locked)", ["uv", "sync", "--locked"])
    check_version_consistency()
    run_step("Ruff 静态检查", ["uv", "run", "ruff", "check", "src", "tests", "scripts"])
    run_step("Mypy 类型检查", ["uv", "run", "mypy", "src"])
    run_step("Pytest 测试收集", ["uv", "run", "pytest", "--collect-only"])
    run_step("Pytest 全量测试套件", ["uv", "run", "pytest", "-v"])
    run_step("端到端本地 Demo 验证", ["uv", "run", "ai-testcase-generator", "demo"])
    print("\nALL QUALITY GATES PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
