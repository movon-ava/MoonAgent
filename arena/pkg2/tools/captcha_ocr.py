#!/usr/bin/env python3
"""图形验证码识别：纯标准库 PNG 解码 + 等宽列位数字模板匹配。

适用于数字等宽排列的简单验证码；非等宽、扭曲、噪点重的验证码需要先做预处理，
或改为人工识别。

用法：
    python3 captcha_ocr.py /tmp/captcha.png
    python3 captcha_ocr.py /tmp/captcha.png --digits 5 --ascii
输出 JSON：{"code": "1234", "digits": [...], "confidence": 0.83}
"""

import argparse
import json
import struct
import sys
import zlib
from pathlib import Path

# 8x12 点阵数字模板（'#' 为笔画）
TEMPLATES = {
    "0": ["..####..", ".##..##.", "##....##", "##....##", "##....##", "##....##",
          "##....##", "##....##", "##....##", ".##..##.", "..####..", "........"],
    "1": ["...##...", "..###...", ".####...", "...##...", "...##...", "...##...",
          "...##...", "...##...", "...##...", "...##...", "########", "........"],
    "2": ["..####..", ".##..##.", "##....##", "......##", ".....##.", "....##..",
          "...##...", "..##....", ".##.....", "##......", "########", "........"],
    "3": ["..####..", ".##..##.", "##....##", "......##", "....###.", "......##",
          "......##", "......##", "##....##", ".##..##.", "..####..", "........"],
    "4": [".....##.", "....###.", "...####.", "..##.##.", ".##..##.", "##...##.",
          "########", ".....##.", ".....##.", ".....##.", ".....##.", "........"],
    "5": ["########", "##......", "##......", "##......", "#######.", "......##",
          "......##", "......##", "##....##", ".##..##.", "..####..", "........"],
    "6": ["...####.", "..##....", ".##.....", "##......", "######..", "##...##.",
          "##....##", "##....##", "##....##", ".##..##.", "..####..", "........"],
    "7": ["########", "......##", ".....##.", "....##..", "...##...", "...##...",
          "..##....", "..##....", "..##....", "..##....", "..##....", "........"],
    "8": ["..####..", ".##..##.", "##....##", ".##..##.", "..####..", ".##..##.",
          "##....##", "##....##", "##....##", ".##..##.", "..####..", "........"],
    "9": ["..####..", ".##..##.", "##....##", "##....##", ".##..##.", "..#####.",
          "......##", ".....##.", "....##..", "...##...", ".###....", "........"],
}
GRID_W, GRID_H = 8, 12


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(raw: bytes):
    """返回 (width, height, rows) ，rows 为 [ [ (r,g,b), ... ], ... ]。"""
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("不是 PNG 文件")
    pos = 8
    width = height = depth = ctype = interlace = None
    palette = []
    idat = b""
    while pos + 8 <= len(raw):
        length = struct.unpack(">I", raw[pos:pos + 4])[0]
        ckind = raw[pos + 4:pos + 8]
        data = raw[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ckind == b"IHDR":
            width, height, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", data)
        elif ckind == b"PLTE":
            palette = [tuple(data[i:i + 3]) for i in range(0, len(data), 3)]
        elif ckind == b"IDAT":
            idat += data
        elif ckind == b"IEND":
            break
    if width is None:
        raise ValueError("PNG 缺少 IHDR")
    if interlace != 0:
        raise ValueError("暂不支持隔行扫描 PNG")
    if depth not in (1, 2, 4, 8):
        raise ValueError(f"暂不支持位深 {depth}")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ctype)
    if channels is None:
        raise ValueError(f"未知颜色类型 {ctype}")

    bits_per_pixel = channels * depth
    bpp = max(1, bits_per_pixel // 8)
    stride = (width * bits_per_pixel + 7) // 8
    buf = zlib.decompress(idat)
    rows = []
    prev = bytearray(stride)
    offset = 0
    for _ in range(height):
        ftype = buf[offset]
        offset += 1
        line = bytearray(buf[offset:offset + stride])
        offset += stride
        for i in range(stride):
            left = line[i - bpp] if i >= bpp else 0
            up = prev[i]
            upleft = prev[i - bpp] if i >= bpp else 0
            if ftype == 1:
                line[i] = (line[i] + left) & 0xFF
            elif ftype == 2:
                line[i] = (line[i] + up) & 0xFF
            elif ftype == 3:
                line[i] = (line[i] + ((left + up) >> 1)) & 0xFF
            elif ftype == 4:
                line[i] = (line[i] + paeth(left, up, upleft)) & 0xFF
            elif ftype != 0:
                raise ValueError(f"未知 PNG 过滤类型 {ftype}")
        pixels = []
        if depth == 8:
            for i in range(0, stride, channels):
                chunk = line[i:i + channels]
                if ctype == 0:
                    v = chunk[0]
                    pixels.append((v, v, v))
                elif ctype == 4:
                    v = chunk[0]
                    pixels.append((v, v, v))
                elif ctype == 2:
                    pixels.append((chunk[0], chunk[1], chunk[2]))
                elif ctype == 6:
                    pixels.append((chunk[0], chunk[1], chunk[2]))
                elif ctype == 3:
                    pixels.append(palette[chunk[0]] if chunk[0] < len(palette) else (0, 0, 0))
        else:  # 1/2/4 位，按索引或灰度展开
            per_byte = 8 // depth
            mask = (1 << depth) - 1
            for byte in line:
                for k in range(per_byte):
                    if len(pixels) >= width:
                        break
                    shift = 8 - depth * (k + 1)
                    v = (byte >> shift) & mask
                    if ctype == 3:
                        pixels.append(palette[v] if v < len(palette) else (0, 0, 0))
                    else:
                        scale = 255 // mask
                        pixels.append((v * scale, v * scale, v * scale))
        rows.append(pixels[:width])
        prev = line
    return width, height, rows


def gray_of(rows):
    return [[(r * 299 + g * 587 + b * 114) // 1000 for (r, g, b) in row] for row in rows]


def otsu_threshold(gray) -> int:
    hist = [0] * 256
    for row in gray:
        for v in row:
            hist[v] += 1
    total = sum(hist)
    sum_all = sum(i * h for i, h in enumerate(hist))
    sum_b = w_b = 0
    best = (0.0, 128)
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        var = w_b * w_f * (m_b - m_f) ** 2
        if var > best[0]:
            best = (var, t)
    return max(best[1], 60)


def band_bbox(gray, x0, x1, threshold):
    ys, xs = [], []
    for y, row in enumerate(gray):
        for x in range(x0, x1):
            if row[x] < threshold:
                ys.append(y)
                xs.append(x)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def trim_bbox(gray, box, threshold, min_count=2):
    if not box:
        return None
    x0, y0, x1, y1 = box
    # 去掉只有零星暗点的行列（噪声线）
    while x0 < x1:
        count = sum(1 for y in range(y0, y1 + 1) if gray[y][x0] < threshold)
        if count >= min_count:
            break
        x0 += 1
    while x1 > x0:
        count = sum(1 for y in range(y0, y1 + 1) if gray[y][x1] < threshold)
        if count >= min_count:
            break
        x1 -= 1
    while y0 < y1:
        count = sum(1 for x in range(x0, x1 + 1) if gray[y0][x] < threshold)
        if count >= min_count:
            break
        y0 += 1
    while y1 > y0:
        count = sum(1 for x in range(x0, x1 + 1) if gray[y1][x] < threshold)
        if count >= min_count:
            break
        y1 -= 1
    if x1 - x0 < 2 or y1 - y0 < 4:
        return None
    return x0, y0, x1, y1


def to_grid(gray, box, threshold):
    x0, y0, x1, y1 = box
    w = max(1, x1 - x0 + 1)
    h = max(1, y1 - y0 + 1)
    grid = []
    for gy in range(GRID_H):
        line = []
        for gx in range(GRID_W):
            sx0 = x0 + (gx * w) // GRID_W
            sx1 = x0 + max(((gx + 1) * w) // GRID_W, (gx * w) // GRID_W + 1)
            sy0 = y0 + (gy * h) // GRID_H
            sy1 = y0 + max(((gy + 1) * h) // GRID_H, (gy * h) // GRID_H + 1)
            dark = total = 0
            for y in range(sy0, min(sy1, y1 + 1)):
                for x in range(sx0, min(sx1, x1 + 1)):
                    total += 1
                    if gray[y][x] < threshold:
                        dark += 1
            line.append(1 if total and dark * 100 >= total * 35 else 0)
        grid.append(line)
    return grid


def score(grid, template):
    inter = union = 0
    for gy in range(GRID_H):
        for gx in range(GRID_W):
            t = 1 if template[gy][gx] == "#" else 0
            g = grid[gy][gx]
            if t or g:
                union += 1
                if t and g:
                    inter += 1
    return inter / union if union else 0.0


def classify(grid):
    scores = sorted(((score(grid, tpl), digit) for digit, tpl in TEMPLATES.items()),
                    reverse=True)
    best_score, best = scores[0]
    second = scores[1][0] if len(scores) > 1 else 0.0
    return best, best_score, second


def render(grid) -> str:
    return "\n".join("".join("#" if v else "." for v in row) for row in grid)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="验证码 PNG 路径")
    parser.add_argument("--digits", type=int, default=4, help="验证码位数，默认 4")
    parser.add_argument("--threshold", type=int, default=0, help="二值化阈值，0 表示自动")
    parser.add_argument("--ascii", action="store_true", help="打印每位的点阵图")
    parser.add_argument("--json", action="store_true", help="仅输出 JSON")
    args = parser.parse_args()

    raw = Path(args.image).read_bytes()
    width, height, rows = decode_png(raw)
    gray = gray_of(rows)
    threshold = args.threshold or otsu_threshold(gray)

    digits = []
    details = []
    band_w = width / float(max(1, args.digits))
    for i in range(args.digits):
        x0 = int(i * band_w)
        x1 = int((i + 1) * band_w) - 1
        box = trim_bbox(gray, band_bbox(gray, x0, x1, threshold), threshold)
        if box is None:
            digits.append("?")
            details.append({"index": i, "digit": "?", "score": 0.0, "box": None})
            continue
        grid = to_grid(gray, box, threshold)
        digit, best, second = classify(grid)
        digits.append(digit)
        details.append({"index": i, "digit": digit, "score": round(best, 3),
                        "second": round(second, 3), "box": box})
        if args.ascii:
            print(f"--- 第 {i + 1} 位：{digit}（{best:.3f}）---")
            print(render(grid))

    code = "".join(digits)
    confidence = (sum(d["score"] for d in details) / len(details)) if details else 0.0
    result = {"code": code if "?" not in code else "", "raw": code,
              "confidence": round(confidence, 3), "threshold": threshold,
              "size": [width, height], "digits": details}
    if not args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(json.dumps(result, ensure_ascii=False))
    return 0 if "?" not in code else 1


if __name__ == "__main__":
    sys.exit(main())
