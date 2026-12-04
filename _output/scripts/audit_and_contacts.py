"""Phase 1: Fast parallel audit, quality/seam scoring, and labeled contact sheet generator.

Non-destructive: reads source PNGs read-only and writes all outputs to `_output/`.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from skimage.metrics import structural_similarity as ssim

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "_output"
CONTACT_DIR = OUT_DIR / "contact_sheets"

IGNORE_DIRS = {".venv", "_output", ".git", "__pycache__"}

STAGE_ORDER_HINTS = [
    "pad-i", "pad-ii", "pad-iii", "pad-iv",
    "ignition-i", "ignition-ii", "ignition-iii", "ignition-iv",
    "ascend-i", "ascend-ii",
    "seperation-i", "separated-i", "separated-aligning", "catching",
]


def natural_key(path: Path) -> tuple[int, str]:
    m = re.search(r"(\d+)", path.stem)
    return (int(m.group(1)) if m else -1, path.name)


def compute_hist_dist(bgr_a: np.ndarray, bgr_b: np.ndarray) -> float:
    lab_a = cv2.cvtColor(bgr_a, cv2.COLOR_BGR2LAB)
    lab_b = cv2.cvtColor(bgr_b, cv2.COLOR_BGR2LAB)
    dists = []
    for ch in (0, 1, 2):
        ha = cv2.calcHist([lab_a], [ch], None, [32], [0, 256])
        hb = cv2.calcHist([lab_b], [ch], None, [32], [0, 256])
        cv2.normalize(ha, ha)
        cv2.normalize(hb, hb)
        dists.append(float(cv2.compareHist(ha, hb, cv2.HISTCMP_BHATTACHARYYA)))
    return float(np.mean(dists))


def edge_corr(gray_a: np.ndarray, gray_b: np.ndarray) -> float:
    sa = np.abs(cv2.Sobel(gray_a, cv2.CV_32F, 1, 1, ksize=3)).ravel()
    sb = np.abs(cv2.Sobel(gray_b, cv2.CV_32F, 1, 1, ksize=3)).ravel()
    na = float(np.linalg.norm(sa))
    nb = float(np.linalg.norm(sb))
    if na < 1e-6 or nb < 1e-6:
        return 0.0
    return float(np.dot(sa, sb) / (na * nb))


def fit_16x9_small(bgr: np.ndarray, w: int = 480, h: int = 270) -> np.ndarray:
    ih, iw = bgr.shape[:2]
    target_ar = w / h
    cur_ar = iw / ih
    if abs(cur_ar - target_ar) > 0.05:
        if cur_ar < target_ar:
            new_h = int(round(iw / target_ar))
            y0 = (ih - new_h) // 2
            bgr = bgr[y0 : y0 + new_h, :]
        else:
            new_w = int(round(ih * target_ar))
            x0 = (iw - new_w) // 2
            bgr = bgr[:, x0 : x0 + new_w]
    return cv2.resize(bgr, (w, h), interpolation=cv2.INTER_AREA)


def process_single_frame(args: tuple[int, Path, int]) -> tuple[dict[str, Any], np.ndarray, str, bool]:
    idx, p, num = args
    data = p.read_bytes()
    size_bytes = len(data)
    file_md5 = hashlib.md5(data).hexdigest()

    arr = np.frombuffer(data, dtype=np.uint8)
    raw = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
    if raw is None:
        meta = {
            "idx": idx,
            "name": p.name,
            "num": num,
            "size_kb": round(size_bytes / 1024, 1),
            "md5": file_md5,
            "corrupt": True,
        }
        return meta, np.zeros((270, 480, 3), dtype=np.uint8), "UNKNOWN", False

    h, w = raw.shape[:2]
    ch = 1 if raw.ndim == 2 else raw.shape[2]
    mode = {1: "L", 3: "RGB", 4: "RGBA"}.get(ch, f"C{ch}")
    non_opaque = False

    if ch == 4:
        alpha = raw[:, :, 3]
        if int(alpha.min()) < 255:
            non_opaque = True
        bgr = raw[:, :, :3]
    elif ch == 1:
        bgr = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
    else:
        bgr = raw

    gray_native = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    # Downsample to 960px max side first (very fast) and compute normalized sharpness + stats
    scale = 960.0 / max(w, h)
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    gray_norm = cv2.resize(gray_native, (nw, nh), interpolation=cv2.INTER_AREA)
    lap_norm = float(cv2.Laplacian(gray_norm, cv2.CV_64F).var())
    lap_native = float(cv2.Laplacian(gray_native, cv2.CV_64F).var())

    mean_luma = float(gray_norm.mean())
    std_luma = float(gray_norm.std())
    dark_frac = float((gray_norm < 12).mean())
    bright_frac = float((gray_norm > 248).mean())

    small_bgr = fit_16x9_small(bgr, 480, 270)
    meta = {
        "idx": idx,
        "name": p.name,
        "num": num,
        "w": w,
        "h": h,
        "size_kb": round(size_bytes / 1024, 1),
        "md5": file_md5,
        "corrupt": False,
        "lap_native": round(lap_native, 2),
        "lap_960": round(lap_norm, 2),
        "mean_luma": round(mean_luma, 2),
        "std_luma": round(std_luma, 2),
        "dark_frac": round(dark_frac, 4),
        "bright_frac": round(bright_frac, 4),
        "mad_prev": None,
        "ssim_prev": None,
        "hist_prev": None,
    }
    return meta, small_bgr, mode, non_opaque


def audit_folder(folder: Path, pool: ThreadPoolExecutor) -> dict[str, Any]:
    pngs_lex = sorted(folder.glob("*.png"), key=lambda p: p.name)
    pngs_nat = sorted(folder.glob("*.png"), key=natural_key)
    lex_matches_nat = [p.name for p in pngs_lex] == [p.name for p in pngs_nat]

    nums = [natural_key(p)[0] for p in pngs_nat]
    gaps = []
    if nums and nums[0] > 1:
        gaps.append(f"starts_at_{nums[0]}")
    for a, b in zip(nums, nums[1:]):
        if b - a > 1:
            gaps.append(f"{a}->{b} (missing {b - a - 1})")

    tasks = [(idx, p, nums[idx]) for idx, p in enumerate(pngs_nat)]
    results = list(pool.map(process_single_frame, tasks))

    frames_meta: list[dict[str, Any]] = []
    small_cache: list[np.ndarray] = []
    resolutions = set()
    modes = set()
    non_opaque_count = 0

    prev_small_gray = None
    prev_small_bgr = None

    for meta, small_bgr, mode, non_opaque in results:
        modes.add(mode)
        if not meta["corrupt"]:
            resolutions.add(f"{meta['w']}x{meta['h']}")
        if non_opaque:
            non_opaque_count += 1

        small_gray = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2GRAY)
        if prev_small_gray is not None and not meta["corrupt"]:
            mad = float(np.abs(small_gray.astype(np.float32) - prev_small_gray.astype(np.float32)).mean())
            pair_ssim = float(ssim(prev_small_gray, small_gray, data_range=255))
            hist_d = compute_hist_dist(prev_small_bgr, small_bgr)
            meta["mad_prev"] = round(mad, 3)
            meta["ssim_prev"] = round(pair_ssim, 5)
            meta["hist_prev"] = round(hist_d, 4)

        prev_small_gray = small_gray
        prev_small_bgr = small_bgr
        frames_meta.append(meta)
        small_cache.append(small_bgr)

    near_dups = [f["name"] for f in frames_meta if f.get("mad_prev") is not None and f["mad_prev"] < 0.75]
    exact_dups = []
    seen_md5: dict[str, str] = {}
    for f in frames_meta:
        if f["md5"] in seen_md5:
            exact_dups.append((seen_md5[f["md5"]], f["name"]))
        else:
            seen_md5[f["md5"]] = f["name"]

    dark_or_flat = [
        f["name"]
        for f in frames_meta
        if not f["corrupt"] and (f["std_luma"] < 8.0 or f["dark_frac"] > 0.90 or f["mean_luma"] < 8.0)
    ]

    laps = [f["lap_960"] for f in frames_meta if not f["corrupt"]]
    mads = [f["mad_prev"] for f in frames_meta if f.get("mad_prev") is not None]

    jump_spikes = []
    if mads:
        med_mad = float(np.median(mads))
        for f in frames_meta:
            if f.get("mad_prev") is not None and med_mad > 0.2 and f["mad_prev"] > max(12.0, med_mad * 4.0):
                jump_spikes.append({"name": f["name"], "mad_prev": f["mad_prev"], "ssim_prev": f["ssim_prev"]})

    return {
        "folder": folder.name,
        "count": len(pngs_nat),
        "first": pngs_nat[0].name if pngs_nat else None,
        "last": pngs_nat[-1].name if pngs_nat else None,
        "lex_matches_natural": lex_matches_nat,
        "gaps": gaps,
        "resolutions": sorted(resolutions),
        "modes": sorted(modes),
        "non_opaque_frames": non_opaque_count,
        "size_kb_min": min((f["size_kb"] for f in frames_meta), default=0),
        "size_kb_max": max((f["size_kb"] for f in frames_meta), default=0),
        "lap960_min": round(min(laps), 2) if laps else 0,
        "lap960_med": round(float(np.median(laps)), 2) if laps else 0,
        "lap960_max": round(max(laps), 2) if laps else 0,
        "mad_med": round(float(np.median(mads)), 3) if mads else 0,
        "exact_internal_dups": exact_dups,
        "near_dup_frames": near_dups,
        "dark_or_flat_frames": dark_or_flat,
        "jump_spikes": jump_spikes,
        "frames": frames_meta,
        "_small_cache": small_cache,
    }


def make_contact_sheet(info: dict[str, Any], folder: Path) -> Path:
    frames = info["frames"]
    n = len(frames)
    max_tiles = min(25, n)
    indices = set(np.linspace(0, n - 1, max_tiles, dtype=int).tolist())
    flagged_names = set(info["dark_or_flat_frames"]) | {j["name"] for j in info["jump_spikes"]}
    for f in frames:
        if f["name"] in flagged_names and len(indices) < 25:
            indices.add(f["idx"])
    sel_indices = sorted(indices)[:25]

    cols = 5 if len(sel_indices) >= 10 else min(5, len(sel_indices))
    rows = math.ceil(len(sel_indices) / cols)

    sample_w = frames[0].get("w", 1920)
    sample_h = frames[0].get("h", 1080)
    tile_w = 400
    tile_h = min(int(round(tile_w * sample_h / sample_w)), 460)
    tile_w_img = int(round(tile_h * sample_w / sample_h)) if sample_h > sample_w else tile_w

    label_h = 44
    pad = 10
    header_h = 64

    cell_w = tile_w + pad
    cell_h = tile_h + label_h + pad
    canvas_w = cols * cell_w + pad
    canvas_h = header_h + rows * cell_h + pad

    sheet = Image.new("RGB", (canvas_w, canvas_h), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    try:
        font_title = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 20)
        font_sub = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 14)
        font_lbl = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 13)
    except OSError:
        font_title = ImageFont.load_default()
        font_sub = font_title
        font_lbl = font_title

    header_line1 = f"{info['folder']}  |  {n} frames ({info['first']}..{info['last']})  |  res={','.join(info['resolutions'])}"
    header_line2 = (
        f"lap960 med={info['lap960_med']} (min={info['lap960_min']}, max={info['lap960_max']})  |  "
        f"near_dups={len(info['near_dup_frames'])}  dark/flat={len(info['dark_or_flat_frames'])}  "
        f"gaps={len(info['gaps'])}"
    )
    draw.text((14, 10), header_line1, fill=(240, 245, 255), font=font_title)
    draw.text((14, 36), header_line2, fill=(175, 195, 220), font=font_sub)

    for k, idx in enumerate(sel_indices):
        f = frames[idx]
        r = k // cols
        c = k % cols
        x0 = pad + c * cell_w
        y0 = header_h + pad + r * cell_h

        img_path = folder / f["name"]
        with Image.open(img_path) as im:
            im_rgb = im.convert("RGB")
            im_resized = im_rgb.resize((tile_w_img, tile_h), Image.Resampling.LANCZOS)

        img_x = x0 + (tile_w - tile_w_img) // 2
        sheet.paste(im_resized, (img_x, y0))

        is_bad = f["name"] in flagged_names or f["name"] in info["near_dup_frames"]
        border_col = (235, 70, 70) if is_bad else (65, 75, 90)
        draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + tile_h + label_h - 1], outline=border_col, width=2 if is_bad else 1)

        tag = "START" if idx == 0 else ("END" if idx == n - 1 else ("MID" if idx == n // 2 else f"#{idx}"))
        mad_s = f"{f['mad_prev']:.1f}" if f.get("mad_prev") is not None else "-"
        l1 = f"{tag} | {f['name']} | {f['size_kb']}KB"
        l2 = f"lap={f['lap_960']:.0f} luma={f['mean_luma']:.0f} mad={mad_s}"
        draw.text((x0 + 6, y0 + tile_h + 4), l1, fill=(245, 245, 245), font=font_lbl)
        draw.text((x0 + 6, y0 + tile_h + 22), l2, fill=(180, 210, 240) if not is_bad else (255, 150, 150), font=font_lbl)

    out_path = CONTACT_DIR / f"{info['folder']}.jpg"
    sheet.save(out_path, quality=88)
    return out_path


def score_boundary_pair(info_a: dict[str, Any], info_b: dict[str, Any], window: int = 8) -> dict[str, Any]:
    cache_a = info_a["_small_cache"]
    cache_b = info_b["_small_cache"]
    frames_a = info_a["frames"]
    frames_b = info_b["frames"]

    tail_start = max(0, len(cache_a) - window)
    head_end = min(len(cache_b), window)

    best = None
    for ia in range(tail_start, len(cache_a)):
        if frames_a[ia]["name"] in info_a["dark_or_flat_frames"]:
            continue
        ga = cv2.cvtColor(cache_a[ia], cv2.COLOR_BGR2GRAY)
        for ib in range(0, head_end):
            if frames_b[ib]["name"] in info_b["dark_or_flat_frames"]:
                continue
            gb = cv2.cvtColor(cache_b[ib], cv2.COLOR_BGR2GRAY)
            s_val = float(ssim(ga, gb, data_range=255))
            h_dist = compute_hist_dist(cache_a[ia], cache_b[ib])
            e_corr = edge_corr(ga, gb)
            score = s_val * 0.50 + e_corr * 0.30 + (1.0 - min(1.0, h_dist)) * 0.20
            item = {
                "a_idx": ia,
                "a_name": frames_a[ia]["name"],
                "b_idx": ib,
                "b_name": frames_b[ib]["name"],
                "ssim": round(s_val, 4),
                "hist_dist": round(h_dist, 4),
                "edge_corr": round(e_corr, 4),
                "composite": round(score, 4),
            }
            if best is None or score > best["composite"]:
                best = item

    last_first = None
    if cache_a and cache_b:
        ga = cv2.cvtColor(cache_a[-1], cv2.COLOR_BGR2GRAY)
        gb = cv2.cvtColor(cache_b[0], cv2.COLOR_BGR2GRAY)
        s_val = float(ssim(ga, gb, data_range=255))
        h_dist = compute_hist_dist(cache_a[-1], cache_b[0])
        e_corr = edge_corr(ga, gb)
        last_first = {
            "a_name": frames_a[-1]["name"],
            "b_name": frames_b[0]["name"],
            "ssim": round(s_val, 4),
            "hist_dist": round(h_dist, 4),
            "edge_corr": round(e_corr, 4),
            "composite": round(s_val * 0.50 + e_corr * 0.30 + (1.0 - min(1.0, h_dist)) * 0.20, 4),
        }

    return {
        "from": info_a["folder"],
        "to": info_b["folder"],
        "last_to_first": last_first,
        "best_seam": best,
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    CONTACT_DIR.mkdir(parents=True, exist_ok=True)

    folders = [
        p for p in sorted(ROOT.iterdir(), key=lambda x: x.name)
        if p.is_dir() and p.name not in IGNORE_DIRS and not p.name.startswith(".")
    ]
    order_map = {name: i for i, name in enumerate(STAGE_ORDER_HINTS)}
    folders.sort(key=lambda p: (order_map.get(p.name, 999), p.name))

    audits: dict[str, dict[str, Any]] = {}
    md5_global: dict[str, list[str]] = {}

    workers = min(8, os.cpu_count() or 4)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for folder in folders:
            print(f"Auditing {folder.name}...", flush=True)
            info = audit_folder(folder, pool)
            audits[folder.name] = info
            for f in info["frames"]:
                md5_global.setdefault(f["md5"], []).append(f"{folder.name}/{f['name']}")
            sheet_path = make_contact_sheet(info, folder)
            print(f"  -> {sheet_path.relative_to(ROOT)} (lap_med={info['lap960_med']}, dark={len(info['dark_or_flat_frames'])})", flush=True)

    cross_dups: dict[str, int] = {}
    for _, refs in md5_global.items():
        folders_set = sorted({r.split("/")[0] for r in refs})
        if len(folders_set) > 1:
            key = " == ".join(folders_set)
            cross_dups[key] = cross_dups.get(key, 0) + 1

    groups = [
        ["pad-i", "pad-ii", "pad-iii", "pad-iv"],
        ["ignition-i", "ignition-ii", "ignition-iii", "ignition-iv"],
        ["ascend-i", "ascend-ii"],
        ["seperation-i"],
        ["separated-i"],
        ["separated-aligning"],
        ["catching"],
    ]

    boundary_scores = []
    for grp in groups:
        for i in range(len(grp)):
            for j in range(len(grp)):
                if i != j and grp[i] in audits and grp[j] in audits:
                    boundary_scores.append(score_boundary_pair(audits[grp[i]], audits[grp[j]]))

    for g in range(len(groups) - 1):
        for fa in groups[g]:
            for fb in groups[g + 1]:
                if fa in audits and fb in audits:
                    boundary_scores.append(score_boundary_pair(audits[fa], audits[fb]))

    serializable_audits = {
        k: {kk: vv for kk, vv in v.items() if kk != "_small_cache"}
        for k, v in audits.items()
    }
    report = {
        "folders": serializable_audits,
        "cross_folder_exact_md5_matches": cross_dups,
        "boundary_scores": boundary_scores,
    }
    report_path = OUT_DIR / "audit_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote {report_path.relative_to(ROOT)}", flush=True)


if __name__ == "__main__":
    main()
