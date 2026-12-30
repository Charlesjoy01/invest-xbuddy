from streamlit.testing.v1 import AppTest
from research import *
from langgraph.types import Command
from unittest.mock import patch
from tempfile import TemporaryDirectory


def test():
    for q in [
        "贵州茅台买入",
        "比亚迪必涨",
        "123456",
        "五粮液贵州茅台比亚迪",
        "茅台最新行情",
    ]:
        try:
            intent(q)
        except ValueError:
            continue
        raise AssertionError(q)
    assert intent("贵州茅台和五粮液的最大回撤")[1] == ["走势"]
    g = agent(":memory:")
    ctx = dict(
        jobs=[[n, k] for k in ["走势", "估值", "财务"] for n in list(stocks)[:2]],
        live=False,
        ai=False,
        limit=2,
        scenario="正常",
        compare=False,
        goal="比较",
        memory=[],
    )
    for mode in ["超时", "过期", "缺失", "冲突", "正常"]:
        c = {"configurable": {"thread_id": mode}, "recursion_limit": 110}
        payload = {
            "messages": [("user", json.dumps(dict(ctx, scenario=mode, ai=True)))]
        }
        with patch("research.choose", side_effect=TimeoutError):
            s = g.invoke(payload, c)
            assert s["__interrupt__"]
            assert len(evidence(s["messages"])) == 6
            s = g.invoke(Command(resume=mode == "正常"), c)
        assert len(s["todos"]) == 7 and all(
            t["status"] == "completed" for t in s["todos"]
        )
        md = s["files"]["/brief.md"]["content"]
        assert ("未授权" in md) == (mode != "正常")
        assert ("市盈率差值" in md) == (mode == "正常")
        assert any("模型失败" in m.content for m in s["messages"])
    with patch("research.httpx.get", side_effect=TimeoutError):
        assert json.loads(prices("五粮液", True))["value"] is None

    def app():
        return AppTest.from_file("app.py", default_timeout=25).run()

    def click(a, *labels):
        for label in labels:
            next(b for b in a.button if b.label == label).click().run()
            assert not a.exception

    a = app()
    click(a, "生成研究计划", "取消计划")
    next(x for x in a.checkbox if x.label == "首项完成后暂停").check().run()
    click(a, "生成研究计划", "批准并执行", "继续检查点")
    token = a.session_state["active"]
    b = app()
    next(x for x in b.text_input if x.label == "私人恢复码").set_value(token)
    click(b, "读取检查点", "批准追加查询")
    assert b.metric[0].value == "3"
    b.text_input[0].set_value("继续看上轮回撤更大那家的估值和营收增长")
    click(b, "生成研究计划")
    assert b.session_state["draft"]["jobs"] == [["五粮液", "估值"], ["五粮液", "财务"]]
    click(b, "批准并执行", "＋ 新建研究", "恢复上次研究")
    assert b.metric[0].value == "2"
    print("PASS")


if __name__ == "__main__":
    test()
