#!/usr/bin/env python3
"""按真实渲染的 PDF 逐行测量「有没有写满」，不再靠估。

用法：
    python3 check_fill.py --pdf 简历.pdf [--json resume.json] [--limit 0.93]

输出 JSON：
    {"ok": bool, "warnings": [...], "lines": [{"org","idx","n","fill","gap_chars","text"}]}

判定：每条 bullet（含续行、note 行、专业技能行）的末行填充率必须 ≥ --limit（默认 93%），
且不超过 2 行。1 行要写满 1 行，2 行要写满 2 行，不许留半行。
"""
import argparse
import json
import sys
from collections import Counter

try:
    import pdfplumber
except ImportError:  # pragma: no cover
    pdfplumber = None

BULLET = "•"
DEFAULT_LIMIT = 0.93
MAX_LINES = 2


def _page_lines(page):
    """把一页的字符按「视觉行」聚合：同一基线上的公司名与右对齐日期要合成一行。"""
    chars = [c for c in page.chars if c["text"].strip()]
    rows = {}
    for c in chars:
        key = round(c["top"] / 2.0)  # 先按 2pt 粗分
        rows.setdefault(key, []).append(c)
    groups = []
    for key in sorted(rows):
        cs = sorted(rows[key], key=lambda c: c["x0"])
        top = min(c["top"] for c in cs)
        if groups and abs(top - groups[-1]["top"]) < 6.0:
            groups[-1]["chars"].extend(cs)
            groups[-1]["top"] = min(groups[-1]["top"], top)
        else:
            groups.append({"top": top, "chars": list(cs)})
    lines = []
    for g in groups:
        cs = sorted(g["chars"], key=lambda c: c["x0"])
        lines.append({
            "x0": min(c["x0"] for c in cs),
            "x1": max(c["x1"] for c in cs),
            "top": g["top"],
            "bottom": max(c["bottom"] for c in cs),
            "text": "".join(c["text"] for c in cs),
            "chars": cs,
        })
    return lines


def _margin(lines, page_width):
    """左边距 = 所有行 x0 的最小值（正文左边界）；右边距对称。"""
    if not lines:
        return 56.7
    left = Counter(round(l["x0"], 1) for l in lines).most_common(1)[0][0]
    left = min(left, min(l["x0"] for l in lines) + 1)
    left = sorted(l["x0"] for l in lines)[0]
    # 取出现次数最多的左对齐值（bullet 行和标题行都从正文左边开始）
    counts = Counter(round(l["x0"], 1) for l in lines if not l["text"].startswith(" "))
    if counts:
        cand = counts.most_common(1)[0][0]
        if page_width - cand > 200:
            left = cand
    return left


def measure(pdf_path, data=None, limit=DEFAULT_LIMIT):
    """逐行实测。bullet 和「单行条目」（条目说明行、专业技能行）都算在内。"""
    if pdfplumber is None:
        return {"ok": True, "warnings": [], "lines": [],
                "note": "未安装 pdfplumber，跳过实测；只信估算值"}
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        pw, ph = float(page.width), float(page.height)
        lines = _page_lines(page)

    left = _margin(lines, pw)
    right = pw - left

    titles = set()
    meta = []
    if data:
        for sec in data.get("sections", []):
            if sec.get("title"):
                titles.add(sec["title"].strip())
            if sec.get("type", "entries") != "entries":
                continue
            for item in sec.get("items", []):
                org = item.get("org") or item.get("title") or ""
                for i, b in enumerate(item.get("bullets", []), 1):
                    meta.append((org, i, str(b)))

    # 页头（姓名 / 联系方式 / 求职意向）不参与判定：它不是补内容的地方
    body_top = 0.0
    for ln in lines:
        if ln["text"].strip() in titles:
            body_top = ln["top"]
            break

    items, pending = [], None
    for ln in lines:
        t = ln["text"].strip()
        if not t or t in titles or ln["top"] < body_top:
            pending = None
            continue
        if t.startswith(BULLET):
            pending = {"kind": "bullet", "lines": [ln]}
            items.append(pending)
        elif pending and pending["kind"] == "bullet" and ln["x0"] > left + 4 and len(pending["lines"]) < 6:
            pending["lines"].append(ln)
        else:
            pending = {"kind": "line", "lines": [ln]}
            items.append(pending)

    report, warns, k = [], [], 0
    for it in items:
        group = it["lines"]
        first, last = group[0], group[-1]
        avail = right - last["x0"]
        if avail <= 0:
            continue
        used = last["x1"] - last["x0"]
        fill = used / avail
        n = len(group)
        chars = sum(len(l["text"].strip()) for l in group)
        width = sum(l["x1"] - l["x0"] for l in group)
        # 汉字按 1 字宽 = 字号，西文按 0.5 折算，这样给的「还差几字」才对得上人的直觉
        sizes = [c["size"] for l in group for c in l["chars"] if c["size"]]
        em = sorted(sizes)[len(sizes) // 2] if sizes else 10.0
        now_chars = width / em
        need_chars = max(0.0, limit * avail - used) / em
        gap_chars = need_chars
        if it["kind"] == "bullet":
            org, idx, text = meta[k] if k < len(meta) else ("", k + 1, first["text"])
            k += 1
            label = f"「{org}」第 {idx} 条"
        else:
            org, idx, text = "", 0, first["text"]
            label = f"「{first['text'].strip()[:14]}」这一行"

        if n > MAX_LINES:
            warns.append(f"{label}排了 {n} 行（上限 {MAX_LINES} 行），压到 2 行内")
        elif fill < limit:
            warns.append(f"{label} {n} 行、末行只占 {fill:.0%}（这一条现在约 {now_chars:.0f} 字），"
                         f"补约 {gap_chars:.0f} 字就能写满（补方法/规模/结果，别灌水）")
        report.append({"kind": it["kind"], "org": org, "idx": idx, "n": n,
                       "fill": round(fill, 3), "now_chars": round(now_chars),
                       "gap_chars": round(gap_chars, 1), "text": first["text"][:20]})

    body = [l for l in lines if l["x0"] >= left - 1]
    bottom_gap = None
    if body:
        bottom_gap = (ph - left) - max(l["bottom"] for l in body)

    return {"ok": not warns, "warnings": warns, "lines": report,
            "margin": round(left, 1), "content_w": round(right - left, 1),
            "bottom_gap_pt": None if bottom_gap is None else round(bottom_gap, 1)}


def main():
    ap = argparse.ArgumentParser(description="逐行实测 PDF 是否写满")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--json", dest="src", default=None, help="resume.json，用于对回条目名")
    ap.add_argument("--limit", type=float, default=DEFAULT_LIMIT)
    a = ap.parse_args()
    data = None
    if a.src:
        with open(a.src, encoding="utf-8") as f:
            data = json.load(f)
    r = measure(a.pdf, data, a.limit)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())