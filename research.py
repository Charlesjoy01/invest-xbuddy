"""Bounded Deep Agents research loop with durable evidence and human review."""

import logging
import json, math, os, re, sqlite3, time, uuid
from datetime import datetime, timezone
import httpx
from langgraph.types import interrupt
from langchain.agents.middleware import TodoListMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage, HumanMessage
from langchain_core.outputs import ChatResult, ChatGeneration
from deepagents import create_deep_agent
from langgraph.checkpoint.sqlite import SqliteSaver
from engine import stocks, snapshot
from model_config import provider

BENCH = "沪深300"
NAMES = {**stocks, BENCH: ("000300", [100, 101, 99, 103, 102, 106], None, None)}
TOOLS = {"走势": "prices", "财务": "revenue", "估值": "valuation", "基准": "benchmark"}


def intent(q, previous=None, live=False):
    if not q.strip() or re.search(
        "买|卖|预测|必涨|必跌|推荐|下单|收益承诺|稳赚|保本|仓位|buy|sell", q, re.I
    ):
        raise ValueError("仅支持历史研究，请去掉交易、预测或收益承诺请求。")
    if re.search(r"20(?!25年?上半年|25H1)\d\d|最新|今天|实时|近一年|下半年", q):
        raise ValueError("当前窗口固定为 2025 年上半年。")
    ns = [
        n
        for n in stocks
        if n in q
        or stocks[n][0] in q
        or (n == "贵州茅台" and "茅台" in q)
        or (n == "宁德时代" and "宁德" in q)
    ]
    if (
        not ns
        and previous
        and re.search("继续|上轮|它|哪个|谁|再|追问|两家|补充|比较|刚才|上述|两者", q)
    ):
        ns = previous["names"]
    if not 1 <= len(ns) <= 2 or set(re.findall(r"\d{6}", q)) - {
        NAMES[n][0] for n in ns + [BENCH]
    }:
        raise ValueError("请明确 1–2 个支持的标的，或用「继续」追问当前线程。")
    kinds = [
        k
        for k, p in [
            (
                "走势",
                "涨|走势|回撤|风险|跌|表现|收益|波动|行情|强|跑赢|基准|沪深|000300",
            ),
            ("估值", "估值|市盈|更贵|较贵|便宜|PE"),
            ("财务", "营收|增长|财务|收入"),
        ]
        if re.search(p, re.sub("回撤更大[的那家]*", "", q), re.I)
    ]
    if live and any(k != "走势" for k in kinds):
        raise ValueError("真实行情仅支持走势、回撤和基准比较。估值及营收请切回模拟。")
    return ns, kinds or (["走势"] if live else ["走势", "估值", "财务"])


def prices(name: str, live: bool) -> str:
    """获取2025上半年价格序列及原始字段。"""
    result = (
        json.loads(snapshot(name, "走势", "正常"))
        if name != BENCH
        else dict(
            name=name,
            code="000300",
            kind="走势",
            field="index",
            value=NAMES[name][1],
            basis="月末归一指数",
            source="X Buddy 合成样本 v1",
            timestamp="2025-06-30",
            unit="点",
            status="正常",
            error=None,
        )
    )
    if not live:
        result["dates"] = [
            "2025-" + s for s in ["01-27", "02-28", "03-31", "04-30", "05-30", "06-30"]
        ]
    else:
        code = result["code"]
        symbol = ("sh" if code.startswith("6") or name == BENCH else "sz") + code
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,2025-01-01,2025-06-30,150,qfq"
        key = "day" if name == BENCH else "qfqday"
        result.update(
            source="腾讯证券",
            url=url,
            field=key + "[][2]",
            basis="日收盘指数" if name == BENCH else "日收盘价（前复权）",
            unit="点" if name == BENCH else "元",
            value=None,
        )
        try:
            res = httpx.get(url, timeout=6)
            res.raise_for_status()
            raw = res.json()["data"][symbol][key]
            dates = [x[0] for x in raw]
            values = [float(x[2]) for x in raw]
            if not (
                dates == sorted(set(dates))
                and len(dates) >= 100
                and dates[0] == "2025-01-02"
                and dates[-1] == "2025-06-30"
                and all(math.isfinite(v) and v > 0 for v in values)
            ):
                raise ValueError()
            result.update(dates=dates, value=values)
        except Exception as exc:
            result.update(
                status="失败",
                error="行情请求失败或时间覆盖不足 · " + type(exc).__name__,
            )
    result["retrieved"] = datetime.now(timezone.utc).isoformat()
    return json.dumps(result, ensure_ascii=False)


def valuation(name: str, scenario: str) -> str:
    """读取模拟市盈率。"""
    return snapshot(name, "估值", scenario)


def revenue(name: str) -> str:
    """读取模拟一季度营收同比。"""
    return snapshot(name, "财务", "正常")


def benchmark(live: bool, reason: str) -> str:
    """先取得用户追加授权，再查沪深300。"""
    if not interrupt(
        {"reason": reason, "request": "追加沪深300，对照相同日期的区间表现？"}
    ):
        return json.dumps(
            dict(
                name=BENCH,
                kind="走势",
                source="审批记录",
                timestamp="2025-06-30",
                unit="点",
                status="拒绝",
                error="未授权，未查询基准",
                field="index",
                value=None,
            ),
            ensure_ascii=False,
        )
    return prices(BENCH, live)


def risk(row):
    v = row["value"]
    peak = 0
    worst = (0, 0, 0)
    for i, x in enumerate(v):
        if x > v[peak]:
            peak = i
        dd = (x / v[peak] - 1) * 100
        if dd < worst[0]:
            worst = (dd, peak, i)
    return (v[-1] / v[0] - 1) * 100, *worst


def evidence(messages):
    return [
        json.loads(m.content)
        for m in messages
        if isinstance(m, ToolMessage) and m.name in TOOLS.values()
    ]


def brief(rows):
    facts = []
    views = []
    gaps = []
    groups = {}
    for i, r in enumerate(rows, 1):
        n = r["name"]
        k = r["kind"]
        tag = f"{n} [E{i} · {r['field']}]"
        if r["status"] != "正常":
            gaps.append(tag + " " + r["error"])
            continue
        v = r["value"]
        suffix = f" · {r['basis']} · {r['source']} · {r['timestamp']}"
        if k == "走势":
            ret, dd, p, t = risk(r)
            d = r["dates"]
            facts.append(
                f"{tag} {d[0]} 至 {d[-1]}，{v[0]} → {v[-1]} {r['unit']}" + suffix
            )
            views.append(
                f"{tag} 区间变化 {ret:+.2f}%，最大回撤 {dd:.2f}%（{d[p]} → {d[t]}，{v[p]} → {v[t]}）。"
            )
            v = ret
        else:
            facts.append(f"{tag} {v} {r['unit']}" + suffix)
        groups.setdefault(k, []).append((n, v, i, r.get("dates")))
    for k, a in groups.items():
        for j, (n, v, i, d) in enumerate(a):
            for m, w, h, e in a[j + 1 :]:
                if d != e:
                    gaps.append(f"E{i} 与 E{h} 交易日不一致，跳过比较。")
                    continue
                unit = "倍" if k == "估值" else "个百分点"
                metric = {"走势": "区间变化", "财务": "营收增速", "估值": "市盈率"}[k]
                views.append(
                    f"{n} 相对 {m} 的{metric}差值为 {v - w:+.2f} {unit} [E{i} − E{h}]。"
                )
    if (
        "财务" in groups
        and "估值" in groups
        and len(groups["估值"]) == len(groups["财务"]) == 2
    ):
        x, y = groups["估值"]
        u, v = groups["财务"]
        if x[0] != u[0]:
            u, v = v, u
        views.append(
            f"估值与营收增速排序{'一致' if (x[1] - y[1]) * (u[1] - v[1]) > 0 else '不一致'} [E{x[2]}, E{y[2]}, E{u[2]}, E{v[2]}]。单季收入不足以解释定价，还需核验利润率与现金流。"
        )
    scores = [
        (risk(r)[1], r["name"], i)
        for i, r in enumerate(rows, 1)
        if r["kind"] == "走势" and r["status"] == "正常" and r["name"] != BENCH
    ]
    if (
        len(scores) == 2
        and scores[0][0] != scores[1][0]
        and len(
            {
                tuple(r["dates"])
                for r in rows
                if r["kind"] == "走势" and r["status"] == "正常" and r["name"] != BENCH
            }
        )
        == 1
    ):
        lo, hi = sorted(scores)
        views.insert(
            0,
            f"{lo[1]} 的最大回撤比 {hi[1]} 深 {hi[0] - lo[0]:.2f} 个百分点 [E{lo[2]}、E{hi[2]}]。",
        )
    return (
        "## 研究简报 · "
        + ("部分证据缺失" if gaps else "2025 年上半年")
        + "\n\n"
        + "\n\n".join(
            "### " + h + "\n" + "\n".join("- " + x for x in a)
            for h, a in [
                ("事实", facts or ["无可用数据"]),
                ("计算与推断", views or ["缺少可比证据"]),
                (
                    "缺失与不确定性",
                    gaps
                    + [
                        "区间变化 = 末值 / 首值 − 1。最大回撤取各期相对历史峰值变化的最小值。采样间隔内风险不可见，历史数据不代表未来。"
                    ],
                ),
            ]
        )
    )


class LimitReached(Exception):
    pass


def reserve_request():
    """Reserve before network I/O. All sessions on this instance share the cap."""
    cap = int(os.getenv("MODEL_DAILY_LIMIT", "20"))
    db = sqlite3.connect("quota.sqlite")
    try:
        with db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS usage(day TEXT PRIMARY KEY, calls INTEGER NOT NULL)"
            )
            db.execute("INSERT OR IGNORE INTO usage VALUES(date('now'),0)")
            if (
                db.execute(
                    "UPDATE usage SET calls=calls+1 WHERE day=date('now') AND calls<?",
                    (cap,),
                ).rowcount
                != 1
            ):
                raise LimitReached()
    finally:
        db.close()


def choose(ctx, rows, allowed):
    """A model may select the next permitted research action, never arbitrary code."""
    from langchain_openai import ChatOpenAI
    from typing import Literal
    from pydantic import create_model

    schema = create_model("Decision", action=(Literal[tuple(allowed)], ...))

    settings = provider()
    if not settings.key:
        raise ValueError("missing credentials")
    if settings.deepseek:
        endpoint = settings.url.rstrip("/")
        if not endpoint.endswith("/chat/completions"):
            endpoint += "/chat/completions"
        body = {
            "model": settings.model,
            "max_tokens": 32,
            "stream": False,
            "messages": [
                {
                    "role": "system",
                    "content": "你是只读研究员。按研究目标和历史证据，选择最值得优先查询的候选动作。只返回从1开始的整数编号，不要解释。",
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "目标": ctx["goal"],
                            "记忆": ctx["memory"],
                            "证据": compact(rows),
                            "候选": dict(enumerate(allowed, 1)),
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        }
        if settings.model.startswith(("deepseek-flash", "deepseek-v4")):
            body["thinking"] = {"type": "disabled"}
        reserve_request()
        response = httpx.post(
            endpoint,
            headers={"Authorization": "Bearer " + settings.key},
            json=body,
            timeout=12,
        )
        response.raise_for_status()
        answer = response.json()["choices"][0]["message"]["content"].strip()
        if answer not in {str(i) for i in range(1, len(allowed) + 1)}:
            raise ValueError("invalid decision")
        return allowed[int(answer) - 1]
    model = ChatOpenAI(
        model=settings.model,
        api_key=settings.key,
        base_url=settings.url,
        timeout=6,
        max_retries=0,
        max_tokens=100,
    )
    reserve_request()
    out = model.with_structured_output(schema, method="function_calling").invoke(
        [
            (
                "system",
                "你是只读研究员。依据目标、历史摘要和本轮证据，从允许动作选择最有信息量的下一步。只有必要时追加基准。禁止交易建议。",
            ),
            (
                "user",
                json.dumps(
                    [ctx["goal"], ctx["memory"], compact(rows), allowed],
                    ensure_ascii=False,
                ),
            ),
        ]
    )
    if out.action not in allowed:
        raise ValueError()
    return out.action


def compact(rows):
    return [
        [
            r["name"],
            r["kind"],
            r["status"],
            [round(x, 2) for x in risk(r)[:2]]
            if r["kind"] == "走势" and r["status"] == "正常"
            else r["value"],
        ]
        for r in rows
    ]


class ResearchModel(BaseChatModel):
    @property
    def _llm_type(self):
        return "bounded-research"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, **kwargs):
        start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
        ctx = json.loads(messages[start].content)
        results = [m for m in messages[start:] if isinstance(m, ToolMessage)]
        rows = evidence(results)
        jobs = ctx["jobs"].copy()
        done = [[r["name"], r["kind"]] for r in rows]
        valid = [
            r
            for r in rows
            if r["kind"] == "走势" and r["status"] == "正常" and r["name"] != BENCH
        ]
        reason = ""
        if valid:
            dd = min(risk(r)[1] for r in valid)
            if ctx["compare"]:
                reason = "目标要求核对相对表现"
            elif dd <= -ctx["limit"]:
                reason = f"最大回撤 {dd:.2f}% 触及 {ctx['limit']}% 阈值"
        if reason or [BENCH, "走势"] in done:
            jobs.append([BENCH, "走势"])
        remaining = [j for j in jobs if j not in done]
        note = ""
        calls = []

        def call(tool, **args):
            calls.append(dict(name=tool, args=args, id=uuid.uuid4().hex))

        if not results or results[-1].name in TOOLS.values():
            call(
                "write_todos",
                todos=[
                    dict(
                        content=" · ".join(j),
                        status="completed"
                        if j in done
                        else "in_progress"
                        if j == remaining[0]
                        else "pending",
                    )
                    for j in jobs
                ],
            )
        elif remaining:
            options = {"/".join(j): j for j in remaining if j[0] != BENCH} or {
                "沪深300/走势": [BENCH, "走势"]
            }
            action = next(iter(options))
            note = "规则选择"
            if (
                ctx["ai"]
                and len(options) > 1
                and sum(
                    m.content.startswith("模型")
                    for m in messages[start:]
                    if isinstance(m, AIMessage)
                )
                < 1
            ):
                try:
                    action = choose(ctx, rows, list(options))
                    note = "模型选择"
                except LimitReached:
                    note = "模型额度已用完，规则接管"
                except Exception as exc:
                    code = getattr(exc, "status_code", None) or getattr(
                        getattr(exc, "response", None), "status_code", None
                    )
                    logging.warning(
                        "Model request failed: type=%s status=%s",
                        type(exc).__name__,
                        code,
                    )
                    why = {
                        400: "请求参数不兼容",
                        401: "密钥认证失败",
                        402: "余额不足",
                        403: "访问被拒绝",
                        404: "模型或地址不可用",
                        429: "请求限流",
                        503: "模型服务暂不可用",
                        422: "模型参数不被支持",
                    }.get(code)
                    if not why:
                        why = (
                            "请求超时"
                            if "timeout" in type(exc).__name__.lower()
                            else "连接异常或返回格式无效"
                        )
                    note = f"模型失败（{why}），规则接管"
            n, k = options[action]
            note += " · " + action
            if n == BENCH:
                call("benchmark", live=ctx["live"], reason=reason)
            elif k == "走势":
                call("prices", name=n, live=ctx["live"])
            elif k == "财务":
                call("revenue", name=n)
            else:
                call("valuation", name=n, scenario=ctx["scenario"])
        elif not any(m.name == "write_file" for m in results):
            call(
                "write_file",
                file_path="/evidence.json",
                content=json.dumps(rows, ensure_ascii=False, indent=2),
            )
        elif sum(m.name == "write_file" for m in results) == 1:
            call(
                "write_file",
                file_path="/brief.md",
                content=brief(rows)
                + ("\n\n### 追问依据\n" + ctx["basis"] if ctx.get("basis") else ""),
            )
        return ChatResult(
            generations=[
                ChatGeneration(
                    message=AIMessage(
                        content=note if calls else "已完成", tool_calls=calls
                    )
                )
            ]
        )


def agent(path):
    return create_deep_agent(
        model=ResearchModel(),
        tools=[prices, valuation, revenue, benchmark],
        middleware=[TodoListMiddleware()],
        checkpointer=SqliteSaver(sqlite3.connect(path, check_same_thread=False)),
        system_prompt="只读研究，逐步核对字段。禁止预测、交易建议与收益承诺。",
    )
