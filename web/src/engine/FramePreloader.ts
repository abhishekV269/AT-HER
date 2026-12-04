import type { BoundMissionChapter } from "../config/missionChapters.ts";

export type DecodedFrame = ImageBitmap | HTMLImageElement;

export interface PreloaderProgress {
  loadedCount: number;
  totalFrames: number;
  firstChapterReady: boolean;
}

function frameUrl(basePath: string, frameNumber: number): string {
  const padded = String(frameNumber).padStart(4, "0");
  return `${basePath}/frame_${padded}.webp`;
}

/**
 * Two-tier progressive 2560x1440 WebP loader & LRU memory manager:
 * 1) Streams compressed WebP blobs into memory (~350 KB each) with Chapter 1 first.
 * 2) Maintains a bounded LRU cache of decoded GPU ImageBitmaps (max ~110 frames, ~1.6 GB)
 *    with Chapter 1 entry frames pinned + a sliding +-45-frame active scrub window,
 *    calling `ImageBitmap.close()` on distant frames to prevent 2K tab OOM.
 */
export class FramePreloader {
  private readonly basePath: string;
  private readonly totalFrames: number;
  private readonly maxDecoded: number;
  private readonly maxConcurrency: number;

  private readonly blobCache = new Map<number, Blob>();
  private readonly decodedCache = new Map<number, DecodedFrame>();
  private readonly lruOrder: number[] = [];
  private readonly fetchQueued = new Set<number>();
  private readonly fetchInFlight = new Set<number>();
  private readonly fetchQueue: number[] = [];
  private readonly decodingInFlight = new Set<number>();

  private focusFrame = 1;
  private firstChapterEnd = 1;
  private pinnedLimit = 24;
  private firstChapterNotified = false;
  private listeners: Array<(p: PreloaderProgress) => void> = [];
  private firstReadyResolvers: Array<() => void> = [];

  constructor(basePath: string, totalFrames: number, maxConcurrency = 6, maxDecoded = 110) {
    this.basePath = basePath.replace(/\/$/, "");
    this.totalFrames = totalFrames;
    this.maxConcurrency = maxConcurrency;
    this.maxDecoded = maxDecoded;
  }

  onProgress(cb: (p: PreloaderProgress) => void): () => void {
    this.listeners.push(cb);
    return () => {
      this.listeners = this.listeners.filter((fn) => fn !== cb);
    };
  }

  waitForFirstChapter(): Promise<void> {
    if (this.firstChapterNotified) return Promise.resolve();
    return new Promise((resolve) => this.firstReadyResolvers.push(resolve));
  }

  start(chapters: readonly BoundMissionChapter[]): void {
    const first = chapters[0];
    this.firstChapterEnd = first ? first.endFrame : Math.min(80, this.totalFrames);
    this.pinnedLimit = Math.min(24, this.firstChapterEnd);

    for (let f = 1; f <= this.firstChapterEnd; f++) {
      this.enqueueFetch(f);
    }
    for (let f = this.firstChapterEnd + 1; f <= this.totalFrames; f++) {
      this.enqueueFetch(f);
    }
    this.pumpFetch();
  }

  /** Boost fetch & decode priority for the active +-40-frame window around `frame`. */
  setFocusFrame(frame: number): void {
    const nextFocus = Math.max(1, Math.min(this.totalFrames, Math.round(frame)));
    if (nextFocus === this.focusFrame) return;
    this.focusFrame = nextFocus;

    if (this.fetchQueue.length > 1) {
      const hi: number[] = [];
      const rest: number[] = [];
      for (const f of this.fetchQueue) {
        if (Math.abs(f - this.focusFrame) <= 40) {
          hi.push(f);
        } else {
          rest.push(f);
        }
      }
      if (hi.length > 0) {
        hi.sort((a, b) => Math.abs(a - this.focusFrame) - Math.abs(b - this.focusFrame));
        this.fetchQueue.length = 0;
        this.fetchQueue.push(...hi, ...rest);
        this.pumpFetch();
      }
    }

    // Proactively decode nearby cached blobs into the sliding window
    const lo = Math.max(1, this.focusFrame - 28);
    const hi = Math.min(this.totalFrames, this.focusFrame + 36);
    for (let offset = 0; offset <= 36; offset++) {
      const candidates = offset === 0 ? [this.focusFrame] : [this.focusFrame + offset, this.focusFrame - offset];
      for (const f of candidates) {
        if (f >= lo && f <= hi && !this.decodedCache.has(f) && this.blobCache.has(f)) {
          void this.decodeFromBlob(f);
        }
      }
    }
  }

  getFrame(frame: number): DecodedFrame | undefined {
    const hit = this.decodedCache.get(frame);
    if (hit) {
      this.touchLru(frame);
      return hit;
    }
    if (this.blobCache.has(frame)) {
      void this.decodeFromBlob(frame);
    }
    return undefined;
  }

  /** Returns the nearest already-decoded frame so scrubbing never flashes blank. */
  getNearestAvailableFrame(targetFrame: number): DecodedFrame | undefined {
    const exact = this.getFrame(targetFrame);
    if (exact) return exact;
    for (let offset = 1; offset < this.totalFrames; offset++) {
      const prev = targetFrame - offset;
      if (prev >= 1 && this.decodedCache.has(prev)) {
        this.touchLru(prev);
        return this.decodedCache.get(prev);
      }
      const next = targetFrame + offset;
      if (next <= this.totalFrames && this.decodedCache.has(next)) {
        this.touchLru(next);
        return this.decodedCache.get(next);
      }
    }
    return undefined;
  }

  private enqueueFetch(frame: number): void {
    if (this.blobCache.has(frame) || this.fetchQueued.has(frame) || this.fetchInFlight.has(frame)) return;
    this.fetchQueued.add(frame);
    this.fetchQueue.push(frame);
  }

  private pumpFetch(): void {
    while (this.fetchInFlight.size < this.maxConcurrency && this.fetchQueue.length > 0) {
      const next = this.fetchQueue.shift()!;
      this.fetchQueued.delete(next);
      this.fetchInFlight.add(next);
      void this.fetchFrame(next);
    }
  }

  private async fetchFrame(frame: number): Promise<void> {
    try {
      const url = frameUrl(this.basePath, frame);
      const res = await fetch(url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      this.blobCache.set(frame, blob);

      // Decode immediately if pinned (Chapter 1) or within active +-40 window
      if (frame <= this.pinnedLimit || Math.abs(frame - this.focusFrame) <= 40) {
        await this.decodeFromBlob(frame);
      }
      this.checkFirstChapter();
      this.emitProgress();
    } catch {
      // Non-fatal: nearest-frame fallback covers transient errors
    } finally {
      this.fetchInFlight.delete(frame);
      this.pumpFetch();
    }
  }

  private async decodeFromBlob(frame: number): Promise<void> {
    if (this.decodedCache.has(frame) || this.decodingInFlight.has(frame)) return;
    const blob = this.blobCache.get(frame);
    if (!blob) return;

    this.decodingInFlight.add(frame);
    try {
      let decoded: DecodedFrame;
      if (typeof createImageBitmap === "function") {
        decoded = await createImageBitmap(blob);
      } else {
        const objUrl = URL.createObjectURL(blob);
        decoded = await new Promise<HTMLImageElement>((resolve, reject) => {
          const img = new Image();
          img.decoding = "async";
          img.onload = () => {
            URL.revokeObjectURL(objUrl);
            resolve(img);
          };
          img.onerror = (e) => {
            URL.revokeObjectURL(objUrl);
            reject(e);
          };
          img.src = objUrl;
        });
      }
      this.decodedCache.set(frame, decoded);
      this.touchLru(frame);
      this.evictIfNeeded();
      this.emitProgress();
    } catch {
      // Ignore transient decode errors
    } finally {
      this.decodingInFlight.delete(frame);
    }
  }

  private touchLru(frame: number): void {
    const idx = this.lruOrder.indexOf(frame);
    if (idx !== -1) this.lruOrder.splice(idx, 1);
    this.lruOrder.push(frame);
  }

  private evictIfNeeded(): void {
    while (this.decodedCache.size > this.maxDecoded && this.lruOrder.length > 0) {
      let evicted = false;
      for (let i = 0; i < this.lruOrder.length; i++) {
        const candidate = this.lruOrder[i];
        const isPinned = candidate <= this.pinnedLimit;
        const inActiveWindow = Math.abs(candidate - this.focusFrame) <= 35;
        if (!isPinned && !inActiveWindow) {
          this.lruOrder.splice(i, 1);
          const bmp = this.decodedCache.get(candidate);
          if (bmp && "close" in bmp && typeof bmp.close === "function") {
            bmp.close();
          }
          this.decodedCache.delete(candidate);
          evicted = true;
          break;
        }
      }
      if (!evicted) break;
    }
  }

  private checkFirstChapter(): void {
    if (this.firstChapterNotified) return;
    const threshold = Math.min(this.pinnedLimit, 20);
    let readyCount = 0;
    for (let f = 1; f <= this.pinnedLimit; f++) {
      if (this.decodedCache.has(f)) readyCount++;
    }
    if (this.decodedCache.has(1) && readyCount >= threshold) {
      this.firstChapterNotified = true;
      for (const resolve of this.firstReadyResolvers) resolve();
      this.firstReadyResolvers.length = 0;
    }
  }

  private emitProgress(): void {
    const payload: PreloaderProgress = {
      loadedCount: this.blobCache.size,
      totalFrames: this.totalFrames,
      firstChapterReady: this.firstChapterNotified,
    };
    for (const cb of this.listeners) cb(payload);
  }
}
