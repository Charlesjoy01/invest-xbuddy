import streamlit as st
import time, os
from engine import *

st.set_page_config(page_title="投资 X Buddy", layout="wide")
st.markdown(
    '<style>.block-container{padding-top:3rem;max-width:1200px} h1{letter-spacing:-1px} [data-testid="stMetric"]{background:#eff7f5;padding:16px;border-radius:12px}</style>',
    unsafe_allow_html=True,
)
ss = st.session_state
if "graph" not in ss:
    ss.graph = build("research.sqlite")
    ss.history = {}
    ss.current = None
    ss.pending = None
g = ss.graph
with st.sidebar:
    st.title("◩  X Buddy")
    st.caption("个人投研工作台  /  A 股")
    if st.button("＋ 新建研究", width="stretch"):
        ss.current = ss.pending = None
        ss.pop("goal", None)
        st.rerun()
    st.divider()
    st.subheader("研究线程")
    for t in reversed(ss.history):
        if st.button(ss.history[t]["title"], key=t, width="stretch"):
            ss.current = t
            ss.pending = None
            st.rerun()
    if st.button("恢复上次研究", disabled=not ss.history):
        ss.current = next(reversed(ss.history))
        ss.pending = None
        st.rerun()
    st.divider()
    scenario = st.selectbox("估值接口模拟", ["正常", "缺失", "超时", "过期", "冲突"])
    pause = st.checkbox("首个取数后暂停，演示断点恢复")
    with st.expander("跨会话恢复"):
        token = st.text_input("输入私人恢复码", type="password")
        if st.button("读取检查点"):
            saved = (
                g.get_state(config(token)).values
                if re.fullmatch("[a-f0-9]{32}", token)
                else {}
            )
            if saved:
                jobs, mode = json.loads(saved["messages"][0].content)
                names = list(dict.fromkeys(n for n, k in jobs))
                ss.history[token] = dict(
                    title=" × ".join(names) + " · " + token[:4],
                    names=names,
                    jobs=jobs,
                    mode=mode,
                    parent=None,
                    ms=0,
                )
                ss.current = token
                ss.pending = None
                st.rerun()
            else:
                st.error("恢复码无效或实例已清空")
    use_ai = bool(os.getenv("OPENAI_API_KEY")) and st.checkbox(
        "允许将研究目标发送至模型规划（单次计费）"
    )
    st.caption(
        "只读 · 每轮最多 6 次取数"
        + (" · 模型规划" if use_ai else " · 本地规则规划 · ¥0")
    )
st.caption("RESEARCH   /   01     ·     2025 H1     ·     合成数据")
st.title("投资研究工作台")
st.caption("贵州茅台 600519　 /　五粮液 000858　 /　宁德时代 300750　 /　比亚迪 002594")
q = st.text_input(
    "研究目标", "对比贵州茅台和五粮液的走势、估值和营收增长", key="goal", max_chars=180
)
last = ss.history.get(ss.current, {})
if st.button("生成研究计划", type="primary"):
    ss.pending = None
    try:
        jobs = plan(q, last.get("names"))
        if use_ai:
            try:
                jobs = refine(q, jobs)
            except Exception:
                st.warning("模型不可用或计划越界，已降级至规则规划。")
        ss.pending = (jobs, scenario)
    except ValueError as e:
        st.error(str(e))
if ss.pending:
    jobs, mode = ss.pending
    with st.container(border=True):
        st.subheader("待审批 · " + str(len(jobs)) + " 次只读查询")
        st.write(" → ".join("/".join(j) for j in jobs))
        st.caption("估值接口：" + mode + " · 仅使用模拟数据，生成本地 Markdown")
        a, b = st.columns(2)
        if b.button("取消计划"):
            ss.pending = None
            st.rerun()
        if a.button("批准并执行", type="primary"):
            t = uuid.uuid4().hex
            names = list(dict.fromkeys(n for n, k in jobs))
            ss.history[t] = dict(
                title=" × ".join(names) + " · " + t[:4],
                names=names,
                jobs=jobs,
                mode=mode,
                parent=ss.current,
            )
            ss.current = t
            ss.pending = None
            ss.run = True
            st.rerun()
    st.stop()
if not ss.current:
    st.subheader("样本速览")
    import pandas as pd

    st.line_chart(
        pd.DataFrame(
            {n: x[1] for n, x in stocks.items()}, index=[f"{i}月" for i in range(1, 7)]
        ),
        color=["#008775", "#355db2", "#d69a36", "#974cac"],
        height=275,
    )
    st.caption(
        "X Buddy 合成样本 v1 · 2025 年上半年月末收盘指数，1 月末 = 100 · 非实时行情"
    )
    st.stop()
c = config(ss.current)
st.subheader(last["title"])
with st.expander("私人恢复码 · 请勿分享"):
    st.code(ss.current)
if ss.pop("run", False):
    start = time.monotonic()
    bar = st.progress(0)
    try:
        payload = (
            None
            if g.get_state(c).next
            else {"messages": [("user", json.dumps([last["jobs"], last["mode"]]))]}
        )
        for state in g.stream(payload, c, stream_mode="values"):
            todos = state.get("todos", [])
            if todos:
                bar.progress(
                    sum(x["status"] == "completed" for x in todos) / len(todos),
                    text=next(
                        (x["content"] for x in todos if x["status"] == "in_progress"),
                        "整理证据",
                    ),
                )
            if (
                pause
                and payload
                and isinstance(state["messages"][-1], ToolMessage)
                and state["messages"][-1].name == "snapshot"
            ):
                break
            if time.monotonic() - start > 15:
                break
    except Exception:
        logging.exception("run failed")
        st.warning("执行中断，已保留检查点。")
    last["ms"] = round((time.monotonic() - start) * 1000)
snap = g.get_state(c)
state = snap.values
if snap.next or "/brief.md" not in state.get("files", {}):
    st.info("任务已暂停，已保留检查点。")
    if st.button("继续检查点"):
        ss.run = True
        st.rerun()
    st.stop()
rows = [
    json.loads(m.content)
    for m in state["messages"]
    if isinstance(m, ToolMessage) and m.name == "snapshot"
]
md = state["files"]["/brief.md"]["content"]
bad = sum(r["status"] != "正常" for r in rows)
for col, k, v in zip(
    st.columns(3),
    ["已执行任务", "可用证据", "执行用时"],
    [len(rows), f"{len(rows) - bad} / {len(rows)}", str(last["ms"]) + " ms"],
):
    col.metric(k, v)
if bad:
    st.warning("异常字段已排除，报告不完整。")
    if st.button("恢复正常接口并重新规划"):
        ss.pending = (last["jobs"], "正常")
        st.rerun()
a, b, d = st.tabs(["研究简报", "证据链", "任务与记忆"])
with a:
    series = {r["name"]: r["value"] for r in rows if r["kind"] == "走势"}
    if series:
        import pandas as pd

        st.line_chart(
            pd.DataFrame(series, index=[f"{i}月" for i in range(1, 7)]), height=230
        )
        st.caption("2025 年月末指数 · 1 月末 = 100")
    st.markdown(md)
    st.download_button("下载 Markdown", md, "brief.md")
with b:
    for i, r in enumerate(rows, 1):
        with st.expander(f"E{i}　{r['name']} · {r['kind']}　{r['status']}"):
            st.json(r)
    st.download_button(
        "下载证据", json.dumps(rows, ensure_ascii=False, indent=2), "evidence.json"
    )
with d:
    st.write(state["todos"])
    st.caption("检查点 " + ss.current[:4] + " · 上轮 " + str(last["parent"])[:4])
    st.write(
        "下轮仅继承标的："
        + "、".join(last["names"])
        + "。输入「继续看估值」创建追问分支。"
    )
