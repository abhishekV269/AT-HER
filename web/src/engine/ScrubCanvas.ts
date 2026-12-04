import type { DecodedFrame, FramePreloader } from "./FramePreloader.ts";

/**
 * Full-screen DPR-aware HTML5 <canvas> renderer with sub-frame dual-frame
 * alpha interpolation driven directly by the orchestrator's smoothed scroll timeline.
 */
export class ScrubCanvas {
  private readonly canvas: HTMLCanvasElement;
  private readonly ctx: CanvasRenderingContext2D;
  private readonly preloader: FramePreloader;
  private readonly totalFrames: number;
  private readonly resizeObserver: ResizeObserver;

  private cssWidth = 0;
  private cssHeight = 0;
  private currentFrameFloat = 1;
  private lastRenderedKey = "";

  constructor(canvas: HTMLCanvasElement, preloader: FramePreloader, totalFrames: number) {
    this.canvas = canvas;
    const context = canvas.getContext("2d", { alpha: false, desynchronized: true });
    if (!context) throw new Error("2D canvas context unavailable");
    this.ctx = context;
    this.ctx.imageSmoothingEnabled = true;
    this.ctx.imageSmoothingQuality = "high";
    this.preloader = preloader;
    this.totalFrames = totalFrames;

    this.resize();
    this.resizeObserver = new ResizeObserver(() => this.resize());
    if (this.canvas.parentElement) {
      this.resizeObserver.observe(this.canvas.parentElement);
    }
  }

  /**
   * Render at smoothed progress [0..1].
   * Uses sub-frame dual-frame blending ONLY while actively scrubbing (|target - current| > 0.08);
   * once eased into rest (<= 0.08), snaps cleanly to the single exact integer frame for razor-sharp stillness.
   */
  renderAtProgress(smoothedProgress: number, targetProgress = smoothedProgress): number {
    const clampedSmoothed = Math.max(0, Math.min(1, smoothedProgress));
    const clampedTarget = Math.max(0, Math.min(1, targetProgress));
    const targetFrameFloat = 1 + clampedTarget * (this.totalFrames - 1);
    this.currentFrameFloat = 1 + clampedSmoothed * (this.totalFrames - 1);
    this.preloader.setFocusFrame(targetFrameFloat);

    const isActivelyScrubbing = Math.abs(targetFrameFloat - this.currentFrameFloat) > 0.08;
    this.renderFrame(this.currentFrameFloat, isActivelyScrubbing);
    return this.currentFrameFloat;
  }

  forceRedraw(): void {
    this.lastRenderedKey = "";
    this.renderFrame(this.currentFrameFloat, false);
  }

  destroy(): void {
    this.resizeObserver.disconnect();
  }

  private resize(): void {
    const rect = this.canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.cssWidth = rect.width;
    this.cssHeight = rect.height;
    this.canvas.width = Math.round(rect.width * dpr);
    this.canvas.height = Math.round(rect.height * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.ctx.imageSmoothingEnabled = true;
    this.ctx.imageSmoothingQuality = "high";
    this.lastRenderedKey = "";
  }

  private renderFrame(frameFloat: number, allowDualBlend: boolean): void {
    if (this.cssWidth <= 0 || this.cssHeight <= 0) return;

    if (!allowDualBlend) {
      const snappedIdx = Math.max(1, Math.min(this.totalFrames, Math.round(frameFloat)));
      const frame = this.preloader.getNearestAvailableFrame(snappedIdx);
      if (!frame) return;

      const renderKey = `snap:${snappedIdx}:${this.cssWidth}x${this.cssHeight}`;
      if (renderKey === this.lastRenderedKey) return;
      this.lastRenderedKey = renderKey;
      this.drawCover(frame, 1);
      return;
    }

    const baseIdx = Math.max(1, Math.min(this.totalFrames, Math.floor(frameFloat)));
    const nextIdx = Math.min(this.totalFrames, baseIdx + 1);
    const frac = frameFloat - baseIdx;

    const frameA = this.preloader.getNearestAvailableFrame(baseIdx);
    if (!frameA) return;

    const shouldDualBlend = frac > 0.01 && frac < 0.99 && nextIdx !== baseIdx;
    const frameB = shouldDualBlend ? this.preloader.getFrame(nextIdx) : undefined;
    const isSameSource = frameB === frameA;

    const renderKey = `blend:${baseIdx}:${frameB && !isSameSource ? frac.toFixed(3) : "0"}:${this.cssWidth}x${this.cssHeight}`;
    if (renderKey === this.lastRenderedKey) return;
    this.lastRenderedKey = renderKey;

    this.drawCover(frameA, 1);
    if (frameB && !isSameSource) {
      this.drawCover(frameB, frac);
    }
  }

  private drawCover(source: DecodedFrame, alpha: number): void {
    const sw = source instanceof ImageBitmap ? source.width : source.naturalWidth;
    const sh = source instanceof ImageBitmap ? source.height : source.naturalHeight;
    if (!sw || !sh) return;

    const cw = this.cssWidth;
    const ch = this.cssHeight;
    const scale = Math.max(cw / sw, ch / sh);
    const dw = sw * scale;
    const dh = sh * scale;
    const dx = (cw - dw) * 0.5;
    const dy = (ch - dh) * 0.5;

    this.ctx.save();
    this.ctx.globalAlpha = alpha;
    this.ctx.drawImage(source, dx, dy, dw, dh);
    this.ctx.restore();
  }
}
