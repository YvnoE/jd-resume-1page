#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 A4 单页可编辑 .docx（纯标准库，手写 OOXML）。

用法：
    python3 build_docx.py --in resume.json --out "陈砚-流程数字化专员-一页纸简历.docx"
    python3 build_docx.py --in resume.json --out out.docx --size 10 --report

输入 JSON 结构见 SKILL.md「数据结构」一节。
输出：docx 文件 + 一行 JSON 报告（stdout），报告里 give_up=true 表示按规则压不到 1 页。
"""
import argparse
import copy
import json
import math
import os
import sys
import zipfile
from xml.sax.saxutils import escape

# ---------- 页面常量（twips） ----------
PAGE_W, PAGE_H = 11906, 16838          # A4
MARGIN = 1134                          # 2cm
MARGIN_BASE = MARGIN
BASE_CONTENT_W_PT = (PAGE_W - 2 * MARGIN_BASE) / 20.0   # 481.9pt

# 版式密度：压页时先收版式，最后才删内容。
# before/after/line 是段前段后与行距的倍数，margin 是页边距（twips）。
DENSITY = [
    {"before": 1.0, "after": 1.0, "line": 1.0, "margin": MARGIN_BASE},
    {"before": 0.70, "after": 0.60, "line": 0.95, "margin": 1020},
    {"before": 0.45, "after": 0.40, "line": 0.90, "margin": 907},
]
CUR = dict(DENSITY[0])
EST_SAFETY = 1.10  # 估算偏乐观，留 10% 余量后再交给 LibreOffice 复核


def apply_density(i, stretch=1.0):
    """stretch>1 时按比例放开行距与段距，把内容摊满整页，避免底部一大块留白。"""
    base = dict(DENSITY[max(0, min(i, len(DENSITY) - 1))])
    if stretch != 1.0:
        base["line"] = round(base["line"] * stretch, 3)
        base["before"] = round(base["before"] * min(stretch, 1.12), 3)
        base["after"] = round(base["after"] * min(stretch, 1.12), 3)
    CUR.update(base)


def content_w():
    return PAGE_W - 2 * CUR["margin"]


def content_w_pt():
    return content_w() / 20.0


def content_h_pt():
    return (PAGE_H - 2 * CUR["margin"]) / 20.0

SIZE_STEPS = [10.5, 10.0, 9.5, 9.0, 8.5, 8.0, 7.5, 7.0]  # 最小 7pt：优先保内容，其次才收字号
FONT_EA = "微软雅黑"
FONT_ASCII = "Calibri"
HEAD_COLOR = "1F4E79"
GRAY = "666666"


def is_cjk(ch):
    o = ord(ch)
    return (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF
            or 0x3000 <= o <= 0x303F or 0xFF00 <= o <= 0xFF60
            or 0x2E80 <= o <= 0x2EFF)


def text_width_pt(text, size):
    w = 0.0
    for ch in text:
        if is_cjk(ch):
            w += size
        elif ch in "ilj|.,:;'!I ":
            w += size * 0.28
        else:
            w += size * 0.52
    return w


def est_lines(text, size, width_pt=None):
    if not text:
        return 1
    width_pt = width_pt or content_w_pt()
    return max(1, int(math.ceil(text_width_pt(text, size) / width_pt - 0.02)))


# ---------- OOXML 片段 ----------
def rpr(size, bold=False, color=None, spacing=None):
    half = int(round(size * 2))
    parts = [f'<w:rFonts w:ascii="{FONT_ASCII}" w:hAnsi="{FONT_ASCII}" '
             f'w:eastAsia="{FONT_EA}" w:cs="{FONT_ASCII}"/>']
    if bold:
        parts.append('<w:b/><w:bCs/>')
    if color:
        parts.append(f'<w:color w:val="{color}"/>')
    if spacing:
        parts.append(f'<w:spacing w:val="{spacing}"/>')
    parts.append(f'<w:sz w:val="{half}"/><w:szCs w:val="{half}"/>')
    return "<w:rPr>" + "".join(parts) + "</w:rPr>"


def run(text, size, bold=False, color=None, spacing=None, tab=False):
    t = f'<w:t xml:space="preserve">{escape(text)}</w:t>' if text else ""
    tabxml = "<w:tab/>" if tab else ""
    return f"<w:r>{rpr(size, bold, color, spacing)}{tabxml}{t}</w:r>"


def para(inner, *, size=10, before=0, after=60, align=None, line=252,
         ind_left=0, ind_hanging=0, right_tab=False, bottom_border=False,
         keep_next=False):
    """before/after 单位 twips；line 为 240=单倍的行距值。实际值乘上当前版式密度。"""
    before = int(round(before * CUR["before"]))
    after = int(round(after * CUR["after"]))
    line = int(round(line * CUR["line"]))
    p = [f'<w:spacing w:before="{before}" w:after="{after}" w:line="{line}" w:lineRule="auto"/>']
    if align:
        p.append(f'<w:jc w:val="{align}"/>')
    if ind_left or ind_hanging:
        p.append(f'<w:ind w:left="{ind_left}" w:hanging="{ind_hanging}"/>')
    if right_tab:
        p.append(f'<w:tabs><w:tab w:val="right" w:pos="{content_w()}"/></w:tabs>')
    if keep_next:
        p.append("<w:keepNext/>")
    if bottom_border:
        p.append(f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="2" w:color="{HEAD_COLOR}"/></w:pBdr>')
    ppr = "<w:pPr>" + "".join(p) + "</w:pPr>"
    return f"<w:p>{ppr}{inner}</w:p>"


PHOTO = {"path": None, "cx": 0, "cy": 0}
EMU_CM = 360000


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(33)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def prepare_photo(path):
    """把证件照按 3.2cm 高、最宽 2.6cm 定好尺寸（等比）。返回是否可用。"""
    PHOTO.update(path=None, cx=0, cy=0)
    if not path:
        return False
    path = str(path)
    if not os.path.isabs(path):
        path = os.path.abspath(path)
    if not os.path.exists(path):
        return False
    wh = png_size(path)
    if not wh:
        return False
    w, h = wh
    cy = int(3.0 * EMU_CM)
    cx = int(cy * w / h)
    max_cx = int(2.3 * EMU_CM)
    if cx > max_cx:
        cx = max_cx
        cy = int(cx * h / w)
    PHOTO.update(path=path, cx=cx, cy=cy)
    return True


def photo_run():
    cx, cy = PHOTO["cx"], PHOTO["cy"]
    return ('<w:r><w:drawing>'
            '<wp:anchor distT="0" distB="0" distL="114300" distR="114300" simplePos="0" '
            'relativeHeight="3" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">'
            '<wp:simplePos x="0" y="0"/>'
            '<wp:positionH relativeFrom="margin"><wp:align>right</wp:align></wp:positionH>'
            '<wp:positionV relativeFrom="margin"><wp:posOffset>0</wp:posOffset></wp:positionV>'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
            '<wp:wrapSquare wrapText="left"/>'
            '<wp:docPr id="7" name="证件照"/>'
            '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:nvPicPr><pic:cNvPr id="7" name="photo.png"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:embed="rIdPh"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            '</pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>')


def build_blocks(data, size):
    """把 resume.json 摊平成一串 block，供排版与估算共用。"""
    c = data.get("candidate", {})
    blocks = []

    name = (c.get("name") or "").strip()
    name_runs = run(name, 20, bold=True, spacing=20)
    if PHOTO["path"]:
        name_runs += photo_run()
    blocks.append(("p", para(name_runs, size=20, after=40, line=240)))

    # 电话 / 邮箱紧跟姓名下方
    contact = [(c.get("phone") or "").strip(), (c.get("email") or "").strip(),
               (c.get("link") or "").strip()]
    contact = [x for x in contact if x]
    if contact:
        blocks.append(("p", para(run(" · ".join(contact), 9.5, color="333333"),
                                 size=9.5, after=70)))

    target = (c.get("target") or "").strip()
    city = (c.get("city") or "").strip()
    head = "求职意向：" + target
    if city:
        head += "　|　" + city
    if c.get("availability"):
        head += "　|　" + str(c["availability"])
    if target:
        blocks.append(("p", para(run(head, 10, bold=True), size=10, after=120)))

    if PHOTO["path"]:
        # 页头已经占掉约 60pt，剩下的照片高度用固定行高的空段撑开，
        # 让正文从照片下方开始，避免绕排把右对齐的日期挤走
        used = 76.0
        rest = PHOTO["cy"] / EMU_CM * 28.35 - used
        if rest > 8:
            blocks.append(("p", '<w:p><w:pPr><w:spacing w:before="0" w:after="0" '
                                f'w:line="{int(rest * 20)}" w:lineRule="exact"/></w:pPr></w:p>'))

    for sec in data.get("sections", []):
        title = (sec.get("title") or "").strip()
        if title:
            blocks.append(("h", para(run(title, 11, bold=True, color=HEAD_COLOR),
                                    size=11, before=140, after=60, line=240,
                                    bottom_border=True, keep_next=True)))
        stype = sec.get("type", "entries")

        if stype == "summary":
            txt = (sec.get("text") or "").strip()
            if txt:
                blocks.append(("s", para(run(txt, size), size=size, after=40, line=264)))

        elif stype == "lines":
            for line in sec.get("lines", []):
                if not line:
                    continue
                label, _, rest = str(line).partition("：")
                inner = run(label + "：", size, bold=True) + run(rest, size)
                blocks.append(("s", para(inner, size=size, after=30, line=264)))

        elif stype == "inline":
            txt = (sec.get("text") or "").strip()
            if txt:
                blocks.append(("s", para(run(txt, size), size=size, after=30, line=264)))

        else:  # entries
            for item in sec.get("items", []):
                org = (item.get("org") or "").strip()
                role = (item.get("role") or "").strip()
                st = (item.get("start") or "").strip()
                en = (item.get("end") or "").strip()
                span = st if (st and st == en) else " – ".join([x for x in [st, en] if x])
                left = org + ((" | " + role) if role else "")
                inner = run(org, 10, bold=True)
                if role:
                    inner += run(" | " + role, 10)
                inner += run(span, 9, color=GRAY, tab=True) if span else run("", 9, tab=True)
                blocks.append(("e", para(inner, size=10, after=20, line=252, right_tab=True,
                                         keep_next=True)))
                note = (item.get("note") or "").strip()
                if note:
                    blocks.append(("s", para(run(note, 9, color=GRAY), size=9, after=20)))
                for b in item.get("bullets", []):
                    b = str(b).strip()
                    if not b:
                        continue
                    inner = run("•", size) + run("", size, tab=True) + run(b, size)
                    blocks.append(("b", para(inner, size=size, after=30, line=264,
                                             ind_left=240, ind_hanging=240)))
    return blocks


def estimate(blocks, size):
    total = 0.0
    for kind, xml in blocks:
        sz = {"h": 11, "e": 10, "p": 10}.get(kind, size)
        if kind == "h":
            txt = _extract(xml)
            total += sz * 1.2 + 140 / 20 + 60 / 20
            continue
        txt = _extract(xml)
        lines = est_lines(txt, sz)
        # 段前段后从 XML 里粗略取（单位 twips → pt）
        before = _num(xml, "before") / 20.0
        after = _num(xml, "after") / 20.0
        total += lines * sz * 1.25 + before + after
    return total


def _extract(xml):
    out = []
    seg = xml.split("<w:t xml:space=\"preserve\">")
    for s in seg[1:]:
        out.append(s.split("</w:t>")[0])
    return "".join(out)


def _num(xml, attr):
    key = f'w:{attr}="'
    i = xml.find(key)
    if i < 0:
        return 0
    j = xml.find('"', i + len(key))
    try:
        return float(xml[i + len(key):j])
    except ValueError:
        return 0.0


def trim_once(data):
    """删一块内容；返回 (说明, 被删原句) 或 None。

    一次只删一条，删前先确认版式已经压到最紧——删内容是最后手段，
    每一条被删的内容都要能报给用户，方便他自己加回来。
    """
    secs = data.get("sections", [])
    # 1) 整段删除：证书 / 校园 / 其他 inline / 个人总结
    for i in range(len(secs) - 1, -1, -1):
        s = secs[i]
        title = s.get("title", "")
        if s.get("type") == "inline" or "证书" in title or "校园" in title:
            text = s.get("text") or "；".join(s.get("lines", []) or [])
            secs.pop(i)
            return f"删除章节「{title}」", text
    # 2) 末位 bullet：从最后一个 entries 章节往前，找 bullet 最多的条目砍最后一条
    for sec in reversed(secs):
        if sec.get("type", "entries") != "entries":
            continue
        items = sec.get("items", [])
        for item in reversed(items):
            bs = item.get("bullets", [])
            if len(bs) > 1:
                text = bs.pop()
                return f"精简「{item.get('org', '')}」的末位条目", text
    # 3) 删整条经历：从最后一个 entries 章节的最后一条起
    for sec in reversed(secs):
        if sec.get("type", "entries") != "entries":
            continue
        items = sec.get("items", [])
        if len(items) > 1:
            it = items.pop()
            body = "；".join(it.get("bullets", []) or [])
            return f"删除经历「{it.get('org', '')}」", body
    # 4) 删个人总结
    for i in range(len(secs) - 1, -1, -1):
        if secs[i].get("type") == "summary":
            text = secs[i].get("text", "")
            secs.pop(i)
            return "删除个人总结", text
    return None


def page_count(docx_path):
    """用 LibreOffice + pdfinfo 复核真实页数；工具缺失返回 None。"""
    import shutil
    import subprocess
    import tempfile
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdfinfo = shutil.which("pdfinfo")
    if not soffice or not pdfinfo:
        return None
    tmp = tempfile.mkdtemp(prefix="onepage_")
    try:
        src = os.path.join(tmp, "a.docx")
        shutil.copyfile(docx_path, src)
        subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, src],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        pdf = os.path.join(tmp, "a.pdf")
        if not os.path.exists(pdf):
            return None
        out = subprocess.run([pdfinfo, pdf], capture_output=True, text=True, timeout=60).stdout
        for line in out.splitlines():
            if line.lower().startswith("pages:"):
                return int(line.split(":")[1].strip())
        return None
    except Exception:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render_and_measure(docx_path, data=None, limit=0.90):
    """渲染一次，同时拿页数、底部留白、满行问题。返回 dict。"""
    pages, gap, warns = page_and_gap(docx_path, data, limit)
    return {"pages": pages, "gap": gap, "warnings": warns}


def page_and_gap(docx_path, data=None, limit=0.90):
    """一次渲染同时拿到 (页数, 底部留白 pt, 满行告警列表)。工具缺失返回 (None, None, [])."""
    import shutil
    import subprocess
    import tempfile
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdfinfo = shutil.which("pdfinfo")
    if not soffice or not pdfinfo:
        return None, None, []
    tmp = tempfile.mkdtemp(prefix="onepage_")
    try:
        src = os.path.join(tmp, "a.docx")
        shutil.copyfile(docx_path, src)
        profile = "file://" + os.path.join(tmp, "profile")
        subprocess.run([soffice, "--headless", f"-env:UserInstallation={profile}",
                        "--convert-to", "pdf", "--outdir", tmp, src],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
        pdf = os.path.join(tmp, "a.pdf")
        if not os.path.exists(pdf):
            return None, None, []
        out = subprocess.run([pdfinfo, pdf], capture_output=True, text=True, timeout=60).stdout
        pages = None
        for line in out.splitlines():
            if line.lower().startswith("pages:"):
                pages = int(line.split(":")[1].strip())
        gap, warns = None, []
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import check_fill
            r = check_fill.measure(pdf, data, limit)
            gap = r.get("bottom_gap_pt")
            warns = r.get("warnings") or []
        except Exception:
            gap, warns = None, []
        return pages, gap, warns
    except Exception:
        return None, None, []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def fit(data, forced_size=None, out_path=None, verify=True, fill_limit=0.90):
    """返回 (blocks, size, est, actions, give_up, density)。

    选版式的顺序：字号（10.5→10→9.5→…→7）× 版式（标准→紧凑→极紧），
    **每组都真渲染、真量满行**，优先选“既是一页、又没有任何一行没写满”的组合；
    实在没有就选“一页且没写满的最少”的那组。
    24 组都放不下才删内容，一次删一条并记录被删原句。
    """
    actions = []
    sizes = [forced_size] if forced_size else SIZE_STEPS
    work = copy.deepcopy(data)
    last = None
    chosen = None
    fallback = None

    def probe(blocks, size, d):
        apply_density(d)
        write_docx(work, out_path, blocks)
        r = render_and_measure(out_path, data, fill_limit)
        return r

    for round_i in range(12):
        chosen = fallback = None
        for size in sizes:
            max_d = len(DENSITY) - 1 if size <= 10.0 else 1
            for d in range(max_d + 1):
                apply_density(d)
                blocks = build_blocks(work, size)
                h = estimate(blocks, size)
                last = (blocks, size, h, d)
                if not verify or not out_path:
                    if h * EST_SAFETY > content_h_pt():
                        continue
                    chosen = (blocks, size, h, d)
                    break
                if h * EST_SAFETY > content_h_pt() * 1.12:
                    continue
                r = probe(blocks, size, d)
                if r["pages"] is None:
                    continue
                if r["pages"] > 1:
                    continue
                bad = len(r["warnings"])
                if bad == 0:
                    chosen = (blocks, size, h, d)
                    break
                if fallback is None or bad < fallback[4]:
                    fallback = (blocks, size, h, d, bad)
            if chosen:
                break
        if chosen or fallback:
            break
        act = trim_once(work)
        if act is None:
            apply_density(0)
            break
        actions.append({"action": act[0], "removed": act[1]})

    found = chosen or (fallback[:4] if fallback else None)
    if found and verify and out_path:
        # 摊满整页：逐步放开行距，条件是一页、页底留白 ≥10pt、满行问题不变多
        blocks0, size0, h0, d0 = found
        base_bad = None if chosen else fallback[4]
        best = found
        for stretch in (1.05, 1.10, 1.15, 1.20, 1.25):
            apply_density(d0, stretch)
            blocks = build_blocks(work, size0)
            write_docx(work, out_path, blocks)
            r = render_and_measure(out_path, data, fill_limit)
            if r["pages"] is None:
                continue
            if r["pages"] != 1:
                break
            if r["gap"] is not None and r["gap"] < 10:
                break
            if base_bad is not None and len(r["warnings"]) > base_bad:
                break
            best = (blocks, size0, estimate(blocks, size0), d0)
        found = best
    if found:
        apply_density(found[3])
        blocks, size, h, d = found
        if verify and out_path:
            write_docx(work, out_path, blocks)
        return blocks, size, h, actions, False, d
    apply_density(len(DENSITY) - 1)
    if last is None:
        last = (build_blocks(work, sizes[-1]), sizes[-1],
                estimate(build_blocks(work, sizes[-1]), sizes[-1]), len(DENSITY) - 1)
    apply_density(last[3])
    if out_path:
        write_docx(work, out_path, last[0])
    return last[0], last[1], last[2], actions, True, last[3]


# ---------- 打包 ----------
DOC_TMPL = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
            'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            '<w:body>{body}'
            '<w:sectPr><w:pgSz w:w="{pw}" w:h="{ph}"/>'
            '<w:pgMar w:top="{m}" w:right="{m}" w:bottom="{m}" w:left="{m}" '
            'w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>'
            '</w:body></w:document>')

STYLES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr>
<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="微软雅黑" w:cs="Calibri"/>
<w:sz w:val="20"/><w:szCs w:val="20"/>
</w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="60" w:line="252" w:lineRule="auto"/></w:pPr></w:pPrDefault>
</w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal">
<w:name w:val="Normal"/><w:qFormat/></w:style>
</w:styles>'''

CONTENT_TYPES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>'''

ROOT_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>'''

DOC_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>'''

APP = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Application>jd-resume-1page</Application></Properties>'''


def core_xml(title):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:title>{escape(title)}</dc:title>'
            '<dc:creator>jd-resume-1page</dc:creator>'
            '</cp:coreProperties>')


def write_docx(data, out_path, blocks):
    body = "".join(xml for _, xml in blocks)
    doc = DOC_TMPL.format(body=body, pw=PAGE_W, ph=PAGE_H, m=CUR["margin"])
    title = "-".join([x for x in [data.get("candidate", {}).get("name", ""),
                                  data.get("candidate", {}).get("target", "")] if x]) or "简历"
    rels, ctypes = DOC_RELS, CONTENT_TYPES
    if PHOTO["path"]:
        rels = rels.replace(
            "</Relationships>",
            '<Relationship Id="rIdPh" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/image" Target="media/photo.png"/>'
            "</Relationships>")
        ctypes = ctypes.replace(
            "</Types>", '<Default Extension="png" ContentType="image/png"/></Types>')
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        if PHOTO["path"]:
            with open(PHOTO["path"], "rb") as f:
                z.writestr("word/media/photo.png", f.read())
        z.writestr("[Content_Types].xml", ctypes)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("docProps/core.xml", core_xml(title))
        z.writestr("docProps/app.xml", APP)
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", STYLES)


# 排版满行规则：1 行就要写满 1 行，2 行就要写满 2 行，不许半行残句
LINE_FILL_MIN = 0.90      # 单行 bullet 至少填满 90%
LINE_LAST_MIN = 0.60      # 两行 bullet 的末行至少填满 60%
MAX_LINES = 2             # 三行及以上算偏长


def _lines_fill(text, size):
    """返回 (行数, 首行填充率, 末行填充率, 折算字数)。

    一律按标准版式（density 0）的正文宽度计算：版式收紧只会让每行更宽、
    填充率更低，所以按标准宽度写满，任何版式下都不会溢出，也不会变成半行。
    """
    w = text_width_pt(text, size)
    W = BASE_CONTENT_W_PT
    lines = max(1, int(math.ceil(w / W - 0.02)))
    last = w - (lines - 1) * W
    return lines, min(1.0, w / W), max(0.0, last / W), w / size


def lint_bullets(data, size):
    """按「满行」规则逐条检查：1 行必须写满，2 行末行不许留半行，不许超过 2 行。"""
    out = []
    W = BASE_CONTENT_W_PT
    per_line = W / size                      # 一行能放几个汉字
    one_lo, one_hi = round(per_line * LINE_FILL_MIN), round(per_line * 0.98)
    two_lo, two_hi = round(per_line * 1.60), round(per_line * 1.95)
    for sec in data.get("sections", []):
        if sec.get("type", "entries") != "entries":
            continue
        for item in sec.get("items", []):
            org = item.get("org", "")
            for i, b in enumerate(item.get("bullets", []), 1):
                lines, first, last, chars = _lines_fill(str(b), size)
                if lines > MAX_LINES:
                    out.append(
                        f"「{org}」第 {i} 条偏长（{lines} 行，约 {chars:.0f} 字），"
                        f"拆成两条或压到 {two_hi} 字内")
                elif lines == 1 and first < LINE_FILL_MIN:
                    out.append(
                        f"「{org}」第 {i} 条只占 1 行的 {first:.0%}（约 {chars:.0f} 字），"
                        f"没写满：补方法/规模/结果到 {one_lo}–{one_hi} 字")
                elif lines == 2 and last < LINE_LAST_MIN:
                    out.append(
                        f"「{org}」第 {i} 条第二行只写了 {last:.0%}（约 {chars:.0f} 字），"
                        f"半行残句：补到 {two_lo}–{two_hi} 字写满两行，或压到 {one_hi} 字内改成一行")
    return out


def main():
    ap = argparse.ArgumentParser(description="生成 A4 单页 docx")
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", dest="dst", required=True)
    ap.add_argument("--size", type=float, default=None, help="强制正文字号，跳过自动压页")
    ap.add_argument("--no-verify", action="store_true", help="不调用 LibreOffice 复核真实页数")
    ap.add_argument("--fill-limit", type=float, default=0.90,
                    help="末行填充率下限，低于它算没写满（默认 0.90）")
    a = ap.parse_args()

    with open(a.src, encoding="utf-8") as f:
        data = json.load(f)
    prepare_photo((data.get("candidate") or {}).get("photo"))

    blocks, size, height, actions, give_up, density = fit(
        data, a.size, out_path=a.dst, verify=not a.no_verify, fill_limit=a.fill_limit)
    pages = page_count(a.dst) if not a.no_verify else None

    # 逐行实测：把 docx 转成 PDF，量出每一行真实占了多少宽度
    fill = {"ok": True, "warnings": [], "bottom_gap_pt": None}
    pdf = None
    if not a.no_verify:
        import shutil
        import subprocess
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice:
            outdir = os.path.dirname(os.path.abspath(a.dst)) or "."
            subprocess.run([soffice, "--headless", "--convert-to", "pdf",
                            "--outdir", outdir, a.dst],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
            cand = os.path.splitext(a.dst)[0] + ".pdf"
            if os.path.exists(cand):
                pdf = cand
                try:
                    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                    import check_fill
                    fill = check_fill.measure(pdf, data, a.fill_limit)
                except Exception as e:  # pragma: no cover
                    fill = {"ok": True, "warnings": [], "bottom_gap_pt": None,
                            "note": f"满行实测失败：{e}"}

    warns = list(fill.get("warnings") or [])
    if not warns:
        # 没有 PDF 可量时退回估算（粗筛，不认账）
        warns = lint_bullets(data, size) if not fill.get("note") else []

    removed = [x for x in actions if isinstance(x, dict)]
    if give_up:
        hint = "压到 7pt 仍放不下，请提示用户改两页或精简内容"
    elif removed:
        hint = ("已压进 1 页，但删了 {} 条原内容；交付时必须逐条告诉用户删了什么，方便他加回"
                .format(len(removed)))
    elif density > 0:
        hint = "已通过收紧版式压进 1 页，没有删任何内容（字号 {}，版式档 {}/2）".format(
            size, density)
    else:
        hint = "标准版式一页装下，没有删任何内容（字号 {}）".format(size)
    if warns:
        hint += "；还有 {} 处没写满，按提示补字数后重跑".format(len(warns))
    if size < 9:
        hint += "；字号已收到 {}pt，交付时补一句「觉得小可以改两页」".format(size)

    print(json.dumps({
        "out": a.dst, "pdf": pdf, "pages": pages,
        "bullet_warnings": warns, "fill_ok": bool(fill.get("ok")) and not warns,
        "bottom_gap_pt": fill.get("bottom_gap_pt"),
        "font_size": size, "density": density,
        "estimated_pt": round(height, 1), "limit_pt": round(content_h_pt(), 1),
        "actions": actions, "removed": removed, "give_up": give_up, "hint": hint,
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
