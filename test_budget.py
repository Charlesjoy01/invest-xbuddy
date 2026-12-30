"""Offline tests. Block model HTTP at the transport layer."""

import json, os, tempfile
from unittest.mock import patch

import httpx
from research import agent


def test_budget():
    requests = []

    def respond(self, request, **kwargs):
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        data = json.loads(request.content)
        requests.append(data)
        assert data["model"] == "deepseek-flash" and data["thinking"] == {
            "type": "disabled"
        }
        assert (
            data["max_tokens"] == 32
            and request.headers["authorization"] == "Bearer mock"
        )
        if len(requests) == 2:
            return httpx.Response(503, request=request)
        return httpx.Response(
            200, request=request, json={"choices": [{"message": {"content": "2"}}]}
        )

    env = dict(
        OPENAI_API_KEY="mock",
        OPENAI_MODEL="deepseek-chat",
        OPENAI_BASE_URL="https://api.deepseek.com",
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
                [
                    "模型选择 · 五粮液/走势",
                    "模型失败（模型服务暂不可用）",
                    "模型额度",
                    "规则选择",
                ]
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
