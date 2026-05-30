import unittest

from backend.agents.registry import LEGACY_ORCHESTRATOR_SYSTEM_PROMPT, get_agent


class AgentRegistryTests(unittest.TestCase):
    def test_orchestrator_uses_vllm_provider_by_default(self):
        orchestrator = get_agent("Orchestrator")

        self.assertIsNotNone(orchestrator)
        self.assertEqual(orchestrator.provider, "vllm")

    def test_orchestrator_uses_pm_prompt_and_keeps_legacy_prompt(self):
        orchestrator = get_agent("Orchestrator")

        self.assertIsNotNone(orchestrator)
        self.assertIn("project manager", orchestrator.system_prompt)
        self.assertIn("Return only one JSON object", orchestrator.system_prompt)
        self.assertIn("任务协调器", LEGACY_ORCHESTRATOR_SYSTEM_PROMPT)
        self.assertIn("请用中文回复，保持简洁专业。", LEGACY_ORCHESTRATOR_SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
