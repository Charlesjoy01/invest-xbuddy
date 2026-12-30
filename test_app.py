from streamlit.testing.v1 import AppTest
from engine import *


def test():
    for q in ["贵州茅台买入", "比亚迪必涨", "123456", "五粮液贵州茅台比亚迪"]:
        try:
            plan(q)
        except ValueError:
            continue
        raise AssertionError(q)
    g = build(":memory:")
    for mode in ["超时", "缺失", "冲突", "过期", "正常"]:
        c = config(mode)
        s = g.invoke(
            {"messages": [("user", json.dumps([plan("贵州茅台五粮液"), mode]))]}, c
        )
        assert len(s["todos"]) == 6 and all(
            t["status"] == "completed" for t in s["todos"]
        )
        assert ("部分数据不可用" in s["files"]["/brief.md"]["content"]) == (
            mode != "正常"
        )
    a = AppTest.from_file("app.py", default_timeout=15).run()
    for label in ["生成研究计划", "批准并执行", "＋ 新建研究", "恢复上次研究"]:
        next(b for b in a.button if b.label == label).click().run()
        assert not a.exception
    assert len(a.metric) == 3
    a.checkbox[0].check().run()
    for label in ["生成研究计划", "批准并执行", "继续检查点"]:
        next(b for b in a.button if b.label == label).click().run()
        assert not a.exception
    assert a.metric[0].value == "6"
    print("PASS")


if __name__ == "__main__":
    test()
