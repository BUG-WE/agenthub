import unittest

from backend.agents import registry
from backend.agents.registry import LEGACY_ORCHESTRATOR_SYSTEM_PROMPT, get_agent
from backend.services.pm.prompts.router import build_router_system_prompt
from backend.services.pm.prompts.task_graph import build_task_graph_system_prompt


class AgentRegistryTests(unittest.TestCase):
    def test_orchestrator_uses_vllm_provider_by_default(self):
        orchestrator = get_agent("Orchestrator")

        self.assertIsNotNone(orchestrator)
        self.assertEqual(orchestrator.provider, "vllm")

    def test_registry_only_keeps_legacy_orchestrator_prompt(self):
        orchestrator = get_agent("Orchestrator")

        self.assertIsNotNone(orchestrator)
        self.assertEqual("", orchestrator.system_prompt)
        self.assertFalse(hasattr(registry, "PM_ORCHESTRATOR_SYSTEM_PROMPT"))
        self.assertIn("任务协调器", LEGACY_ORCHESTRATOR_SYSTEM_PROMPT)
        self.assertIn("请用中文回复，保持简洁专业。", LEGACY_ORCHESTRATOR_SYSTEM_PROMPT)

    def test_pm_prompts_live_under_pm_prompt_builders(self):
        self.assertIn("task graph compiler", build_task_graph_system_prompt())
        self.assertIn(
            "Current group member profiles",
            build_router_system_prompt([{"name": "Qwen", "tags": ["翻译"], "description": ""}]),
        )


if __name__ == "__main__":
    unittest.main()
