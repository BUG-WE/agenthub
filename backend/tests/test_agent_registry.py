import unittest

from backend.agents.registry import get_agent


class AgentRegistryTests(unittest.TestCase):
    def test_orchestrator_uses_qwen_provider_by_default(self):
        orchestrator = get_agent("Orchestrator")

        self.assertIsNotNone(orchestrator)
        self.assertEqual(orchestrator.provider, "qwen")


if __name__ == "__main__":
    unittest.main()
