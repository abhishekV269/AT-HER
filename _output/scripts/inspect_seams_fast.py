"""Ultra-fast (<5s) anomaly strip + exact transition check."""

from __future__ import annotations

import json
import re
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage.metrics import structural_similarity as ssim

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "_output"


def natural_key(path: Path) -> tuple[int, str]:
    m = re.search(r"(\d+)", path.stem)
    return (int(m.group(1)) if m else -1, path.name)


def render_strip(title: str, items: list[tuple[str, Path]], out_name: str) -> None:
    cols = 6
    rows = (len(items) + cols - 1) // cols
    tw, th = 360, 202
    lbl_h = 28
    pad = 8
    header_h = 38
    canvas = Image.new("RGB", (cols * (tw + pad) + pad, header_h + rows * (th + lbl_h + pad) + pad), (18, 20, 24))
    draw = ImageDraw.Draw(canvas)
    try:
        f_title = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 18)
        f_lbl = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 13)
    except OSError:
        f_title = ImageFont.load_default()
        f_lbl = f_title
    draw.text((10, 10), title, fill=(240, 245, 255), font=f_title)

    for k, (lbl, p) in enumerate(items):
        r, c = divmod(k, cols)
        x0 = pad + c * (tw + pad)
        y0 = header_h + pad + r * (th + lbl_h + pad)
        with Image.open(p) as im:
            im_r = im.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        canvas.paste(im_r, (x0, y0))
        draw.rectangle([x0, y0, x0 + tw - 1, y0 + th + lbl_h - 1], outline=(70, 80, 95))
        draw.text((x0 + 6, y0 + th + 6), lbl, fill=(235, 240, 245), font=f_lbl)

    out_p = OUT_DIR / "contact_sheets" / out_name
    canvas.save(out_p, quality=88)
    print(f"Wrote {out_p.relative_to(ROOT)}")


def main() -> None:
    report = json.loads((OUT_DIR / "audit_report.json").read_text(encoding="utf-8"))
    # 1. Compare ascend-i vs ascend-ii frame by frame MD5
    f1 = {f["name"]: f["md5"] for f in report["folders"]["ascend-i"]["frames"]}
    f2 = {f["name"]: f["md5"] for f in report["folders"]["ascend-ii"]["frames"]}
    diffs = [k for k in f1 if f1[k] != f2.get(k)]
    print(f"ascend-i vs ascend-ii differing frames ({len(diffs)}): {diffs}")

    # 2. Check fast boundary overlap (10 tail x 10 head) for key transitions
    def load_g(p: Path) -> np.ndarray:
        img = cv2.imdecode(np.frombuffer(p.read_bytes(), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        return cv2.resize(img, (320, 180), interpolation=cv2.INTER_AREA)

    check_pairs = [
        ("pad-i", "pad-ii", slice(-5, None), slice(0, 5)),
        ("pad-ii", "pad-iv", slice(-8, None), slice(0, 8)),
        ("pad-ii", "ignition-iii", slice(-10, None), slice(0, 10)),
        ("pad-iv", "ignition-iii", slice(25, 36), slice(7, 15)),
        ("ignition-ii", "ignition-iii", slice(-10, None), slice(0, 25)),
        ("ignition-iii", "ignition-ii", slice(0, 12), slice(0, 10)),
        ("ignition-iii", "ascend-i", slice(-10, None), slice(0, 10)),
        ("ignition-ii", "ascend-i", slice(-10, None), slice(0, 10)),
        ("ascend-i", "seperation-i", slice(-12, None), slice(0, 10)),
        ("seperation-i", "separated-i", slice(-15, None), slice(0, 15)),
        ("seperation-i", "separated-aligning", slice(-15, None), slice(0, 15)),
        ("separated-i", "separated-aligning", slice(20, 126), slice(0, 20)),
        ("separated-aligning", "catching", slice(-12, None), slice(1, 12)),
    ]
    print("\n=== TARGETED BOUNDARY SSIM ===")
    for a, b, sa, sb in check_pairs:
        pa = sorted((ROOT / a).glob("*.png"), key=natural_key)[sa]
        pb = sorted((ROOT / b).glob("*.png"), key=natural_key)[sb]
        ga = [(p.name, load_g(p)) for p in pa]
        gb = [(p.name, load_g(p)) for p in pb]
        best = max(
            ((float(ssim(g1, g2, data_range=255)), n1, n2) for n1, g1 in ga for n2, g2 in gb),
            key=lambda x: x[0],
        )
        print(f"{a:20s} -> {b:20s} | best={best[1]}->{best[2]} ssim={best[0]:.4f}")

    # 3. Render anomaly detail strip
    anom = []
    specs = [
        ("pad-ii", "pad-ii", [22, 23, 24, 26, 39, 40]),
        ("pad-iv", "pad-iv", [32, 33, 34, 35, 41, 42]),
        ("ign-ii", "ignition-ii", [7, 8, 22, 23, 24, 25]),
        ("ign-iii", "ignition-iii", [6, 7, 41, 42, 43, 111]),
        ("asc-i-a", "ascend-i", [15, 16, 17, 22, 23, 24]),
        ("asc-i-b", "ascend-i", [42, 46, 48, 50, 52, 54]),
        ("asc-i-c", "ascend-i", [91, 92, 95, 97, 99, 100]),
        ("sep-i", "seperation-i", [82, 84, 85, 86, 87, 120]),
        ("sepd-i", "separated-i", [121, 122, 125, 127, 128, 130]),
        ("align", "separated-aligning", [2, 55, 58, 138, 139, 140]),
        ("catch", "catching", [1, 2, 3, 47, 48, 93]),
    ]
    for lbl, folder, nums in specs:
        fmt = "{:02d}.png" if folder.startswith(("pad-", "ignition-i", "ignition-ii")) else "{:03d}.png"
        for n in nums:
            p = ROOT / folder / fmt.format(n)
            if p.exists():
                anom.append((f"{lbl}/{p.name}", p))
    render_strip("Internal Anomalies & Key Trim Boundaries", anom, "_anomalies_detail.jpg")


if __name__ == "__main__":
    main()
