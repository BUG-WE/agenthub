import unittest

from backend.services.artifacts import content_with_artifact_context, parse_agent_output, stream_agent_output
from backend.services.artifacts import ARTIFACT_SYSTEM_PROMPT


class ArtifactParserTests(unittest.TestCase):
    def test_large_artifact_context_uses_preview_and_read_hint(self):
        body = "\n".join(f"line_{index} = {index}" for index in range(1, 1000))
        content = content_with_artifact_context(
            "created",
            {
                "id": "code-large",
                "type": "code",
                "filename": "large.py",
                "language": "python",
                "code": body,
            },
        )

        self.assertIn("content_preview", content)
        self.assertIn("content_truncated", content)
        self.assertIn("artifact.read", content)
        self.assertLess(len(content), len(body))

    def test_artifact_prompt_keeps_existing_identity_for_follow_up_edits(self):
        self.assertIn("keep the original artifact `filename` and `id`", ARTIFACT_SYSTEM_PROMPT)
        self.assertIn("MUST include", ARTIFACT_SYSTEM_PROMPT)
        self.assertIn("complete updated artifact block", ARTIFACT_SYSTEM_PROMPT)
        self.assertIn("MUST call", ARTIFACT_SYSTEM_PROMPT)
        self.assertIn("Do not reconstruct", ARTIFACT_SYSTEM_PROMPT)
        self.assertIn("separate version", ARTIFACT_SYSTEM_PROMPT)
        self.assertIn("already present", ARTIFACT_SYSTEM_PROMPT)
        self.assertIn("filename", ARTIFACT_SYSTEM_PROMPT)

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

    def test_unclosed_agenthub_artifact_fence_becomes_artifact(self):
        parsed = parse_agent_output(
            "done\n\n"
            "```agenthub-artifact\n"
            '{"type":"html","title":"Preview","filename":"index.html","language":"html","code":"<!doctype html><html><body>Hello</body></html>"}'
        )

        self.assertIsNotNone(parsed.artifact)
        self.assertEqual(parsed.artifact["type"], "html")
        self.assertEqual(parsed.artifact["filename"], "index.html")
        self.assertNotIn("agenthub-artifact", parsed.content)
        self.assertNotIn("<!doctype", parsed.content)

    def test_artifact_only_reply_gets_descriptive_placeholder(self):
        parsed = parse_agent_output(
            "```agenthub-artifact\n"
            '{"type":"html","title":"Login","filename":"index.html","language":"html","code":"<!doctype html><html><body>Hello</body></html>"}\n'
            "```"
        )

        self.assertIsNotNone(parsed.artifact)
        self.assertIn("index.html", parsed.content)
        self.assertIn("预览", parsed.content)

    def test_truncated_agenthub_artifact_fence_is_hidden(self):
        parsed = parse_agent_output(
            "done\n\n"
            "```agenthub-artifact\n"
            '{"type":"html","title":"Preview","filename":"index.html","language":"html","code":"<!doctype html><html><style>body {'
        )

        self.assertIsNone(parsed.artifact)
        self.assertIn("产物输出被截断", parsed.content)
        self.assertNotIn("agenthub-artifact", parsed.content)
        self.assertNotIn("<!doctype", parsed.content)


class ArtifactStreamTests(unittest.TestCase):
    def test_plain_code_fence_streams_normally(self):
        streamed = stream_agent_output(
            "常用命令：\n\n"
            "```bash\n"
            "git init\n"
            "```"
        )

        self.assertIsNone(streamed.task_status)
        self.assertIn("git init", streamed.content)

    def test_open_html_fence_is_hidden_while_streaming(self):
        streamed = stream_agent_output(
            "预览：\n\n"
            "```html\n"
            "<!doctype html><html><body>Hello"
        )

        self.assertNotIn("<!doctype", streamed.content)
        self.assertEqual(streamed.content, "预览：")
        self.assertEqual(streamed.task_status["kind"], "artifact_generation")
        self.assertEqual(streamed.task_status["artifactType"], "html")
        self.assertEqual(streamed.task_status["action"], "正在创建")
        self.assertEqual(streamed.task_status["filename"], "index.html")
        self.assertEqual(streamed.task_status["additions"], 1)
        self.assertEqual(streamed.task_status["deletions"], 0)

    def test_raw_diff_is_hidden_while_streaming(self):
        streamed = stream_agent_output(
            "修改如下：\n\n"
            "--- a/app.py\n"
            "+++ b/app.py\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new"
        )

        self.assertEqual(streamed.content, "修改如下：")
        self.assertEqual(streamed.task_status["artifactType"], "diff")
        self.assertEqual(streamed.task_status["filename"], "app.py")
        self.assertEqual(streamed.task_status["action"], "正在修改")
        self.assertEqual(streamed.task_status["additions"], 1)
        self.assertEqual(streamed.task_status["deletions"], 1)

    def test_partial_agenthub_artifact_uses_context_filename_and_dynamic_lines(self):
        streamed = stream_agent_output(
            "下面是一个网页示例，可直接保存为 `index.html` 打开。\n\n"
            "```agenthub-artifact\n"
            '{"type":"html","title":"Preview","language":"html","code":"<!doctype html>\\n<html>\\n<body>'
        )

        self.assertEqual(streamed.content, "下面是一个网页示例，可直接保存为 `index.html` 打开。")
        self.assertEqual(streamed.task_status["artifactType"], "html")
        self.assertEqual(streamed.task_status["filename"], "index.html")
        self.assertEqual(streamed.task_status["additions"], 3)
        self.assertEqual(streamed.task_status["deletions"], 0)

    def test_partial_tool_call_fence_reports_artifact_progress(self):
        streamed = stream_agent_output(
            "```agenthub-tool-call\n"
            '{"tool":"artifact.write","arguments":{"type":"code","filename":"calculator.html","content":"<!doctype html>\\n<html>\\n<body>'
        )

        self.assertEqual(streamed.content, "")
        self.assertEqual(streamed.task_status["kind"], "artifact_generation")
        self.assertEqual(streamed.task_status["artifactType"], "html")
        self.assertEqual(streamed.task_status["filename"], "calculator.html")
        self.assertEqual(streamed.task_status["action"], "正在修改")
        self.assertEqual(streamed.task_status["additions"], 3)
        self.assertEqual(streamed.task_status["deletions"], 0)

    def test_bracket_tool_call_is_hidden_while_streaming(self):
        streamed = stream_agent_output(
            '[agenthub-tool-call] {"tool":"artifact.read","arguments":{"artifact_id":"artifact-1","mode":"auto"}} [/agenthub-tool-call]'
        )

        self.assertEqual(streamed.content, "")
        self.assertEqual(streamed.task_status["kind"], "artifact_generation")
        self.assertNotIn("agenthub-tool-call", streamed.content)


if __name__ == "__main__":
    unittest.main()
