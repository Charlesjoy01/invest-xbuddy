"""Bounded, offline tool-calling policy for Deep Agents."""

from langchain.agents.middleware import TodoListMiddleware
import json, re, uuid, logging
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage, HumanMessage
from langchain_core.outputs import ChatResult, ChatGeneration
from deepagents import create_deep_agent
from langgraph.checkpoint.sqlite import SqliteSaver
import sqlite3

stocks = {
    "贵州茅台": ("600519", [100, 103, 101, 108, 106, 112], 31, 12),
    "五粮液": ("000858", [100, 98, 102, 101, 104, 105], 19, 6),
    "宁德时代": ("300750", [100, 96, 107, 111, 108, 117], 26, 16),
    "比亚迪": ("002594", [100, 105, 102, 110, 115, 114], 23, 10),
}


def plan(q, last=None):
    if re.search(
        "买|卖|稳赚|保本|必涨|必跌|预测|推荐|下单|收益承诺|仓位|buy|sell", q, re.I
    ):
        raise ValueError("仅支持历史研究，不能提供交易指令、预测或收益承诺。")
    names = [n for n, (code, *_) in stocks.items() if n in q or code in q]
    if not names and last and re.search("继续|追问|再看|它们|上述", q):
        names = last
    if not 1 <= len(names) <= 2 or set(re.findall(r"\d{6}", q)) - {
        stocks[n][0] for n in names
    }:
        raise ValueError("请选择一至两个样本标的，可输入名称或六位代码。")
    kinds = [
        k
        for k, words in [
            ("走势", "走势|行情|涨幅|表现"),
            ("估值", "估值|市盈率|PE"),
            ("财务", "财务|营收|增长"),
        ]
        if re.search(words, q, re.I)
    ]
    return [[n, k] for k in kinds or ["走势", "估值", "财务"] for n in names]


def snapshot(name: str, kind: str, scenario: str) -> str:
    """读取一个标的一种历史模拟指标。"""
    code, series, pe, growth = stocks[name]
    field, value, unit, basis = {
        "走势": ("index", series, "点", "1–6月月末收盘，1月末归一为100"),
        "估值": ("pe", pe, "倍", "月末总市值 / 过去四季归母净利润"),
        "财务": ("growth", growth, "%", "2025Q1营收同比"),
    }[kind]
    state = scenario if kind == "估值" else "正常"
    data = dict(
        name=name,
        code=code,
        kind=kind,
        source="X Buddy 合成样本 v1",
        timestamp="2025-03-31"
        if kind == "财务"
        else "2024-06-30"
        if state == "过期"
        else "2025-06-30",
        unit=unit,
        basis=basis,
        status=state,
        field=field,
        value=value if state == "正常" else None,
        error={
            "缺失": "字段为空",
            "超时": "模拟接口超时",
            "冲突": "两源口径不一致",
            "过期": "快照超出研究窗口",
        }.get(state),
    )
    logging.warning("snapshot %s %s %s", code, kind, state)
    return json.dumps(data, ensure_ascii=False)


def report(rows):
    facts = []
    gaps = []
    views = []
    for i, r in enumerate(rows, 1):
        label = f"{r['name']} {r['kind']} [E{i} · {r['field']}]"
        if r["status"] != "正常":
            gaps.append(label + " " + r["error"])
            continue
        v = r["value"]
        facts.append(f"{label} {v} {r['unit']} · {r['timestamp']} · {r['basis']}")
        if r["kind"] == "走势":
            views.append(
                f"{label} 区间变化 {(v[-1] / v[0] - 1) * 100:+.1f}%（末值 / 首值 − 1），月末数据无法反映月内回撤。"
            )
    for k in ["估值", "财务"]:
        a = [
            (i, r)
            for i, r in enumerate(rows, 1)
            if r["kind"] == k and r["status"] == "正常"
        ]
        if len(a) == 2:
            (i, x), (j, y) = a
            views.append(
                f"{x['name']} 相对 {y['name']} 的{k}差值为 {x['value'] - y['value']:+} {'倍' if k == '估值' else '个百分点'} [E{i} − E{j}]，行业差异可能影响可比性。"
            )
    return (
        "## 研究简报 · "
        + ("部分数据不可用" if gaps else "历史切片")
        + "\n\nX Buddy 合成样本 v1 · 非实时数据，仅作流程演示。\n\n"
        + "\n\n".join(
            "### " + h + "\n" + "\n".join("- " + t for t in lines)
            for h, lines in [
                ("事实", facts or ["无有效字段"]),
                ("推断与计算", views or ["缺少可比序列，暂不推断。"]),
                (
                    "缺失与不确定性",
                    gaps + ["未核验真实公告，历史样本不能外推未来收益。"],
                ),
            ]
        )
    )


class Policy(BaseChatModel):
    @property
    def _llm_type(self):
        return "offline-policy"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, **kwargs):
        start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        jobs, scenario = json.loads(messages[start].content)
        results = [m for m in messages[start:] if isinstance(m, ToolMessage)]
        rows = [json.loads(m.content) for m in results if m.name == "snapshot"]
        n = len(rows)

        def call(tool, **args):
            return dict(name=tool, args=args, id=uuid.uuid4().hex)

        calls = []
        if not results or results[-1].name == "snapshot":
            calls = [
                call(
                    "write_todos",
                    todos=[
                        dict(
                            content=" · ".join(job),
                            status="completed"
                            if i < n
                            else "in_progress"
                            if i == n
                            else "pending",
                        )
                        for i, job in enumerate(jobs)
                    ],
                )
            ]
        elif n < len(jobs):
            calls = [
                call("snapshot", name=jobs[n][0], kind=jobs[n][1], scenario=scenario)
            ]
        elif results[-1].name != "write_file":
            calls = [call("write_file", file_path="/brief.md", content=report(rows))]
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        content="" if calls else "研究结束", tool_calls=calls
                    )
                )
            ]
        )


def build(path):
    return create_deep_agent(
        model=Policy(),
        middleware=[TodoListMiddleware()],
        tools=[snapshot],
        checkpointer=SqliteSaver(sqlite3.connect(path, check_same_thread=False)),
        system_prompt="只展示带原始字段的事实、推断和缺失。禁止交易建议、预测和收益承诺。",
    )


def config(t):
    return dict(configurable=dict(thread_id=t), recursion_limit=80)


def refine(q, jobs):
    """Optional bounded planner. Only approved labels can cross this boundary."""
    import os
    from langchain_openai import ChatOpenAI

    model = ChatOpenAI(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        timeout=6,
        max_retries=0,
        max_tokens=80,
    )
    allowed = list(dict.fromkeys(k for _, k in jobs))
    msg = model.invoke(
        [
            (
                "system",
                "仅输出 JSON 数组，按研究目标挑选相关维度并排序。禁止交易建议、预测和收益承诺。维度仅限"
                + str(allowed),
            ),
            ("user", q),
        ]
    )
    order = json.loads(msg.content)
    if (
        not isinstance(order, list)
        or not order
        or len(order) > 3
        or len(set(order)) != len(order)
        or not set(order) <= set(allowed)
    ):
        raise ValueError("invalid plan")
    return [j for k in order for j in jobs if j[1] == k]
