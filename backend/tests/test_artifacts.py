import unittest

from backend.services.artifacts import parse_agent_output


class ArtifactParserTests(unittest.TestCase):
    def test_shell_code_fences_stay_in_message_body(self):
        parsed = parse_agent_output(
            "常用命令：\n\n"
            "```bash\n"
            "git init\n"
            "```\n\n"
            "继续说明。"
        )

        self.assertIsNone(parsed.artifact)
        self.assertIn("```bash", parsed.content)
        self.assertIn("git init", parsed.content)

    def test_code_fence_with_filename_becomes_artifact(self):
        parsed = parse_agent_output(
            "生成文件：\n\n"
            "```python filename=app.py\n"
            "print('hi')\n"
            "```"
        )

        self.assertIsNotNone(parsed.artifact)
        self.assertEqual(parsed.artifact["type"], "code")
        self.assertEqual(parsed.artifact["filename"], "app.py")
        self.assertEqual(parsed.artifact["language"], "python")
        self.assertNotIn("print('hi')", parsed.content)

    def test_html_fence_still_becomes_preview_artifact(self):
        parsed = parse_agent_output(
            "预览：\n\n"
            "```html\n"
            "<!doctype html><html><body>Hello</body></html>\n"
            "```"
        )

        self.assertIsNotNone(parsed.artifact)
        self.assertEqual(parsed.artifact["type"], "html")
        self.assertEqual(parsed.artifact["filename"], "index.html")
        self.assertEqual(parsed.deployment["status"], "ready")


if __name__ == "__main__":
    unittest.main()
