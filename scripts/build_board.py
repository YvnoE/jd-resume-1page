#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「JD ↔ 我的能力」比对画板（单文件 HTML，可直接打印/截图）。

用法：
    python3 build_board.py --in board.json --out 画板.html
    python3 build_board.py --in board.json --out 画板.html --css ../assets/board.css

输入 JSON：
{
  "job": {"title": "...", "company": "...", "city": "...", "source": "..."},
  "candidate": {"name": "...", "years": "3 年 8 个月"},
  "tags": [
    {"name": "LTC 端到端流程", "group": "硬技能", "level": "must",
     "status": "hit", "evidence": "梳理 26 个节点"},
    ...
  ],
  "gates": [{"name": "3 年以上流程经验", "ok": true, "note": "3 年 8 个月"}],
  "note": "可选，底部补充说明"
}

脚本自己算分数、结论、缺口清单，不要在外面手算后写死。
status 取值：hit / partial / miss。level 取值：must / nice。
"""
import argparse
import json
import os
import sys
from xml.sax.saxutils import escape

GROUPS = ["硬技能", "领域经验", "软素质"]
ALIAS = {"成果要求": "领域经验"}  # 旧数据兼容
WEIGHT = {"must": 3.0, "nice": 1.5}
STATUS_VALUE = {"hit": 1.0, "partial": 0.5, "miss": 0.0}
STATUS_CN = {"hit": "已具备", "partial": "部分具备", "miss": "缺口"}

VERDICT = [
    (80, "strong", "强匹配", "简历基本对上岗位，重点改措辞和排序，把最相关的那段顶到最前。"),
    (65, "ok", "可投", "能投，先把下面的缺口补上或换成相近说法，再投更稳。"),
    (50, "weak", "需补短板", "缺口偏多，建议先补 1 个硬技能证据（项目/证书/内部转岗），否则容易被卡在初筛。"),
    (0, "no", "不建议直接投", "现有材料与岗位差距明显，建议先找过渡岗位，或换同行业的相邻岗位。"),
]


def score_of(tags):
    w_sum = sum(WEIGHT.get(t.get("level", "must"), 3.0) for t in tags)
    if w_sum <= 0:
        return 0
    got = sum(WEIGHT.get(t.get("level", "must"), 3.0) * STATUS_VALUE.get(t.get("status"), 0)
              for t in tags)
    return int(round(got / w_sum * 100))


def verdict_of(score):
    for line, cls, label, text in VERDICT:
        if score >= line:
            return cls, label, text
    return "no", "不建议直接投", ""


ADVICE = {
    "now": ("现在就投", "#15803d", "新鲜岗位 + 高匹配，别磨了"),
    "ok": ("可以投", "#1f4e79", "条件正常，改完就投"),
    "wait": ("再等等", "#b45309", "岗位可能已不活跃，先把简历改到能打"),
    "skip": ("不建议投", "#b91c1c", "僵尸岗或明显错配，投了也进备胎池"),
}


def advice_of(sig):
    """按更新天数 + HR 活跃状态给投递建议；sig.advice 可强制指定。"""
    if not sig:
        return None
    if sig.get("advice") in ADVICE:
        return sig["advice"]
    days = sig.get("fresh_days")
    hr = str(sig.get("hr_active") or "")
    stale_hr = any(k in hr for k in ("不活跃", "7 天", "7天", "一周", "两周")) or \
        any(k in hr for k in ("15 天", "15天", "30 天", "30天"))
    if days is not None and days > 30:
        return "skip"
    if days is not None and days > 14:
        return "wait"
    if stale_hr:
        return "wait" if (days is None or days > 7) else "ok"
    if days is not None and days <= 3:
        return "now"
    return "ok"


def signals_html(sig):
    if not sig:
        return ""
    chips = []
    if sig.get("fresh_days") is not None:
        d = sig["fresh_days"]
        text = "今天更新" if d == 0 else f"{d} 天前更新"
        chips.append(("更新", text))
    for key, label in (("headcount", "招聘人数"), ("hr_active", "HR 状态"),
                       ("reply_rate", "回复率"), ("applicants", "投递热度")):
        if sig.get(key):
            chips.append((label, str(sig[key])))
    adv = advice_of(sig)
    out = []
    if adv:
        label, color, _ = ADVICE[adv]
        out.append(f'<span class="advice" style="background:{color}">投递建议：{escape(label)}</span>')
    for label, value in chips:
        out.append(f'<span class="sig"><i>{escape(label)}</i>{escape(value)}</span>')
    return '<div class="signals">' + "".join(out) + "</div>"


def donut(score, cls):
    r = 54
    c = 2 * 3.141592653589793 * r
    dash = c * score / 100.0
    colors = {"strong": "#15803d", "ok": "#1f4e79", "weak": "#b45309", "no": "#b91c1c"}
    col = colors.get(cls, "#1f4e79")
    return f'''<svg class="ring" viewBox="0 0 132 132" role="img" aria-label="匹配度 {score} 分">
  <circle cx="66" cy="66" r="{r}" fill="none" stroke="#eef1f4" stroke-width="13"/>
  <circle cx="66" cy="66" r="{r}" fill="none" stroke="{col}" stroke-width="13"
    stroke-linecap="round" stroke-dasharray="{dash:.1f} {c - dash:.1f}"
    transform="rotate(-90 66 66)"/>
  <text x="66" y="63" text-anchor="middle" font-size="30" font-weight="700" fill="{col}"
    font-family="PingFang SC, Microsoft YaHei, sans-serif">{score}</text>
  <text x="66" y="82" text-anchor="middle" font-size="10" fill="#6b7280"
    font-family="PingFang SC, Microsoft YaHei, sans-serif">匹配度</text>
</svg>'''


def tag_html(t, with_status):
    cls = ["tag"]
    if with_status:
        cls.append(t.get("status", "miss"))
    else:
        cls.append("must" if t.get("level", "must") == "must" else "nice")
    title = t.get("evidence") or ("JD 要求" if not with_status else "")
    title_attr = f' title="{escape(title)}"' if title else ""
    dot = '<span class="dot"></span>' if with_status else ""
    return f'<span class="{" ".join(cls)}"{title_attr}>{dot}{escape(t.get("name", ""))}</span>'


def wall(tags, with_status):
    blocks = []
    norm = [dict(t, group=ALIAS.get(t.get("group"), t.get("group", "硬技能"))) for t in tags]
    tags = norm
    for g in GROUPS:
        items = [t for t in tags if t.get("group", "硬技能") == g]
        if not items:
            continue
        blocks.append(
            '<div class="group"><div class="glabel">{}</div><div class="tags">{}</div></div>'.format(
                escape(g), "".join(tag_html(t, with_status) for t in items)))
    # 未归类的
    other = [t for t in tags if t.get("group") not in GROUPS]
    if other:
        blocks.append('<div class="group"><div class="glabel">其他</div><div class="tags">{}</div></div>'
                      .format("".join(tag_html(t, with_status) for t in other)))
    return "".join(blocks)


def compare_rows(tags):
    order = {"miss": 0, "partial": 1, "hit": 2}
    rows = []
    for t in sorted(tags, key=lambda x: (order.get(x.get("status"), 3),
                                         -WEIGHT.get(x.get("level"), 3))):
        if t.get("status") == "hit":
            continue
        ev = (t.get("evidence") or "").strip()
        if t.get("status") == "hit":
            body = f'<span class="ev">{escape(ev)}</span>' if ev else "<span class=\"ev\">简历中有直证</span>"
        elif t.get("status") == "partial":
            body = f'<span class="ev">{escape(ev)}</span>' if ev else '<span class="ev">方向对，但行业/工具/规模不同</span>'
        else:
            body = '<span class="ev">简历中无相关证据</span>'
        label = "必须" if t.get("level") == "must" else "加分"
        rows.append(
            '<div class="row"><div class="k">{} · {}</div><div class="v"><b>{}</b><br>{}</div></div>'
            .format(escape(label), STATUS_CN.get(t.get("status"), "缺口"),
                    escape(t.get("name", "")), body))
    return "".join(rows)


def gap_html(tags):
    out = []
    for t in tags:
        if t.get("status") == "hit":
            continue
        how = (t.get("how") or "").strip()
        why = (t.get("why") or "").strip()
        if not why:
            if t.get("status") == "partial":
                why = "有相关经历，但和 JD 的场景/工具/规模不完全一致"
            else:
                why = ("岗位明确要求" if t.get("level") == "must" else "岗位加分项") + "，简历里没有直接证据"
        cls = "gap partial" if t.get("status") == "partial" else "gap"
        h = f'<div class="how">{escape(how)}</div>' if how else ""
        ev = (t.get("evidence") or "").strip()
        ev_html = f'<div class="ev">你的情况：{escape(ev)}</div>' if ev else ""
        label = "必须项" if t.get("level") == "must" else "加分项"
        out.append(
            f'<div class="{cls}"><div class="gtitle"><b>{escape(t.get("name",""))}</b>'
            f'<span class="gl">{label} · {STATUS_CN.get(t.get("status"), "缺口")}</span></div>'
            f'<div class="why">{escape(why)}</div>{ev_html}{h}</div>')
    return "".join(out) or '<div class="gap partial">没有明显缺口，重点是把已有证据写得更具体。</div>'


def main():
    ap = argparse.ArgumentParser(description="生成能力比对画板 HTML")
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", dest="dst", required=True)
    ap.add_argument("--css", dest="css", default=None, help="board.css 路径，默认读 ../assets/board.css")
    ap.add_argument("--mode", choices=["board", "score"], default="board",
                    help="board=完整画板；score=只出单张分数卡（需要一张图时用）")
    a = ap.parse_args()

    with open(a.src, encoding="utf-8") as f:
        d = json.load(f)

    here = os.path.dirname(os.path.abspath(__file__))
    css_path = a.css or os.path.join(here, "..", "assets", "board.css")
    try:
        with open(css_path, encoding="utf-8") as f:
            css = f.read()
    except OSError:
        css = "body{font-family:sans-serif;padding:24px}"

    job = d.get("job", {})
    cand = d.get("candidate", {})
    tags = d.get("tags", [])
    gates = d.get("gates", [])
    score = d.get("score") if isinstance(d.get("score"), int) else score_of(tags)
    cls, label, text = verdict_of(score)

    if a.mode == "score":
        sub = " · ".join([x for x in [job.get("title"), job.get("company")] if x])
        card = f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>匹配度</title>
<style>
{css}
body{{background:#fff;padding:18px;margin:0}}
.card{{width:520px;padding:22px 24px;display:flex;align-items:center;gap:20px;
  border:1px solid #e5e7eb;border-radius:14px;margin:0}}
.card .ring{{width:140px;height:140px;flex:none}}
.card .pill{{display:inline-block;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;color:#fff;margin-bottom:6px}}
.card .t h2{{margin:0 0 4px;font-size:17px}}
.card .t .s{{font-size:11.5px;color:#6b7280;margin-bottom:10px}}
.card .t .d{{font-size:12px;color:#4b5563;line-height:1.7;margin:8px 0 0}}
</style></head>
<body><div class="card">
  {donut(score, cls)}
  <div class="t">
    <span class="pill {cls}">{escape(label)}</span>
    <h2>匹配度 {score} 分</h2>
    <div class="s">{escape(sub)}</div>
    <div class="d">{escape(text)}</div>
  </div>
</div></body></html>'''
        with open(a.dst, "w", encoding="utf-8") as f:
            f.write(card)
        print(json.dumps({"out": a.dst, "mode": "score", "score": score, "verdict": label},
                         ensure_ascii=False))
        return 0

    must_cnt = sum(1 for t in tags if t.get("level") == "must")
    hit_cnt = sum(1 for t in tags if t.get("status") == "hit")
    miss_cnt = sum(1 for t in tags if t.get("status") == "miss")

    gates_html = ""
    if gates:
        gates_html = '<div class="gates">' + "".join(
            '<span class="gate {}">{}{}</span>'.format(
                "ok" if g.get("ok") else "bad",
                "✓ " if g.get("ok") else "✕ ",
                escape(g.get("name", "") + (("（" + g["note"] + "）") if g.get("note") else "")))
            for g in gates) + "</div>"

    sub_bits = []
    if job.get("company"):
        sub_bits.append("<b>{}</b>".format(escape(job["company"])))
    if job.get("city"):
        sub_bits.append(escape(job["city"]))
    if cand.get("name"):
        sub_bits.append("候选人：{}".format(escape(cand["name"])))
    if cand.get("years"):
        sub_bits.append("经验：{}".format(escape(cand["years"])))

    html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>能力比对 · {escape(job.get("title","目标岗位"))}</title>
<style>
{css}
</style>
</head>
<body>
<div class="board">

  <div class="head">
    <div>
      <h1>{escape(job.get("title") or "目标岗位")}</h1>
      <div class="sub">{(" · ".join(sub_bits)) or "JD 与简历能力比对"}</div>
    </div>
    <div class="brand">
      <strong>{hit_cnt} / {len(tags)} 已具备</strong>
      必须项 {must_cnt} · 缺口 {miss_cnt}
    </div>
  </div>

  <div class="scorebar">
    {donut(score, cls)}
    <div class="verdict">
      <span class="pill {cls}">{escape(label)}</span>
      <h2>匹配度 {score} 分</h2>
      <p>{escape(text)}</p>
    </div>
  </div>
  {gates_html}
  {signals_html(d.get("signals"))}

  <div class="sec">
    <h3>JD 要什么<span>深色=必须，浅色=加分</span></h3>
    <div class="wall">{wall(tags, False)}</div>
  </div>

  <div class="sec">
    <h3>我具备什么<span>绿=已具备，黄=部分具备，红=缺口</span></h3>
    <div class="wall">{wall(tags, True)}</div>
  </div>

  <div class="sec">
    <h3>要补什么<span>黄=换个说法就能补上，红=真缺，需补证据</span></h3>
    <div class="gaps">{gap_html(tags)}</div>
  </div>

  <div class="legend">
    <span><i style="background:#1f4e79"></i>必须项</span>
    <span><i style="background:#d6dee7"></i>加分项</span>
    <span><i style="background:#bbf7d0"></i>已具备</span>
    <span><i style="background:#fde68a"></i>部分具备</span>
    <span><i style="background:#fecaca"></i>缺口</span>
  </div>

  <div class="foot">{escape(d.get("note") or "匹配度是内部口径，按必须 3 分 / 加分 1.5 分、命中 1 / 部分 0.5 / 缺口 0 加权计算，不等同于企业 ATS 的真实评分，也不承诺面试结果。")}</div>

</div>
</body>
</html>
'''
    with open(a.dst, "w", encoding="utf-8") as f:
        f.write(html)

    adv = advice_of(d.get("signals"))
    print(json.dumps({"out": a.dst, "score": score, "verdict": label,
                      "must": must_cnt, "hit": hit_cnt, "miss": miss_cnt,
                      "apply_advice": ADVICE[adv][0] if adv else None},
                     ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())