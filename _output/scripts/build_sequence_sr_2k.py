"""Phase 3: AI Super-Resolution (4xLSDIRCompactC3) -> Supersampled 2560x1440 Cinema Pipeline.

Non-destructive: reads untouched source PNGs, upscales 676 unique source frames via Vulkan GPU
(`upscayl-bin.exe`), blends 75% AI detail + 25% native 2.5K/4K structural luminance, applies
light optical-flow temporal stabilization, ECC alignment, Lab color ramps, and 15 seam bridges,
then exports 2560x1440 WebPs (q=92) + MP4s + manifest.json inside `_output/final/`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "_output"
WORK_SR = OUT_DIR / "work_sr"
IN_900_DIR = WORK_SR / "in_900"
ORIG_2K_DIR = WORK_SR / "orig_2k"
AI_2K_DIR = WORK_SR / "ai_2k"
FINAL_FRAMES_DIR = WORK_SR / "final_frames_2k"
FINAL_DIR = OUT_DIR / "final"
WEBP_DIR = FINAL_DIR / "scrolly_frames_webp"

UPSCAYL_EXE = ROOT / "_tools" / "upscayl" / "upscayl-bin-20251207-174704-windows" / "upscayl-bin.exe"
UPSCAYL_MODELS = ROOT / "_tools" / "upscayl" / "models"
FFMPEG = r"C:\Program Files\ShareX\ffmpeg.exe"

TARGET_W = 2560
TARGET_H = 1440
SR_IN_W = 1600
SR_IN_H = 900
TARGET_FPS = 30
CROP_MARGIN = 0.015

RNG = np.random.default_rng(42)
DITHER_FIELD = RNG.triangular(-0.45, 0.0, 0.45, size=(TARGET_H, TARGET_W, 1)).astype(np.float32)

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
        "nums": list(range(4, 48)) + list(range(49, 123)),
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


def key_for(folder: str, num: int) -> str:
    return f"{folder}__{num:03d}"


def prepare_source_pair(args: tuple[str, int]) -> str:
    folder, num = args
    key = key_for(folder, num)
    p_900 = IN_900_DIR / f"{key}.png"
    p_orig = ORIG_2K_DIR / f"{key}.png"
    if p_900.exists() and p_orig.exists():
        return key

    src = frame_path(folder, num)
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

    mx, my = int(round(w * CROP_MARGIN)), int(round(h * CROP_MARGIN))
    cropped = raw[my : h - my, mx : w - mx]

    orig_2k = cv2.resize(cropped, (TARGET_W, TARGET_H), interpolation=cv2.INTER_LANCZOS4)
    in_900 = cv2.resize(cropped, (SR_IN_W, SR_IN_H), interpolation=cv2.INTER_AREA)

    cv2.imwrite(str(p_orig), orig_2k, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    cv2.imwrite(str(p_900), in_900, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    return key


def run_resumable_vulkan_sr(keys: list[str], chunk_size: int = 24) -> None:
    pending = [k for k in keys if not (AI_2K_DIR / f"{k}.png").exists()]
    total = len(keys)
    done_start = total - len(pending)
    print(f"Vulkan AI SR queue: {done_start}/{total} cached, {len(pending)} remaining.", flush=True)
    if not pending:
        return

    t_global = time.time()
    processed_now = 0
    for start in range(0, len(pending), chunk_size):
        chunk = pending[start : start + chunk_size]
        with tempfile.TemporaryDirectory() as td_in, tempfile.TemporaryDirectory() as td_out:
            for k in chunk:
                shutil.copy2(IN_900_DIR / f"{k}.png", Path(td_in) / f"{k}.png")
            t0 = time.time()
            cmd = [
                str(UPSCAYL_EXE),
                "-i", td_in,
                "-o", td_out,
                "-n", "4xLSDIRCompactC3",
                "-m", str(UPSCAYL_MODELS),
                "-r", f"{TARGET_W}x{TARGET_H}",
                "-t", "128",
                "-j", "1:1:1",
                "-f", "png",
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"upscayl-bin failed ({res.returncode}): {res.stderr}")
            for k in chunk:
                out_f = Path(td_out) / f"{k}.png"
                if not out_f.exists():
                    raise FileNotFoundError(f"Missing AI output for {k}")
                shutil.move(str(out_f), str(AI_2K_DIR / f"{k}.png"))

        processed_now += len(chunk)
        elapsed = time.time() - t_global
        rate = elapsed / processed_now
        rem = len(pending) - processed_now
        eta_min = (rem * rate) / 60.0
        print(
            f"  AI SR progress: {done_start + processed_now}/{total} "
            f"({rate:.2f}s/frame, ETA {eta_min:.1f} min)",
            flush=True,
        )


def blend_ai_with_native(key: str) -> np.ndarray:
    """Blend 75% AI-restored 2K detail with 25% native 2.5K/4K structure + flat-sky deband."""
    ai = cv2.imread(str(AI_2K_DIR / f"{key}.png"))
    orig = cv2.imread(str(ORIG_2K_DIR / f"{key}.png"))
    if ai.shape[:2] != (TARGET_H, TARGET_W):
        ai = cv2.resize(ai, (TARGET_W, TARGET_H), interpolation=cv2.INTER_LANCZOS4)

    a = ai.astype(np.float32)
    o = orig.astype(np.float32)

    # Protect intense Raptor plume highlights (>0.92 luma) from any tone shift
    luma = (0.114 * o[:, :, 0] + 0.587 * o[:, :, 1] + 0.299 * o[:, :, 2]) / 255.0
    hi_guard = np.clip((0.94 - luma) / 0.12, 0.0, 1.0)[:, :, None]
    w_ai = 0.75 * hi_guard

    # Subtle 12% native high-pass micro-detail preservation (steel rings, lattice rivets)
    hp = o - cv2.GaussianBlur(o, (0, 0), 1.2)
    merged = w_ai * a + (1.0 - w_ai) * o + 0.12 * hp * hi_guard

    # Subtle dither only in flat sky/space regions (gradient < 6.0)
    gray_o = cv2.cvtColor(orig, cv2.COLOR_BGR2GRAY).astype(np.float32)
    grad = np.abs(cv2.Sobel(gray_o, cv2.CV_32F, 1, 1, ksize=3))[:, :, None]
    flat_mask = np.clip((8.0 - grad) / 6.0, 0.0, 1.0)
    return np.clip(merged + DITHER_FIELD * flat_mask, 0.0, 255.0).astype(np.uint8)


def temporal_stabilize_segment(imgs: list[np.ndarray]) -> list[np.ndarray]:
    """Gentle motion-compensated temporal stabilizer (14% blend where flow match < 6.0 luma) to kill shimmer."""
    if len(imgs) < 3:
        return imgs
    out = [imgs[0]]
    dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)
    grays = [cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (640, 360)) for im in imgs]
    gx, gy = np.meshgrid(np.arange(TARGET_W, dtype=np.float32), np.arange(TARGET_H, dtype=np.float32))
    sx, sy = TARGET_W / 640.0, TARGET_H / 360.0

    for i in range(1, len(imgs) - 1):
        fl_p = cv2.resize(dis.calc(grays[i], grays[i - 1], None), (TARGET_W, TARGET_H))
        fl_n = cv2.resize(dis.calc(grays[i], grays[i + 1], None), (TARGET_W, TARGET_H))
        fl_p[:, :, 0] *= sx
        fl_p[:, :, 1] *= sy
        fl_n[:, :, 0] *= sx
        fl_n[:, :, 1] *= sy

        wp = cv2.remap(imgs[i - 1], gx + fl_p[:, :, 0], gy + fl_p[:, :, 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
        wn = cv2.remap(imgs[i + 1], gx + fl_n[:, :, 0], gy + fl_n[:, :, 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
        cur = imgs[i].astype(np.float32)

        avg_nbr = 0.5 * (wp + wn)
        err = np.abs(cur - avg_nbr).mean(axis=2, keepdims=True)
        # Only stabilize low-residual pixels (static trusses, sky, terrain), skip fast plumes
        w_stab = 0.14 * np.clip((6.5 - err) / 4.0, 0.0, 1.0)
        out.append(np.clip((1.0 - w_stab) * cur + w_stab * avg_nbr, 0, 255).astype(np.uint8))

    out.append(imgs[-1])
    return out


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
    flow_ab = cv2.GaussianBlur(np.clip(flow_ab, -max_disp, max_disp), (55, 55), 0)
    flow_ba = cv2.GaussianBlur(np.clip(flow_ba, -max_disp, max_disp), (55, 55), 0)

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
    return [
        cv2.addWeighted(frame_a, 1.0 - smootherstep(k / (n_mid + 1)), frame_b, smootherstep(k / (n_mid + 1)), 0)
        for k in range(1, n_mid + 1)
    ]


def main() -> None:
    IN_900_DIR.mkdir(parents=True, exist_ok=True)
    ORIG_2K_DIR.mkdir(parents=True, exist_ok=True)
    AI_2K_DIR.mkdir(parents=True, exist_ok=True)
    if FINAL_FRAMES_DIR.exists():
        shutil.rmtree(FINAL_FRAMES_DIR)
    FINAL_FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    FINAL_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Prepare all unique source pairs (900p SR input + native 2K Lanczos reference)
    all_pairs: list[tuple[str, int]] = []
    seen = set()
    for seg in SEGMENTS:
        for num in seg["nums"]:
            pair = (seg["folder"], num)
            if pair not in seen:
                seen.add(pair)
                all_pairs.append(pair)

    workers = min(8, os.cpu_count() or 4)
    print(f"Preparing {len(all_pairs)} unique source frames...", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        all_keys = list(pool.map(prepare_source_pair, all_pairs))

    # 2. Resumable Vulkan AI Super-Resolution batch
    run_resumable_vulkan_sr(all_keys, chunk_size=24)

    # 3. Load 75/25 + HP blended frames per segment + apply light temporal stabilization
    seg_frames: list[list[np.ndarray]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for seg in SEGMENTS:
            keys = [key_for(seg["folder"], n) for n in seg["nums"]]
            print(f"Blending & stabilizing {seg['id']} ({len(keys)} frames)...", flush=True)
            imgs = list(pool.map(blend_ai_with_native, keys))
            imgs = temporal_stabilize_segment(imgs)
            seg_frames.append(imgs)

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

    print("Synthesizing 2560x1440 seam bridges...", flush=True)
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

    total_frames = len(final_sequence)
    print(f"Total 2560x1440 frames: {total_frames} ({total_frames / TARGET_FPS:.2f}s @ {TARGET_FPS}fps)", flush=True)

    if WEBP_DIR.exists():
        shutil.rmtree(WEBP_DIR)
    WEBP_DIR.mkdir(parents=True, exist_ok=True)

    def write_frame_outputs(args: tuple[int, np.ndarray]) -> None:
        idx_1, bgr = args
        fname = f"frame_{idx_1:04d}"
        cv2.imwrite(str(FINAL_FRAMES_DIR / f"{fname}.png"), bgr, [cv2.IMWRITE_PNG_COMPRESSION, 2])
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        Image.fromarray(rgb).save(WEBP_DIR / f"{fname}.webp", "WEBP", quality=92, method=6)

    print("Writing 2560x1440 PNG work frames & q=92 WebP sequence...", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(write_frame_outputs, enumerate(final_sequence, start=1)))

    master_mp4 = FINAL_DIR / "master_preview.mp4"
    print(f"Encoding 2560x1440 {master_mp4.name} (CRF 15)...", flush=True)
    subprocess.run([
        FFMPEG, "-y", "-loglevel", "warning",
        "-framerate", str(TARGET_FPS),
        "-i", str(FINAL_FRAMES_DIR / "frame_%04d.png"),
        "-c:v", "libx264", "-preset", "slow", "-crf", "15",
        "-pix_fmt", "yuv420p", "-r", str(TARGET_FPS),
        "-movflags", "+faststart",
        str(master_mp4),
    ], check=True)

    scrolly_mp4 = FINAL_DIR / "scrolly_intra.mp4"
    print(f"Encoding 2560x1440 {scrolly_mp4.name} (all-intra CRF 17)...", flush=True)
    subprocess.run([
        FFMPEG, "-y", "-loglevel", "warning",
        "-framerate", str(TARGET_FPS),
        "-i", str(FINAL_FRAMES_DIR / "frame_%04d.png"),
        "-c:v", "libx264", "-preset", "slow",
        "-g", "1", "-keyint_min", "1", "-crf", "17",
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
    print("Wrote _output/final/manifest.json (2560x1440)", flush=True)


if __name__ == "__main__":
    main()
