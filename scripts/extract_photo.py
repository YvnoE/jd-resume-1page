#!/usr/bin/env python3
"""从原简历 PDF 里裁出证件照，存成 photo.png（供 build_docx.py 排到右上角）。

用法：
    python3 extract_photo.py --pdf 原件.pdf --out photo.png

逻辑：只在第 1 页找图片，优先取「页面上 40% 区域、宽高比 0.6–0.85（竖版）、面积最大」的那张；
按 300dpi 从 PDF 里裁切并转 PNG（比直取内嵌 JPEG 清晰，也不会把整页带出来）。
找不到合适图片就退出码 1，让调用方按「没有照片」处理。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

try:
    import pdfplumber
except ImportError:  # pragma: no cover
    pdfplumber = None


def find_portrait(pdf_path):
    """返回 (bbox, page_height)：bbox = (x0, y0, x1, y1) 以 PDF 点为单位，原点左上角。"""
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        ph, pw = float(page.height), float(page.width)
        best = None
        for im in page.images:
            w = float(im["x1"]) - float(im["x0"])
            h = float(im["bottom"]) - float(im["top"])
            if w <= 4 or h <= 4:
                continue
            ratio = w / h
            top = float(im["top"])
            if ratio < 0.5 or ratio > 0.95:          # 只要竖版
                continue
            if top > ph * 0.45:                      # 只要页面上半部分
                continue
            if float(im["x0"]) < pw * 0.45:          # 只要右侧
                continue
            area = w * h
            if best is None or area > best[0]:
                best = (area, (float(im["x0"]), top, float(im["x1"]), float(im["bottom"])))
        if not best:
            return None, ph
        return best[1], ph


def crop(pdf_path, bbox, out_path, dpi=300):
    pdftoppm = shutil.which("pdftoppm")
    if not pdftoppm:
        raise RuntimeError("缺少 pdftoppm（poppler-utils），无法裁图")
    scale = dpi / 72.0
    x0, y0, x1, y1 = bbox
    tmp = os.path.splitext(out_path)[0] + "-tmp"
    cmd = [pdftoppm, "-f", "1", "-l", "1", "-r", str(dpi),
           "-x", str(int(x0 * scale)), "-y", str(int(y0 * scale)),
           "-W", str(int((x1 - x0) * scale)), "-H", str(int((y1 - y0) * scale)),
           "-png", pdf_path, tmp]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for suffix in ("-1.png", "-01.png", "-001.png"):
        if os.path.exists(tmp + suffix):
            os.replace(tmp + suffix, out_path)
            return out_path
    raise RuntimeError("裁图失败")


def main():
    ap = argparse.ArgumentParser(description="从简历 PDF 裁证件照")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", default="photo.png")
    a = ap.parse_args()
    if pdfplumber is None:
        print(json.dumps({"ok": False, "reason": "未安装 pdfplumber"}, ensure_ascii=False))
        return 1
    bbox, _ = find_portrait(a.pdf)
    if not bbox:
        print(json.dumps({"ok": False, "reason": "第 1 页右上方没有找到竖版照片"}, ensure_ascii=False))
        return 1
    crop(a.pdf, bbox, a.out)
    from struct import unpack
    with open(a.out, "rb") as f:
        head = f.read(33)
    w, h = unpack(">II", head[16:24])
    print(json.dumps({"ok": True, "photo": os.path.abspath(a.out),
                      "px": [w, h], "rect_pt": [round(v, 1) for v in bbox]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())