from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ModelCapabilities:
    provider: str = ""
    model: str = ""
    context_window: int | None = None
    max_inline_chars: int = 24_000
    supports_images: bool = False
    supports_documents: bool = False
    supports_native_files: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def infer_model_capabilities(agent: Any | None, *, agent_name: str = "") -> ModelCapabilities:
    provider = _attr(agent, "provider", "") or ""
    model = _attr(agent, "model", "") or ""
    if not provider and agent_name:
        provider = agent_name
    provider_key = str(provider).strip().lower()
    model_key = str(model).strip().lower()

    context_window = _known_context_window(provider_key, model_key)
    supports_images = _supports_images(provider_key, model_key)
    supports_documents = _supports_documents(provider_key, model_key)
    supports_native_files = _supports_native_files(provider_key, model_key)
    max_inline_chars = _max_inline_chars(provider_key, model_key, context_window)

    return ModelCapabilities(
        provider=provider_key,
        model=str(model or ""),
        context_window=context_window,
        max_inline_chars=max_inline_chars,
        supports_images=supports_images,
        supports_documents=supports_documents,
        supports_native_files=supports_native_files,
    )


def _attr(source: Any | None, key: str, default: Any = "") -> Any:
    if source is None:
        return default
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def _known_context_window(provider: str, model: str) -> int | None:
    text = f"{provider} {model}"
    if "gemini-1.5" in text or "gemini-2" in text:
        return 1_000_000
    if "claude" in text:
        return 200_000
    if "gpt-4.1" in text:
        return 1_000_000
    if "gpt-4o" in text or "o3" in text or "o4" in text:
        return 128_000
    if "qwen-long" in text or "qwen-max-longcontext" in text:
        return 1_000_000
    if "qwen" in text:
        return 128_000
    if "deepseek" in text:
        return 64_000
    if provider in {"openai", "anthropic", "gemini"}:
        return 128_000
    if provider == "vllm":
        return 32_000
    if provider == "openai_compatible":
        return 16_000
    if provider.endswith("_cli"):
        return 64_000
    return None


def _supports_images(provider: str, model: str) -> bool:
    text = f"{provider} {model}"
    return (
        "vision" in text
        or "gpt-4o" in text
        or "gpt-4.1" in text
        or "claude" in text
        or "gemini" in text
        or "qwen-vl" in text
        or "qwen2.5-vl" in text
    )


def _supports_documents(provider: str, model: str) -> bool:
    text = f"{provider} {model}"
    return (
        "claude" in text
        or "gemini" in text
        or "gpt-4.1" in text
        or "gpt-4o" in text
        or provider in {"openai", "anthropic"}
    )


def _supports_native_files(provider: str, model: str) -> bool:
    text = f"{provider} {model}"
    return (
        "gemini" in text
        or "claude" in text
        or "gpt-4.1" in text
        or provider in {"openai", "anthropic"}
    )


def _max_inline_chars(provider: str, model: str, context_window: int | None) -> int:
    text = f"{provider} {model}"
    if "gemini" in text or "gpt-4.1" in text or "qwen-long" in text:
        return 240_000
    if context_window and context_window >= 200_000:
        return 120_000
    if context_window and context_window >= 128_000:
        return 72_000
    if provider.endswith("_cli"):
        return 48_000
    if provider == "openai_compatible":
        return 6_000
    if context_window and context_window <= 16_000:
        return 6_000
    if context_window and context_window <= 32_000:
        return 10_000
    return 24_000
