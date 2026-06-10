import unittest

from backend.agents import registry
from backend.agents.registry import LEGACY_ORCHESTRATOR_SYSTEM_PROMPT, CLI_DEFAULT_AGENTHUB_TOOLS, agent_meta_from_custom, get_agent
from backend.schemas import serialize_agent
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

    def test_custom_agent_serializes_command_path(self):
        class Agent:
            name = "Local Codex"
            avatar = "C"
            description = ""
            tags = []
            provider = "codex_cli"
            model = ""
            system_prompt = ""
            enabled = True
            group_chain = False
            api_base = ""
            api_key = ""
            command_path = "C:/Tools/codex.exe"
            tool_names = None

        payload = serialize_agent(agent_meta_from_custom(Agent()))

        self.assertEqual("C:/Tools/codex.exe", payload["commandPath"])
        self.assertEqual(CLI_DEFAULT_AGENTHUB_TOOLS, payload["toolNames"])
        self.assertTrue(payload["nativeCapabilities"])

    def test_cli_agent_defaults_to_limited_agenthub_tools_and_native_capabilities(self):
        agent = get_agent("Codex CLI")

        self.assertEqual(CLI_DEFAULT_AGENTHUB_TOOLS, agent.tool_names)
        payload = serialize_agent(agent)
        self.assertEqual(CLI_DEFAULT_AGENTHUB_TOOLS, payload["toolNames"])
        self.assertTrue(payload["nativeCapabilities"])


if __name__ == "__main__":
    unittest.main()
