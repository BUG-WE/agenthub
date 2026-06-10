from backend.routers.agents import _normalize_saved_tool_names
from backend.services.tools import build_default_registry


def test_full_selection_saved_as_all_tools_for_llm_provider():
    all_names = build_default_registry().tool_names()

    assert _normalize_saved_tool_names("vllm", list(all_names)) is None


def test_partial_selection_stays_explicit():
    assert _normalize_saved_tool_names("vllm", ["artifact.read", "session.search"]) == [
        "artifact.read",
        "session.search",
    ]


def test_cli_provider_keeps_explicit_full_selection():
    all_names = build_default_registry().tool_names()

    # For CLI providers None means the restricted provider defaults, so a full
    # selection must stay explicit instead of being collapsed to None.
    assert _normalize_saved_tool_names("codex_cli", list(all_names)) == list(all_names)


def test_none_passes_through():
    assert _normalize_saved_tool_names("vllm", None) is None
