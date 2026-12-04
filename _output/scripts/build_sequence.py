"""Phase 2 (CAS Cinema Fidelity): Edge-preserving CAS sharpening, q95 WebP, and locked catch cutoff.

Reads approved Path B source frames read-only, truncates `catching` cleanly at `122.png`
where Mechazilla chopstick arms lock around the booster, and writes all outputs to `_output/`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "_output"
WORK_DIR = OUT_DIR / "work"
FINAL_FRAMES_DIR = WORK_DIR / "final_frames"
FINAL_DIR = OUT_DIR / "final"
WEBP_DIR = FINAL_DIR / "scrolly_frames_webp"
FFMPEG = r"C:\Program Files\ShareX\ffmpeg.exe"

TARGET_W = 1920
TARGET_H = 1080
TARGET_FPS = 30
CROP_MARGIN = 0.015  # 1.5% on each side => 3.0% uniform edge-preserving 16:9 crop

# Deterministic gradient-masked dither field (applied ONLY in ultra-flat sky/space zones)
RNG = np.random.default_rng(42)
DITHER_FIELD = RNG.triangular(-0.45, 0.0, 0.45, size=(TARGET_H, TARGET_W, 1)).astype(np.float32)

# Path B Cutlist Segments (truncated at catching/122.png where arms snugly hold booster)
SEGMENTS: list[dict[str, Any]] = [
    {
        "id": "pad_01_swoop",
        "chapter": "pad",
        "folder": "pad-ii",
        "nums": list(range(2, 23)),
        "seam_after": {"type": "cross_dissolve", "frames": 12, "ecc_align": False, "label": "pad-ii/22 -> pad-ii/26"},
    },
    {
        "id": "pad_02_hero",
        "chapter": "pad",
        "folder": "pad-ii",
        "nums": list(range(26, 41)),
        "seam_after": {"type": "minterpolate", "frames": 6, "ecc_align": True, "label": "pad-ii/40 -> pad-iv/02"},
    },
    {
        "id": "pad_03_crane",
        "chapter": "pad",
        "folder": "pad-iv",
        "nums": list(range(2, 33)),
        "seam_after": {"type": "cross_dissolve", "frames": 12, "ecc_align": False, "label": "pad-iv/32 -> pad-iii/01"},
    },
    {
        "id": "pad_04_closeup",
        "chapter": "pad",
        "folder": "pad-iii",
        "nums": list(range(1, 21)),
        "seam_after": {"type": "cross_dissolve", "frames": 12, "ecc_align": False, "label": "pad-iii/20 -> ignition-ii/01"},
    },
    {
        "id": "ign_01_nozzles_pre",
        "chapter": "ignition",
        "folder": "ignition-ii",
        "nums": list(range(1, 8)),
        "seam_after": {"type": "minterpolate", "frames": 10, "ecc_align": True, "label": "ignition-ii/07 -> ignition-ii/08"},
    },
    {
        "id": "ign_02_nozzles_fire",
        "chapter": "ignition",
        "folder": "ignition-ii",
        "nums": list(range(8, 24)),
        "seam_after": {"type": "motion_blend", "frames": 12, "ecc_align": False, "label": "ignition-ii/23 -> ignition-ii/24"},
    },
    {
        "id": "ign_03_olm_fireball",
        "chapter": "ignition",
        "folder": "ignition-ii",
        "nums": list(range(24, 51)),
        "seam_after": {"type": "motion_blend", "frames": 12, "ecc_align": False, "label": "ignition-ii/50 -> ignition-iii/094"},
    },
    {
        "id": "ign_04_smoke_bridge",
        "chapter": "ignition",
        "folder": "ignition-iii",
        "nums": list(range(94, 112)),
        "seam_after": {"type": "motion_blend", "frames": 12, "ecc_align": False, "label": "ignition-iii/111 -> ascend-i/001"},
    },
    {
        "id": "asc_01_liftoff_a",
        "chapter": "ascent",
        "folder": "ascend-i",
        "nums": list(range(1, 16)),
        "seam_after": {"type": "minterpolate", "frames": 6, "ecc_align": True, "label": "ascend-i/015 -> ascend-i/023"},
    },
    {
        "id": "asc_02_liftoff_b",
        "chapter": "ascent",
        "folder": "ascend-i",
        "nums": list(range(23, 42)),
        "seam_after": {"type": "cross_dissolve", "frames": 12, "ecc_align": False, "label": "ascend-i/041 -> ascend-i/053"},
    },
    {
        "id": "asc_03_pitchover",
        "chapter": "ascent",
        "folder": "ascend-i",
        "nums": list(range(53, 97)),
        "seam_after": {"type": "minterpolate", "frames": 8, "ecc_align": True, "label": "ascend-i/096 -> seperation-i/001"},
    },
    {
        "id": "sep_01_hotstage",
        "chapter": "separation",
        "folder": "seperation-i",
        "nums": list(range(1, 82)),
        "seam_after": {"type": "motion_blend", "frames": 12, "ecc_align": False, "label": "seperation-i/081 -> seperation-i/087"},
    },
    {
        "id": "sep_02_booster_flip",
        "chapter": "separation",
        "folder": "seperation-i",
        "nums": list(range(87, 121)),
        "seam_after": {"type": "minterpolate", "frames": 8, "ecc_align": True, "label": "seperation-i/120 -> separated-i/001"},
    },
    {
        "id": "sep_03_reentry",
        "chapter": "separation",
        "folder": "separated-i",
        "nums": list(range(1, 121)),
        "seam_after": {"type": "cross_dissolve", "frames": 12, "ecc_align": False, "label": "separated-i/120 -> separated-aligning/059"},
    },
    {
        "id": "sep_04_aligning",
        "chapter": "separation",
        "folder": "separated-aligning",
        "nums": list(range(59, 141)),
        "seam_after": {"type": "motion_blend", "frames": 12, "ecc_align": False, "label": "separated-aligning/140 -> catching/004"},
    },
    {
        "id": "catch_01_hover",
        "chapter": "catch",
        "folder": "catching",
        "nums": list(range(4, 48)) + list(range(49, 123)),  # stops cleanly at 122.png (arms snugly locked)
        "seam_after": None,
    },
]


def smootherstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * t * (10.0 + t * (-15.0 + 6.0 * t))


def frame_path(folder: str, num: int) -> Path:
    two_digit = {"pad-i", "pad-ii", "pad-iii", "pad-iv", "ignition-i", "ignition-ii"}
    fmt = "{:02d}.png" if folder in two_digit else "{:03d}.png"
    p = ROOT / folder / fmt.format(num)
    if not p.exists():
        raise FileNotFoundError(f"Missing expected source frame: {p}")
    return p


def build_sparkle_cleaner() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    alpha_exact = np.load(OUT_DIR / "star_alpha_exact.npy")
    star_mask = np.load(OUT_DIR / "star_mask_roi.npy")
    star_r = cv2.resize(star_mask, (alpha_exact.shape[1], alpha_exact.shape[0]), interpolation=cv2.INTER_NEAREST)
    ring_r = cv2.dilate(star_r, np.ones((11, 11), np.uint8)) - cv2.dilate(star_r, np.ones((3, 3), np.uint8))
    rim_r = cv2.dilate(star_r, np.ones((5, 5), np.uint8)) - cv2.erode(star_r, np.ones((3, 3), np.uint8))
    inner_r = cv2.erode(star_r, np.ones((3, 3), np.uint8))
    return alpha_exact, ring_r, rim_r, inner_r


SPARKLE_ASSETS = build_sparkle_cleaner()


def contrast_adaptive_sharpen(bgr_u8: np.ndarray, strength: float = 0.28) -> np.ndarray:
    """Halo-free Contrast Adaptive Sharpening (CAS) in float32 + flat-gradient sky debanding."""
    rgb = bgr_u8.astype(np.float32) * (1.0 / 255.0)
    # Pad 1px border for 4-neighbor min/max & average
    p = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), mode="edge")
    c = p[1:-1, 1:-1]
    n = p[:-2, 1:-1]
    s = p[2:, 1:-1]
    w = p[1:-1, :-2]
    e = p[1:-1, 2:]

    # Local dynamic range across 5-tap cross
    mn = np.minimum(c, np.minimum(np.minimum(n, s), np.minimum(w, e)))
    mx = np.maximum(c, np.maximum(np.maximum(n, s), np.maximum(w, e)))

    # CAS adaptive sharpening weight: boosts low/mid-contrast detail, backs off on high-contrast edges
    amp = np.sqrt(np.clip(np.minimum(mn, 1.0 - mx) / np.maximum(mx, 1e-5), 0.0, 1.0))

    # Highlight & dark-shadow protection: protect exhaust plumes (>0.88) and deep space noise (<0.05)
    luma = 0.114 * c[:, :, 0] + 0.587 * c[:, :, 1] + 0.299 * c[:, :, 2]
    hi_guard = np.clip((0.94 - luma) / 0.14, 0.0, 1.0)[:, :, None]
    lo_guard = np.clip((luma - 0.03) / 0.06, 0.0, 1.0)[:, :, None]

    # Negative kernel weight per FidelityFX CAS
    w_cas = -strength * amp * hi_guard * lo_guard
    # Smooth out tiny flat-area pixel noise (local range < 0.015)
    local_range = (mx - mn).max(axis=2, keepdims=True)
    detail_guard = np.clip((local_range - 0.010) / 0.025, 0.0, 1.0)
    w_cas *= detail_guard

    out = (c + w_cas * (n + s + w + e - 4.0 * c)) / np.maximum(1.0 + 0.0 * w_cas, 1e-5)
    # Apply subtle dither ONLY in ultra-flat sky/space gradients so textured steel stays 100% noise-free
    flat_mask = np.clip((0.025 - local_range) / 0.020, 0.0, 1.0)
    out_255 = np.clip(out * 255.0 + DITHER_FIELD * flat_mask, 0.0, 255.0).astype(np.uint8)
    return out_255


def clean_crop_resize(src: Path) -> np.ndarray:
    """Read source PNG, clean corner sparkle, 3% crop, Lanczos resize, float32 CAS sharpen."""
    raw = cv2.imdecode(np.frombuffer(src.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    h, w = raw.shape[:2]

    alpha_exact, ring_base, rim_base, inner_base = SPARKLE_ASSETS
    y1, y2 = int(h * 0.77), int(h * 0.88)
    x1, x2 = int(w * 0.86), int(w * 0.94)
    roi = raw[y1:y2, x1:x2]
    rh, rw = roi.shape[:2]

    ring_r = cv2.resize(ring_base, (rw, rh), interpolation=cv2.INTER_NEAREST)
    inner_r = cv2.resize(inner_base, (rw, rh), interpolation=cv2.INTER_NEAREST)
    gray_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY).astype(np.float32)
    step = float(gray_roi[inner_r > 0].mean() - gray_roi[ring_r > 0].mean())

    if step > 8.0:
        a_r = cv2.resize(alpha_exact, (rw, rh), interpolation=cv2.INTER_LINEAR)[:, :, None]
        inv = np.clip((roi.astype(np.float32) - a_r * 255.0) / np.maximum(1.0 - a_r, 0.40), 0, 255).astype(np.uint8)
        rim_r = cv2.resize(rim_base, (rw, rh), interpolation=cv2.INTER_NEAREST)
        raw[y1:y2, x1:x2] = cv2.inpaint(inv, rim_r, 3, cv2.INPAINT_TELEA)

    mx = int(round(w * CROP_MARGIN))
    my = int(round(h * CROP_MARGIN))
    cropped = raw[my : h - my, mx : w - mx]
    resized = cv2.resize(cropped, (TARGET_W, TARGET_H), interpolation=cv2.INTER_LANCZOS4)
    return contrast_adaptive_sharpen(resized, strength=0.30)


def apply_ecc_alignment_ramp(tail_imgs: list[np.ndarray], head_imgs: list[np.ndarray]) -> None:
    if not tail_imgs or not head_imgs:
        return
    ref = cv2.resize(cv2.cvtColor(tail_imgs[-1], cv2.COLOR_BGR2GRAY), (480, 270))
    mov = cv2.resize(cv2.cvtColor(head_imgs[0], cv2.COLOR_BGR2GRAY), (480, 270))
    warp = np.eye(2, 3, dtype=np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 70, 1e-4)
    try:
        _, warp = cv2.findTransformECC(ref, mov, warp, cv2.MOTION_EUCLIDEAN, criteria)
    except cv2.error:
        return

    warp_full = warp.copy()
    warp_full[0, 2] *= TARGET_W / 480.0
    warp_full[1, 2] *= TARGET_H / 270.0
    if abs(float(warp_full[0, 2])) > TARGET_W * 0.05 or abs(float(warp_full[1, 2])) > TARGET_H * 0.05:
        return

    ident = np.eye(2, 3, dtype=np.float32)
    ramp_n = min(12, len(head_imgs))
    for k in range(ramp_n):
        w = (1.0 - smootherstep((k + 1) / (ramp_n + 1))) * 0.90
        m_k = (1.0 - w) * ident + w * warp_full
        head_imgs[k] = cv2.warpAffine(
            head_imgs[k], m_k, (TARGET_W, TARGET_H),
            flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REPLICATE
        )


def lab_stats(bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    return lab.mean(axis=(0, 1)), np.maximum(lab.std(axis=(0, 1)), 1e-3)


def apply_lab_shift(
    bgr: np.ndarray,
    src_mean: np.ndarray,
    src_std: np.ndarray,
    tgt_mean: np.ndarray,
    tgt_std: np.ndarray,
    weight: float,
) -> np.ndarray:
    if weight <= 1e-4:
        return bgr
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    scale = np.clip(tgt_std / src_std, 0.72, 1.36)
    matched = (lab - src_mean) * scale + tgt_mean
    blended = np.clip((1.0 - weight) * lab + weight * matched, 0, 255).astype(np.uint8)
    return cv2.cvtColor(blended, cv2.COLOR_LAB2BGR)


def synth_minterpolate(frame_a: np.ndarray, frame_b: np.ndarray, n_mid: int) -> list[np.ndarray]:
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        cv2.imwrite(str(td_p / "in_01.png"), frame_a)
        cv2.imwrite(str(td_p / "in_02.png"), frame_b)
        out_fps = n_mid + 1
        cmd = [
            FFMPEG, "-y", "-loglevel", "error", "-framerate", "1",
            "-i", str(td_p / "in_%02d.png"),
            "-vf", f"minterpolate=fps={out_fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:scd=none",
            "-frames:v", str(n_mid + 2),
            str(td_p / "out_%02d.png"),
        ]
        subprocess.run(cmd, check=True)
        mids = []
        for idx in range(2, n_mid + 2):
            p = td_p / f"out_{idx:02d}.png"
            if p.exists():
                mids.append(cv2.imread(str(p)))
        while len(mids) < n_mid:
            alpha = smootherstep((len(mids) + 1) / (n_mid + 1))
            mids.append(cv2.addWeighted(frame_a, 1.0 - alpha, frame_b, alpha, 0))
        return mids[:n_mid]


def synth_motion_blend(frame_a: np.ndarray, frame_b: np.ndarray, n_mid: int) -> list[np.ndarray]:
    ga = cv2.cvtColor(frame_a, cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(frame_b, cv2.COLOR_BGR2GRAY)
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow_ab = dis.calc(ga, gb, None)
    flow_ba = dis.calc(gb, ga, None)

    max_disp = TARGET_W * 0.045
    flow_ab = cv2.GaussianBlur(np.clip(flow_ab, -max_disp, max_disp), (45, 45), 0)
    flow_ba = cv2.GaussianBlur(np.clip(flow_ba, -max_disp, max_disp), (45, 45), 0)

    grid_x, grid_y = np.meshgrid(np.arange(TARGET_W, dtype=np.float32), np.arange(TARGET_H, dtype=np.float32))
    mids = []
    for k in range(1, n_mid + 1):
        alpha = smootherstep(k / (n_mid + 1))
        map_ax = grid_x - alpha * flow_ab[:, :, 0]
        map_ay = grid_y - alpha * flow_ab[:, :, 1]
        map_bx = grid_x - (1.0 - alpha) * flow_ba[:, :, 0]
        map_by = grid_y - (1.0 - alpha) * flow_ba[:, :, 1]
        wa = cv2.remap(frame_a, map_ax, map_ay, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        wb = cv2.remap(frame_b, map_bx, map_by, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
        mids.append(cv2.addWeighted(wa, 1.0 - alpha, wb, alpha, 0))
    return mids


def synth_cross_dissolve(frame_a: np.ndarray, frame_b: np.ndarray, n_mid: int) -> list[np.ndarray]:
    mids = []
    for k in range(1, n_mid + 1):
        alpha = smootherstep(k / (n_mid + 1))
        mids.append(cv2.addWeighted(frame_a, 1.0 - alpha, frame_b, alpha, 0))
    return mids


def process_segment_frames(seg: dict[str, Any], pool: ThreadPoolExecutor) -> list[np.ndarray]:
    paths = [frame_path(seg["folder"], n) for n in seg["nums"]]
    return list(pool.map(clean_crop_resize, paths))


def main() -> None:
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    FINAL_FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    FINAL_DIR.mkdir(parents=True, exist_ok=True)
    if WEBP_DIR.exists():
        shutil.rmtree(WEBP_DIR)
    WEBP_DIR.mkdir(parents=True, exist_ok=True)

    (OUT_DIR / "cutlist.json").write_text(json.dumps(SEGMENTS, indent=2), encoding="utf-8")

    workers = min(8, os.cpu_count() or 4)
    seg_frames: list[list[np.ndarray]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for seg in SEGMENTS:
            print(f"Loading & CAS-enhancing {seg['id']} ({seg['folder']}, {len(seg['nums'])} frames)...", flush=True)
            seg_frames.append(process_segment_frames(seg, pool))

    print("Applying micro spatial ECC alignment on continuous seams...", flush=True)
    for i, seg in enumerate(SEGMENTS[:-1]):
        seam = seg.get("seam_after")
        if seam and seam.get("ecc_align"):
            apply_ecc_alignment_ramp(seg_frames[i], seg_frames[i + 1])

    print("Applying 20-frame S-curve CIE Lab boundary color/exposure ramps...", flush=True)
    head_stats, tail_stats = [], []
    for imgs in seg_frames:
        h_slice = imgs[: min(6, len(imgs))]
        t_slice = imgs[-min(6, len(imgs)) :]
        head_stats.append((
            np.mean([lab_stats(im)[0] for im in h_slice], axis=0),
            np.mean([lab_stats(im)[1] for im in h_slice], axis=0),
        ))
        tail_stats.append((
            np.mean([lab_stats(im)[0] for im in t_slice], axis=0),
            np.mean([lab_stats(im)[1] for im in t_slice], axis=0),
        ))

    ramp_len = 20
    for i in range(len(seg_frames) - 1):
        tm, ts = tail_stats[i]
        hm, hs = head_stats[i + 1]
        mid_m = 0.5 * (tm + hm)
        mid_s = 0.5 * (ts + hs)

        na = len(seg_frames[i])
        r_a = min(ramp_len, max(1, (na * 2) // 3))
        for k in range(r_a):
            idx = na - r_a + k
            w = smootherstep((k + 1) / (r_a + 1))
            seg_frames[i][idx] = apply_lab_shift(seg_frames[i][idx], tm, ts, mid_m, mid_s, w)

        nb = len(seg_frames[i + 1])
        r_b = min(ramp_len, max(1, (nb * 2) // 3))
        for k in range(r_b):
            w = 1.0 - smootherstep((k + 1) / (r_b + 1))
            seg_frames[i + 1][k] = apply_lab_shift(seg_frames[i + 1][k], hm, hs, mid_m, mid_s, w)

    print("Synthesizing cinema seam bridges...", flush=True)
    final_sequence: list[np.ndarray] = []
    seam_records: list[dict[str, Any]] = []
    chapter_ranges: dict[str, dict[str, Any]] = {}
    segment_records: list[dict[str, Any]] = []

    for i, (seg, imgs) in enumerate(zip(SEGMENTS, seg_frames)):
        ch = seg["chapter"]
        seg_start = len(final_sequence) + 1
        if ch not in chapter_ranges:
            chapter_ranges[ch] = {"startFrame": seg_start, "endFrame": seg_start}

        final_sequence.extend(imgs)
        seg_end = len(final_sequence)
        chapter_ranges[ch]["endFrame"] = seg_end

        segment_records.append({
            "id": seg["id"],
            "chapter": ch,
            "folder": seg["folder"],
            "sourceFrameCount": len(imgs),
            "startFrame": seg_start,
            "endFrame": seg_end,
        })

        seam = seg.get("seam_after")
        if seam and i + 1 < len(seg_frames):
            fa = imgs[-1]
            fb = seg_frames[i + 1][0]
            n_mid = seam["frames"]
            if seam["type"] == "minterpolate":
                mids = synth_minterpolate(fa, fb, n_mid)
            elif seam["type"] == "cross_dissolve":
                mids = synth_cross_dissolve(fa, fb, n_mid)
            else:
                mids = synth_motion_blend(fa, fb, n_mid)
            seam_start = len(final_sequence) + 1
            final_sequence.extend(mids)
            seam_end = len(final_sequence)
            chapter_ranges[ch]["endFrame"] = seam_end
            seam_records.append({
                "label": seam["label"],
                "type": seam["type"],
                "seamStartFrame": seam_start - 1,
                "bridgeFrames": [seam_start, seam_end],
                "seamEndFrame": seam_end + 1,
            })
            print(f"  Seam {seam['label']} -> {seam['type']} ({len(mids)} frames @ {seam_start}..{seam_end})", flush=True)

    total_frames = len(final_sequence)
    print(f"Total assembled frames: {total_frames} ({total_frames / TARGET_FPS:.2f}s @ {TARGET_FPS}fps)", flush=True)

    def write_frame_outputs(args: tuple[int, np.ndarray]) -> None:
        idx_1, bgr = args
        fname = f"frame_{idx_1:04d}"
        cv2.imwrite(str(FINAL_FRAMES_DIR / f"{fname}.png"), bgr, [cv2.IMWRITE_PNG_COMPRESSION, 3])
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        # Ultra-high fidelity q=95 WebP for full-screen 1080p steel & lattice crispness
        Image.fromarray(rgb).save(WEBP_DIR / f"{fname}.webp", "WEBP", quality=95, method=6)

    print("Writing 1080p PNG work frames & ultra-high fidelity q95 WebP sequence...", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(write_frame_outputs, enumerate(final_sequence, start=1)))

    master_mp4 = FINAL_DIR / "master_preview.mp4"
    print(f"Encoding {master_mp4.name} (CRF 13)...", flush=True)
    subprocess.run([
        FFMPEG, "-y", "-loglevel", "warning",
        "-framerate", str(TARGET_FPS),
        "-i", str(FINAL_FRAMES_DIR / "frame_%04d.png"),
        "-c:v", "libx264", "-preset", "slow", "-crf", "13",
        "-pix_fmt", "yuv420p", "-r", str(TARGET_FPS),
        "-movflags", "+faststart",
        str(master_mp4),
    ], check=True)

    scrolly_mp4 = FINAL_DIR / "scrolly_intra.mp4"
    print(f"Encoding {scrolly_mp4.name} (all-intra CRF 15)...", flush=True)
    subprocess.run([
        FFMPEG, "-y", "-loglevel", "warning",
        "-framerate", str(TARGET_FPS),
        "-i", str(FINAL_FRAMES_DIR / "frame_%04d.png"),
        "-c:v", "libx264", "-preset", "slow",
        "-g", "1", "-keyint_min", "1", "-crf", "15",
        "-pix_fmt", "yuv420p", "-r", str(TARGET_FPS),
        "-movflags", "+faststart",
        str(scrolly_mp4),
    ], check=True)

    for ch, r in chapter_ranges.items():
        r["frameCount"] = r["endFrame"] - r["startFrame"] + 1
        r["startProgress"] = round((r["startFrame"] - 1) / max(1, total_frames - 1), 5)
        r["endProgress"] = round((r["endFrame"] - 1) / max(1, total_frames - 1), 5)

    manifest = {
        "totalFrames": total_frames,
        "fps": TARGET_FPS,
        "durationSeconds": round(total_frames / TARGET_FPS, 3),
        "width": TARGET_W,
        "height": TARGET_H,
        "framePattern": "scrolly_frames_webp/frame_%04d.webp",
        "chapters": chapter_ranges,
        "segments": segment_records,
        "seams": seam_records,
    }
    (FINAL_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print("Wrote _output/final/manifest.json", flush=True)

    seam_rows = []
    for sm in seam_records:
        a_f, b_f = sm["seamStartFrame"], sm["seamEndFrame"]
        b0, b1 = sm["bridgeFrames"]
        q1 = b0 + (b1 - b0) // 4
        mid_f = (b0 + b1) // 2
        q3 = b0 + (3 * (b1 - b0)) // 4
        seam_rows.append((sm["label"], [a_f, b0, q1, mid_f, q3, b1, b_f]))
    cols_s = 7
    tw_s, th_s = 250, 141
    lbl_s, pad_s, hdr_s = 24, 5, 38
    seam_img = Image.new("RGB", (cols_s * (tw_s + pad_s) + pad_s, hdr_s + len(seam_rows) * (th_s + lbl_s + pad_s) + pad_s), (18, 20, 24))
    s_draw = ImageDraw.Draw(seam_img)
    s_draw.text((12, 10), f"CAS Cinema Seam Verification ({total_frames} frames @ q95 WebP)", fill=(240, 245, 255))
    for r_idx, (lbl, fnums) in enumerate(seam_rows):
        for c_idx, fn in enumerate(fnums):
            x0 = pad_s + c_idx * (tw_s + pad_s)
            y0 = hdr_s + pad_s + r_idx * (th_s + lbl_s + pad_s)
            rgb = cv2.cvtColor(final_sequence[fn - 1], cv2.COLOR_BGR2RGB)
            seam_img.paste(Image.fromarray(rgb).resize((tw_s, th_s), Image.Resampling.LANCZOS), (x0, y0))
            tag = ["PRE", "B0", "Q1", "MID", "Q3", "B1", "POST"][c_idx]
            s_draw.text((x0 + 4, y0 + th_s + 4), f"{tag} f{fn:04d} {lbl[:19]}", fill=(230, 235, 240))
    seam_img.save(FINAL_DIR / "verification_seams.jpg", quality=92)
    print("Wrote verification_seams.jpg", flush=True)


if __name__ == "__main__":
    main()
