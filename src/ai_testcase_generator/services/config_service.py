"""v1.0.0 Runtime LLM & execution config management with secret masking and hot-reload."""

from __future__ import annotations

import os
import time
from pathlib import Path

import httpx

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.schemas import (
    LLMConnectivityResult,
    RuntimeConfigRead,
    RuntimeConfigUpdate,
)
from ai_testcase_generator.infrastructure.ai_provider import create_ai_provider
from ai_testcase_generator.infrastructure.logging_utils import redact_secrets


class ConfigService:
    """Safely views, updates, persists (.env), and probes AI provider settings."""

    def __init__(self, env_file: Path | None = None) -> None:
        self.env_file = env_file or Path(".env")

    @staticmethod
    def mask_api_key(raw: str) -> str:
        val = raw.strip()
        if not val:
            return ""
        if len(val) <= 8:
            return "****"
        return f"{val[:4]}****{val[-4:]}"

    def get_runtime_config(self, settings: Settings | None = None) -> RuntimeConfigRead:
        cfg = settings or get_settings()
        provider = create_ai_provider(cfg)
        raw_key = cfg.llm_api_key.get_secret_value()
        return RuntimeConfigRead(
            llm_provider=cfg.llm_provider,
            llm_base_url=cfg.llm_base_url,
            llm_model=cfg.llm_model,
            llm_fallback_models=cfg.llm_fallback_models,
            llm_timeout_seconds=cfg.llm_timeout_seconds,
            llm_max_retries=cfg.llm_max_retries,
            execution_timeout_seconds=cfg.execution_timeout_seconds,
            has_api_key=cfg.has_api_key(),
            api_key_masked=self.mask_api_key(raw_key),
            active_provider=provider.provider_name,
        )

    def _persist_env_updates(self, updates: dict[str, str]) -> None:
        lines: list[str] = []
        if self.env_file.exists():
            lines = self.env_file.read_text(encoding="utf-8").splitlines()

        updated_keys: set[str] = set()
        new_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key, _, _ = stripped.partition("=")
                key = key.strip()
                if key in updates:
                    new_lines.append(f"{key}={updates[key]}")
                    updated_keys.add(key)
                    continue
            new_lines.append(line)

        for key, value in updates.items():
            if key not in updated_keys:
                new_lines.append(f"{key}={value}")

        self.env_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    def update_runtime_config(self, payload: RuntimeConfigUpdate) -> RuntimeConfigRead:
        updates: dict[str, str] = {}
        mapping = {
            "llm_provider": "LLM_PROVIDER",
            "llm_api_key": "LLM_API_KEY",
            "llm_base_url": "LLM_BASE_URL",
            "llm_model": "LLM_MODEL",
            "llm_fallback_models": "LLM_FALLBACK_MODELS",
            "llm_timeout_seconds": "LLM_TIMEOUT_SECONDS",
            "llm_max_retries": "LLM_MAX_RETRIES",
            "execution_timeout_seconds": "EXECUTION_TIMEOUT_SECONDS",
        }
        data = payload.model_dump(exclude_unset=True)
        for field_name, env_key in mapping.items():
            if field_name not in data or data[field_name] is None:
                continue
            val = str(data[field_name]).strip()
            # Keep existing key if user left API key blank during other edits
            if field_name == "llm_api_key" and val == "":
                continue
            updates[env_key] = val

        if updates:
            self._persist_env_updates(updates)
            for k, v in updates.items():
                os.environ[k] = v
            get_settings.cache_clear()

        return self.get_runtime_config(get_settings())

    def test_connectivity(self, settings: Settings | None = None) -> LLMConnectivityResult:
        cfg = settings or get_settings()
        t0 = time.perf_counter()
        if cfg.llm_provider.lower() != "openai_compatible":
            return LLMConnectivityResult(
                ok=True,
                provider="local-rule-engine",
                model_tested="local-rule-engine",
                latency_ms=int((time.perf_counter() - t0) * 1000),
                message="当前为内置本地规则引擎（离线模式），无需外部网络连接。",
            )
        api_key = cfg.llm_api_key.get_secret_value().strip()
        if not api_key:
            return LLMConnectivityResult(
                ok=False,
                provider="openai_compatible",
                model_tested=cfg.llm_model,
                latency_ms=int((time.perf_counter() - t0) * 1000),
                message="未配置 LLM_API_KEY，请先填写 API Key 后再测试。",
            )

        url = f"{cfg.llm_base_url.rstrip('/')}/chat/completions"
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": cfg.llm_model,
                        "messages": [{"role": "user", "content": "reply ok"}],
                        "max_tokens": 5,
                    },
                )
            latency = int((time.perf_counter() - t0) * 1000)
            if resp.status_code == 200:
                return LLMConnectivityResult(
                    ok=True,
                    provider=f"openai-compatible:{cfg.llm_model}",
                    model_tested=cfg.llm_model,
                    latency_ms=latency,
                    message=f"模型 {cfg.llm_model} 连通性测试通过（HTTP 200，耗时 {latency} ms）。",
                )
            err_body = redact_secrets(resp.text[:180])
            return LLMConnectivityResult(
                ok=False,
                provider=f"openai-compatible:{cfg.llm_model}",
                model_tested=cfg.llm_model,
                latency_ms=latency,
                message=f"模型返回 HTTP {resp.status_code}: {err_body}",
            )
        except Exception as exc:
            latency = int((time.perf_counter() - t0) * 1000)
            return LLMConnectivityResult(
                ok=False,
                provider=f"openai-compatible:{cfg.llm_model}",
                model_tested=cfg.llm_model,
                latency_ms=latency,
                message=redact_secrets(f"连接异常: {type(exc).__name__}: {exc}")[:200],
            )
