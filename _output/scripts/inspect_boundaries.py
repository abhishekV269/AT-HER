"""Deep inspection of audit_report.json + fine-grained seam & anomaly strips."""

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
REPORT = json.loads((OUT_DIR / "audit_report.json").read_text(encoding="utf-8"))


def natural_key(path: Path) -> tuple[int, str]:
    m = re.search(r"(\d+)", path.stem)
    return (int(m.group(1)) if m else -1, path.name)


def print_summary() -> None:
    print("=== CROSS-FOLDER EXACT MD5 MATCHES ===")
    print(json.dumps(REPORT["cross_folder_exact_md5_matches"], indent=2))

    print("\n=== FOLDER SUMMARY & ANOMALIES ===")
    for name, d in REPORT["folders"].items():
        print(
            f"{name:20s} n={d['count']:3d} res={d['resolutions']} "
            f"gaps={d['gaps']} non_op={d['non_opaque_frames']} "
            f"lap960={d['lap960_med']:7.1f} mad_med={d['mad_med']:5.2f} "
            f"dark={d['dark_or_flat_frames']} exact_dups={len(d['exact_internal_dups'])} "
            f"near_dups={len(d['near_dup_frames'])}"
        )
        if d["exact_internal_dups"]:
            print(f"  exact_internal_dups: {d['exact_internal_dups']}")
        if d["near_dup_frames"]:
            print(f"  near_dups: {d['near_dup_frames']}")
        if d["jump_spikes"]:
            print(f"  jump_spikes: {d['jump_spikes']}")

        # Check all frames with unusually low sharpness (< 0.45 * median) or elevated MAD (> 2.2 * median and > 8)
        med_lap = d["lap960_med"]
        med_mad = d["mad_med"]
        low_sharp = [
            (f["name"], f["lap_960"])
            for f in d["frames"]
            if not f["corrupt"] and med_lap > 0 and f["lap_960"] < med_lap * 0.45
        ]
        if low_sharp:
            print(f"  low_sharpness (<45% med): {low_sharp}")

        high_mad = [
            (f["name"], f["mad_prev"], f["ssim_prev"])
            for f in d["frames"]
            if f.get("mad_prev") is not None and f["mad_prev"] > max(12.0, med_mad * 2.5)
        ]
        if high_mad:
            print(f"  high_mad (>2.5x med & >12): {high_mad}")

    print("\n=== ALL CANDIDATE BOUNDARY SCORES ===")
    sorted_bs = sorted(
        [b for b in REPORT["boundary_scores"] if b["best_seam"]],
        key=lambda x: x["best_seam"]["composite"],
        reverse=True,
    )
    for b in sorted_bs:
        bs = b["best_seam"]
        lf = b["last_to_first"]
        print(
            f"{b['from']:20s} -> {b['to']:20s} | "
            f"best={bs['a_name']}->{bs['b_name']} comp={bs['composite']:.4f} "
            f"(ssim={bs['ssim']:.3f}, edge={bs['edge_corr']:.3f}, hist={bs['hist_dist']:.3f}) | "
            f"last->first comp={lf['composite']:.4f}"
        )


def search_best_cross_overlap(folder_a: str, folder_b: str, tail_n: int = 30, head_n: int = 30) -> dict:
    """Search wider tail/head window (e.g. last 30 of A vs first 30 of B, or all of A vs B)."""
    pa = sorted((ROOT / folder_a).glob("*.png"), key=natural_key)
    pb = sorted((ROOT / folder_b).glob("*.png"), key=natural_key)
    a_slice = pa[-tail_n:]
    b_slice = pb[:head_n]

    def load_small(p: Path) -> np.ndarray:
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        return cv2.resize(img, (320, 180), interpolation=cv2.INTER_AREA)

    sa = [(p.name, load_small(p)) for p in a_slice]
    sb = [(p.name, load_small(p)) for p in b_slice]
    ga = [(n, cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)) for n, im in sa]
    gb = [(n, cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)) for n, im in sb]

    top = []
    for na, g1 in ga:
        for nb, g2 in gb:
            s_val = float(ssim(g1, g2, data_range=255))
            top.append((s_val, na, nb))
    top.sort(reverse=True)
    return {"pair": f"{folder_a} -> {folder_b}", "top5": top[:5]}


def render_frame_strip(title: str, items: list[tuple[str, Path]], out_name: str) -> None:
    cols = min(6, len(items))
    rows = (len(items) + cols - 1) // cols
    tw, th = 360, 202
    lbl_h = 30
    pad = 8
    header_h = 40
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

    canvas.save(OUT_DIR / "contact_sheets" / out_name, quality=88)


def main() -> None:
    print_summary()

    print("\n=== WIDER OVERLAP SEARCH (TOP SSIM MATCHES) ===")
    pairs = [
        ("pad-i", "pad-ii"),
        ("pad-ii", "pad-iv"),
        ("pad-ii", "pad-iii"),
        ("pad-iii", "pad-iv"),
        ("pad-iv", "ignition-ii"),
        ("pad-iii", "ignition-ii"),
        ("pad-ii", "ignition-iii"),
        ("pad-iv", "ignition-iii"),
        ("ignition-ii", "ignition-iii"),
        ("ignition-iii", "ascend-i"),
        ("ignition-ii", "ascend-i"),
        ("ascend-i", "seperation-i"),
        ("seperation-i", "separated-i"),
        ("seperation-i", "separated-aligning"),
        ("separated-i", "separated-aligning"),
        ("separated-aligning", "catching"),
        ("separated-i", "catching"),
    ]
    for a, b in pairs:
        res = search_best_cross_overlap(a, b, tail_n=40, head_n=40)
        best = res["top5"][0]
        print(f"{res['pair']:38s} | top={best[1]}->{best[2]} ssim={best[0]:.4f} | runner_up={res['top5'][1][1]}->{res['top5'][1][2]} ({res['top5'][1][0]:.4f})")

    # Render detailed anomaly & seam inspection strips
    strip_items = []
    # 1. pad-iv glitch boundary (36..50)
    for n in [38, 39, 40, 41, 42, 43]:
        p = ROOT / "pad-iv" / f"{n:02d}.png"
        if p.exists():
            strip_items.append((f"pad-iv/{p.name}", p))
    # 2. ignition-iii gap & start (001..008, 042..046)
    for n in [1, 5, 7, 8, 42, 43]:
        p = ROOT / "ignition-iii" / f"{n:03d}.png"
        if p.exists():
            strip_items.append((f"ign-iii/{p.name}", p))
    # 3. ascend-i mid transition (042..052)
    for n in [42, 44, 46, 48, 50, 52]:
        p = ROOT / "ascend-i" / f"{n:03d}.png"
        if p.exists():
            strip_items.append((f"ascend-i/{p.name}", p))
    # 4. separated-i end glitch (122..135)
    for n in [122, 125, 127, 128, 130, 132]:
        p = ROOT / "separated-i" / f"{n:03d}.png"
        if p.exists():
            strip_items.append((f"sep-i/{p.name}", p))
    # 5. catching start & plume flare (001..004, 089..095)
    for n in [1, 2, 3, 91, 93, 95]:
        p = ROOT / "catching" / f"{n:03d}.png"
        if p.exists():
            strip_items.append((f"catching/{p.name}", p))

    render_frame_strip("Anomaly & Cut-Point Inspection Strip", strip_items, "_anomalies_detail.jpg")
    print("\nWrote _output/contact_sheets/_anomalies_detail.jpg")


if __name__ == "__main__":
    main()
