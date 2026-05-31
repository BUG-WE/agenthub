import unittest

from backend.agents.registry import LEGACY_ORCHESTRATOR_SYSTEM_PROMPT, get_agent


class AgentRegistryTests(unittest.TestCase):
    def test_orchestrator_uses_vllm_provider_by_default(self):
        orchestrator = get_agent("Orchestrator")

        self.assertIsNotNone(orchestrator)
        self.assertEqual(orchestrator.provider, "vllm")

    def test_orchestrator_pm_prompt_is_dynamic_and_legacy_prompt_remains(self):
        orchestrator = get_agent("Orchestrator")

        self.assertIsNotNone(orchestrator)
        self.assertEqual("", orchestrator.system_prompt)
        self.assertIn("任务协调器", LEGACY_ORCHESTRATOR_SYSTEM_PROMPT)
        self.assertIn("请用中文回复，保持简洁专业。", LEGACY_ORCHESTRATOR_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
