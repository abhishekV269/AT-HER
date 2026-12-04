# AT-HER — 2K Launch & Tower-Catch Scrollytelling Experience

A cinema-grade, scroll-driven interactive mission sequence (**Pre-Launch → Ignition & Liftoff → Ascent → Stage Separation & Reentry → Booster Tower Catch**) powered by a custom `2560×1440` AI-upscaled frame pipeline and a zero-dependency TypeScript + Canvas 2D scrollytelling engine.

---

## Repository Structure

```text
AT-HER/
├── _output/
│   ├── scripts/
│   │   ├── audit_and_contacts.py      # Raw PNG inventory, sharpness/MD5/SSIM audit & contact sheets
│   │   ├── inspect_boundaries.py      # Cross-folder seam visualizers
│   │   ├── inspect_seams_fast.py      # Fast seam diagnostics
│   │   ├── build_sequence.py          # Phase 2 1080p continuity & seam-bridge builder
│   │   └── build_sequence_sr_2k.py    # Phase 3 2K Vulkan AI SR (4xLSDIRCompactC3) & WebP/MP4 builder
│   ├── final/
│   │   └── manifest.json              # Canonical 826-frame (2560x1440 @ 30fps) chapter & seam metadata
│   ├── audit_report.json              # Automated audit metrics across 1,133 raw frames (14 folders)
│   ├── cutlist.json                   # Curated Path B sequence cutlist
│   ├── star_alpha_exact.npy           # Calibrated inverse-alpha map for watermark removal
│   └── star_mask_roi.npy              # ROI mask for bottom-right corner sparkle cleanup
└── web/
    ├── index.html
    ├── package.json
    ├── tsconfig.json
    ├── vite.config.ts
    ├── public/sequence/
    │   └── manifest.json              # Synced sequence manifest (frames dir excluded from git)
    └── src/
        ├── main.ts
        ├── app/ScrollyOrchestrator.ts # Critically-damped scroll spring (omega=13.0) & rAF loop
        ├── config/missionChapters.ts  # 5 mission phases, telemetry curves, palettes & physics beats
        ├── engine/
        │   ├── FramePreloader.ts      # Two-tier compressed Blob + 110-slot LRU ImageBitmap GPU cache
        │   ├── ScrubCanvas.ts         # DPR<=2 cover canvas, active dual-blend & resting integer snap
        │   └── AtmosphereController.ts# Smootherstep atmospheric CSS variable crossfader
        ├── components/TelemetryPane.ts# Borderless subtitle-style telemetry & progressive physics HUD
        └── styles/main.css
```

> **Note on Ignored Heavy Media:** The 14 raw PNG folders, `.venv/`, `_tools/`, `web/node_modules/`, `web/dist/`, intermediate `_output/work*` caches, `.mp4` videos (`master_preview.mp4`, `scrolly_intra.mp4`), verification `.jpg` sheets, and the 826 exported `.webp` frames (`scrolly_frames_webp/`, `~228 MB`) are excluded via `.gitignore` to keep the repository lightweight.

---

## Architecture Overview

### 1. Frame Curation & 2K AI Super-Resolution Pipeline (`_output/scripts/`)
- **Automated Audit (`audit_and_contacts.py`):** Evaluates `1,133` raw PNG frames across 14 folders using MD5 deduplication, scale-normalized Laplacian variance (`lap_960`), luminance/clipping checks, frame-to-frame MAD/SSIM jump detection, and composite cross-folder boundary scores (`0.50*SSIM + 0.30*edge_corr + 0.20*(1 - hist_dist)`).
- **Watermark & Edge Cleanup:** Removes the bottom-right sparkle via calibrated inverse-alpha matting (`star_alpha_exact.npy` + `cv2.INPAINT_TELEA`) followed by a uniform `3.0%` (`1.5%` per edge) 16:9 crop.
- **2K Vulkan SR & Continuity (`build_sequence_sr_2k.py`):**
  - Resumable chunked Vulkan upscaling (`1600×900 → 2560×1440`) with `4xLSDIRCompactC3` via `upscayl-bin.exe` across `668` unique curated frames (ending cleanly at locked tower-catch frame `catching/122.png`).
  - Blends `75%` AI detail + `25%` native structure + `12%` high-pass detail with highlight protection (`hi_guard`) and flat-sky triangular dithering, plus `DISOpticalFlow` temporal stabilization (`14%` max blend).
  - Bridges all `15` seams (`158` synthesized frames → **`826` total frames**, `27.533 s` @ `30 fps`) using `cv2.MOTION_EUCLIDEAN` ECC alignment ramps, `20`-frame `CIE Lab` exposure ramps, `ffmpeg minterpolate`, `DISOpticalFlow` morphs, and `smootherstep` dissolves.

### 2. Scrollytelling Web Engine (`web/`)
- **Zero-dependency TypeScript + Vite:** No external animation or UI libraries (`~21 kB` production JS bundle).
- **Two-Tier Memory Cache (`FramePreloader.ts`):** Keeps all fetched WebP `Blob`s in memory while capping decoded GPU `ImageBitmap` objects at `110` slots (pinning entry frames, prioritizing a `[-28, +36]` decode window, and calling `bmp.close()` on LRU eviction) to avoid browser OOM at `2560×1440`.
- **Precision Scrubbing (`ScrubCanvas.ts`):** Blends adjacent frames smoothly during active spring motion and snaps to `Math.round(frameFloat)` once scroll velocity settles (`<= 0.08` frames) for razor-sharp paused frames.
- **Pure Subtitle HUD (`TelemetryPane.ts`):** Floating borderless typography with multi-layer cinema `text-shadow`, edge-less left scrim, interpolated `Altitude` / `Velocity · Mach` / `Axial Load`, and progressive `KEY PHYSICS` reveals.

---

## Quick Start: Running `web/`

### Prerequisites
- **Node.js** `18+` & `npm`
- Populated `web/public/sequence/scrolly_frames_webp/frame_0001.webp` .. `frame_0826.webp` (generated from `_output/scripts/build_sequence_sr_2k.py` or copied from your rendered `_output/final/scrolly_frames_webp/`).

### Run Locally
```bash
cd web
npm install
npm run dev
```

### Type-Check & Production Build
```bash
cd web
npm run build
npm run preview
```

---

## Regenerating the 2K Sequence (`_output/scripts/`)

1. Place the 14 raw source PNG folders (`pad-i`..`catching`) at the repository root.
2. Create a Python `3.11+` `.venv` with `Pillow`, `opencv-python`, `scikit-image`, and `numpy`:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install pillow opencv-python scikit-image numpy
   ```
3. Ensure `ffmpeg` and portable `upscayl-bin.exe` (`4xLSDIRCompactC3` NCNN model) match the paths configured at the top of `_output/scripts/build_sequence_sr_2k.py` (`UPSCAYL_EXE`, `UPSCAYL_MODELS`, `FFMPEG`).
4. Run the full 2K SR & stitching pipeline:
   ```bash
   .venv\Scripts\python.exe _output/scripts/build_sequence_sr_2k.py
   ```
5. Sync the generated WebPs and manifest into the frontend public assets directory:
   ```powershell
   Copy-Item _output\final\manifest.json web\public\sequence\manifest.json -Force
   Copy-Item _output\final\scrolly_frames_webp web\public\sequence\ -Recurse -Force
   ```
