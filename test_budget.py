"""Offline tests. Block model HTTP at the transport layer."""

import json, os, tempfile
from unittest.mock import patch

try:
    import httpx2 as httpx
except ImportError:
    import httpx
from research import agent


def test_budget():
    requests = []

    def respond(self, request, **kwargs):
        assert request.url.host == "mock.invalid"
        data = json.loads(request.content)
        requests.append(data)
        assert data["model"] == "deepseek-chat"
        assert data["max_tokens"] == 100 and "max_completion_tokens" not in data
        if len(requests) == 2:
            return httpx.Response(
                503, json={"error": {"message": "offline"}}, request=request
            )
        tool = {
            "id": "call_test",
            "type": "function",
            "function": {
                "name": "Decision",
                "arguments": json.dumps({"action": "五粮液/走势"}),
            },
        }
        return httpx.Response(
            200,
            request=request,
            json={
                "id": "chatcmpl-test",
                "created": 1,
                "model": "deepseek-chat",
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [tool],
                        },
                    }
                ],
            },
        )

    env = dict(
        OPENAI_API_KEY="mock",
        OPENAI_MODEL="deepseek-chat",
        OPENAI_BASE_URL="https://mock.invalid/v1",
        MODEL_DAILY_LIMIT="2",
    )
    ctx = dict(
        jobs=[[n, k] for k in ["走势", "估值"] for n in ["贵州茅台", "五粮液"]],
        goal="比较",
        memory=[],
        scenario="正常",
        compare=False,
        limit=10,
        live=False,
        ai=True,
    )
    graph = agent(":memory:")
    old = os.getcwd()
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.dict(os.environ, env),
        patch.object(httpx.Client, "send", respond),
    ):
        try:
            os.chdir(tmp)
            for i, expected in enumerate(
                ["模型选择 · 五粮液/走势", "模型失败", "模型额度", "规则选择"]
            ):
                ctx["ai"] = i != 3
                s = graph.invoke(
                    {"messages": [("user", json.dumps(ctx))]},
                    {"configurable": {"thread_id": str(i)}, "recursion_limit": 110},
                )
                assert any(m.content.startswith(expected) for m in s["messages"]), (
                    expected
                )
                assert len(requests) == min(i + 1, 2)
                assert "/brief.md" in s["files"]
        finally:
            os.chdir(old)
    print("PASS offline: success, 503, cap, disabled")


if __name__ == "__main__":
    test_budget()
