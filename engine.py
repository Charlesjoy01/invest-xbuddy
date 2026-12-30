"""Deterministic financial fixtures, not actual company data."""

import json, logging

stocks = {
    "贵州茅台": ("600519", [100, 103, 101, 108, 106, 112], 31, 12),
    "五粮液": ("000858", [100, 98, 102, 101, 104, 105], 19, 6),
    "宁德时代": ("300750", [100, 96, 107, 111, 108, 117], 26, 16),
    "比亚迪": ("002594", [100, 105, 102, 110, 115, 114], 23, 10),
}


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
