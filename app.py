import json, re, time, uuid
from model_config import provider
import streamlit as st
import pandas as pd
from langgraph.types import Command
from research import (
    agent,
    compact,
    intent,
    evidence,
    stocks,
    AIMessage,
    HumanMessage,
    TOOLS,
    risk,
)

st.set_page_config(
    page_title="投资 X Buddy · 研究工作台",
    layout="wide",
    initial_sidebar_state="expanded",
)
st.markdown(
    '<style>.block-container{max-width:1200px;padding-top:3rem} [data-testid="stMetric"]{background:#eef7f5;padding:14px;border-radius:12px} h1{letter-spacing:-1px}</style>',
    unsafe_allow_html=True,
)
ss = st.session_state
if "desk2" not in ss:
    ss.desk2 = agent("workbench.sqlite")
    ss.threads = {}
    ss.active = None
    ss.draft = None
g = ss.desk2


def cfg(t):
    return dict(configurable={"thread_id": t}, recursion_limit=110)


def context(state):
    return json.loads(
        next(m.content for m in state["messages"] if isinstance(m, HumanMessage))
    )


def switch(t):
    ss.active = t
    ss.draft = None
    ss.pop("question", None)
    st.rerun()


def remember(t):
    snap = g.get_state(cfg(t))
    if not snap.values:
        return False
    meta = context(snap.values)
    ss.threads[t] = meta
    return True


with st.sidebar:
    st.title("◩　X Buddy")
    st.caption("个人研究空间　/　A 股 · v2.2")
    cfg_model = provider()
    st.subheader("模型授权")
    if cfg_model.key:
        st.caption(
            (
                "DeepSeek Flash"
                if cfg_model.deepseek and cfg_model.model == "deepseek-flash"
                else "DeepSeek"
                if cfg_model.deepseek
                else "OpenAI 兼容接口"
            )
            + " · "
            + cfg_model.status
        )
    else:
        st.warning(cfg_model.status)
    consent = st.checkbox(
        "允许发送目标及证据摘要至模型（计费）",
        disabled=not cfg_model.key,
        key="model_consent",
    )
    ai = bool(cfg_model.key and consent)
    st.caption("每轮最多 1 次模型请求 · 失败不重试" if ai else "规则决策 · 模型费用 ¥0")
    st.divider()
    if st.button("＋ 新建研究", width="stretch"):
        switch(None)
    st.subheader("研究线程")
    for key in reversed(ss.threads):
        item = ss.threads[key]
        if st.button(
            " × ".join(item["names"]) + " · " + key[:4], key=key, width="stretch"
        ):
            switch(key)
    if st.button("恢复上次研究", disabled=not ss.threads):
        switch(next(reversed(ss.threads)))
    with st.expander("跨会话恢复"):
        code = st.text_input("私人恢复码", type="password")
        if st.button("读取检查点"):
            if re.fullmatch("[a-f0-9]{32}", code) and remember(code):
                parent = ss.threads[code].get("parent")
                if parent and parent not in ss.threads:
                    remember(parent)
                switch(code)
            st.error("恢复码无效，或实例已清空。")
    st.divider()
    live = st.radio("新任务数据源", ["模拟样本", "腾讯证券 · 历史日线"])[0] == "腾"
    threshold = st.slider("回撤复核阈值（%）", 1, 20, 2)
    scenario = (
        "正常"
        if live
        else st.selectbox("估值接口模拟", ["正常", "缺失", "超时", "过期", "冲突"])
    )
    pause = st.checkbox("首项完成后暂停")
t = ss.active
prev = ss.threads.get(t)
prior = g.get_state(cfg(t)) if t else None
st.caption("X BUDDY　 /　 RESEARCH DESK　 /　 2025 H1")
st.title("投资研究工作台")
st.caption(
    "支持贵州茅台、五粮液、比亚迪、宁德时代及对应代码。当前窗口为 2025 年上半年。"
)
if not t:
    examples = [
        "对比贵州茅台和五粮液的走势与最大回撤",
        "宁德时代和比亚迪谁跑赢沪深300？",
        "比较茅台与五粮液的估值和营收增长",
    ]
    for col, example in zip(st.columns(3), examples):
        if col.button(
            example, width="stretch", disabled=live and example == examples[2]
        ):
            ss.question = example
q = st.text_input(
    "追问当前研究" if t else "研究目标",
    value="" if t else "对比贵州茅台和五粮液的走势与最大回撤",
    key="question",
    max_chars=200,
    placeholder="继续看上轮回撤更大那家的估值和营收增长",
)
if st.button("生成研究计划", type="primary"):
    ss.draft = None
    try:
        names, kinds = intent(q, prev, live)
        memory = []
        if prev and prev["live"] == live and set(names) == set(prev["names"]):
            memory = (prev["memory"] + [compact(evidence(prior.values["messages"]))])[
                -3:
            ]
        basis = ""
        if "回撤更大" in q and ("那家" in q or "上轮" in q or "那只" in q):
            if not memory:
                raise ValueError("请先对两个标的研究走势，保持相同数据源后追问。")
            ranked = sorted(
                (v[1], n, i)
                for i, (n, k, status, v) in enumerate(memory[-1], 1)
                if k == "走势" and status == "正常" and n in names
            )
            if len(ranked) != 2 or ranked[0][0] == ranked[1][0]:
                raise ValueError("上轮缺少可区分的双标的回撤。")
            names = [ranked[0][1]]
            basis = f"上轮 {t[:4]} 的 E{ranked[0][2]} 与 E{ranked[1][2]} 显示，{names[0]} 最大回撤 {ranked[0][0]}%，另一标的 {ranked[1][0]}%，故仅研究前者。"
        ss.draft = dict(
            basis=basis,
            goal=q,
            names=names,
            jobs=[[n, k] for k in kinds for n in names],
            scenario=scenario,
            limit=threshold,
            ai=ai,
            live=live,
            memory=memory,
            parent=t,
            compare=bool(re.search("沪深|跑赢|基准|000300", q)),
        )
    except ValueError as exc:
        st.error(str(exc))
if ss.draft:
    draft = ss.draft
    draft["ai"] = ai
    if ai and len(draft["jobs"]) == 1:
        st.info("只有一项任务，无需模型选择，本轮不发起模型请求。")
    with st.container(border=True):
        st.subheader("审批研究计划")
        st.text(draft["goal"])
        if draft["basis"]:
            st.success(draft["basis"])
        st.caption(
            (
                "腾讯证券 · 将向外部接口发送证券代码"
                if draft["live"]
                else "合成数据 · 估值接口" + draft["scenario"]
            )
            + " · "
            + ("模型辅助" if draft["ai"] else "规则决策")
        )
        for i, (name, k) in enumerate(draft["jobs"], 1):
            st.write(f"{i}. {name}　{k}　·　`{TOOLS[k]}`")
        st.info(
            f"先核对数据口径。涉及基准或回撤达到 {draft['limit']}% 时暂停，另行申请沪深 300 查询。"
        )
        a, b = st.columns(2)
        if b.button("取消计划"):
            ss.draft = None
            st.rerun()
        if a.button("批准并执行", type="primary"):
            tid = uuid.uuid4().hex
            ss.threads[tid] = draft
            ss.execute = "start"
            switch(tid)
    st.stop()
if not t:
    st.subheader("研究能力")
    st.write("**走势与风险**　按收盘序列计算区间变化、峰值与最大回撤日期。")
    st.write("**估值与增长**　核对市盈率与营收增速排序，标出缺失和冲突。")
    st.write("**基准复核**　经授权后查询沪深 300，核对日期再比较差值。")
    st.caption("模拟样本仅用于演示。真实日线需在侧栏切换，仅支持走势和基准。")
    st.stop()
st.divider()
st.subheader(" × ".join(prev["names"]) + "　·　" + t[:4])
st.text(prev["goal"])
st.caption(
    ("真实历史行情 · 腾讯证券" if prev["live"] else "合成样本 v1 · 非真实行情")
    + "　/　"
    + ("模型辅助" if prev["ai"] else "规则执行")
)
with st.expander("私人恢复码 · 持码者可读取本次研究，请勿分享"):
    st.code(t)
action = ss.pop("execute", None)
if action:
    start = time.monotonic()
    bar = st.progress(0, text="读取检查点")
    trace = st.empty()
    payload = (
        {"messages": [("user", json.dumps(prev, ensure_ascii=False))]}
        if action == "start"
        else Command(resume=action == "yes")
        if action in ["yes", "no"]
        else None
    )
    try:
        for state in g.stream(payload, cfg(t), stream_mode="values"):
            todos = state.get("todos", [])
            rows = evidence(state["messages"])
            if todos:
                bar.progress(
                    min(1.0, len(rows) / len(todos)),
                    text="正在核对证据 · " + str(len(rows)) + " 项已返回",
                )
                trace.caption("　→　".join(x["content"] for x in todos))
            if (pause and action == "start" and rows) or time.monotonic() - start > 25:
                break
    except Exception as exc:
        st.error("执行中断 · " + type(exc).__name__ + "，可从检查点重试。")
    ss["ms" + t] = ss.get("ms" + t, 0) + round((time.monotonic() - start) * 1000)
    bar.empty()
    trace.empty()
snap = g.get_state(cfg(t))
state = snap.values
messages = state.get("messages", [])
rows = evidence(messages)
bad = [r for r in rows if r["status"] != "正常"]
for col, k, v in zip(
    st.columns(3),
    ["已处理任务", "可用证据", "本会话用时"],
    [
        len(rows),
        f"{len(rows) - len(bad)} / {len(rows)}",
        str(ss.get("ms" + t, "—")) + " ms",
    ],
):
    col.metric(k, v)
if snap.interrupts:
    request = snap.interrupts[0].value
    st.warning(request["reason"] + "。" + request["request"])
    a, b = st.columns(2)
    for col, label, key in [
        (a, "批准追加查询", "yes"),
        (b, "拒绝并生成已有结论", "no"),
    ]:
        if col.button(label):
            ss.execute = key
            st.rerun()
elif snap.next or not messages:
    st.info("任务暂停，已保留检查点。")
    if st.button("继续检查点"):
        ss.execute = "resume" if messages else "start"
        st.rerun()
if bad:
    st.warning("已排除 " + str(len(bad)) + " 项不可用证据，详见证据链。")
    if st.button("重新审批并重试"):
        ss.draft = {**prev, "parent": t, "scenario": "正常", "ai": ai}
        st.rerun()
if any(isinstance(m, AIMessage) and m.content.startswith("模型失败") for m in messages):
    st.warning(
        next(
            m.content
            for m in messages
            if isinstance(m, AIMessage) and m.content.startswith("模型失败")
        )
    )
if any(isinstance(m, AIMessage) and m.content.startswith("模型额度") for m in messages):
    st.info("本实例今日请求数已达上限，本轮使用规则执行。")
elif any(
    isinstance(m, AIMessage) and m.content.startswith("模型选择") for m in messages
):
    st.success("模型已返回有效工具选择 · 本轮 1 次请求")
a, b, c, d = st.tabs(["研究简报", "执行轨迹", "证据链", "上下文与记忆"])
with a:
    series = {
        r["name"]: pd.Series(
            [x / r["value"][0] * 100 for x in r["value"]],
            index=pd.to_datetime(r["dates"]),
        )
        for r in rows
        if r["kind"] == "走势" and r["status"] == "正常"
    }
    if series:
        st.line_chart(pd.DataFrame(series), height=245)
        st.caption(
            "首个观测点归一为 100 · "
            + ("交易日收盘" if prev["live"] else "模拟月末收盘")
        )
    md = state.get("files", {}).get("/brief.md", {}).get("content")
    if md:
        st.markdown(md)
        st.download_button("下载 Markdown", md, "brief.md")
    else:
        st.info("审批或执行尚未完成，当前仅展示已返回的证据。")
with b:
    st.subheader("write_todos · 任务状态")
    for job in state.get("todos", []):
        st.write(
            {"completed": "✓", "pending": "○", "in_progress": "◉"}[job["status"]]
            + "　"
            + job["content"]
        )
    st.caption("Deep Agents 工具调用 · SQLite 检查点")
    for m in messages:
        if isinstance(m, AIMessage):
            for call in m.tool_calls:
                st.text(
                    (m.content or "") + "　→　" + call["name"] + "　" + call["id"][:6]
                )
    st.caption("任务完成表示已处理请求，字段是否可用以证据状态为准。")
with c:
    for i, r in enumerate(rows, 1):
        with st.expander(f"E{i}　{r['name']} · {r['kind']}　{r['status']}"):
            st.json(r)
    st.download_button(
        "下载证据 JSON", json.dumps(rows, ensure_ascii=False, indent=2), "evidence.json"
    )
with d:
    summary = compact(rows)
    st.caption(
        "保留最近三轮同标的、同数据源摘要。走势依次记录区间变化与最大回撤（%）。"
    )
    st.write(
        "本轮证据压缩前后字符数",
        len(json.dumps(rows, ensure_ascii=False)),
        len(json.dumps(summary, ensure_ascii=False)),
    )
    st.json(summary)
    if prev["memory"]:
        st.write("继承的历史摘要")
        st.json(prev["memory"])
    if prev["parent"] and st.button("返回上轮研究"):
        if prev["parent"] in ss.threads or remember(prev["parent"]):
            switch(prev["parent"])
        else:
            st.warning("上轮检查点不可用。")
