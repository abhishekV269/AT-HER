import {
  bindChaptersToManifest,
  type BoundMissionChapter,
  type MissionManifest,
} from "../config/missionChapters.ts";
import { TelemetryPane } from "../components/TelemetryPane.ts";
import { AtmosphereController } from "../engine/AtmosphereController.ts";
import { FramePreloader } from "../engine/FramePreloader.ts";
import { ScrubCanvas } from "../engine/ScrubCanvas.ts";

export interface OrchestratorOptions {
  manifestUrl: string;
  framesBaseUrl: string;
  runwayEl: HTMLElement;
  telemetryEl: HTMLElement;
  canvasEl: HTMLCanvasElement;
  scrollCueEl: HTMLElement;
}

/**
 * Thin composition layer wiring critically-damped scroll inertia, progressive frame loading,
 * sub-frame canvas rendering, atmospheric grading, and floating telemetry HUD in exact lockstep.
 */
export class ScrollyOrchestrator {
  private readonly opts: OrchestratorOptions;
  private chapters: BoundMissionChapter[] = [];
  private totalFrames = 1;
  private targetProgress = 0;
  private smoothedProgress = 0;
  private scrollVelocity = 0;
  private rafId = 0;
  private lastTime = 0;
  private reducedMotion = false;

  private preloader!: FramePreloader;
  private scrubCanvas!: ScrubCanvas;
  private atmosphere!: AtmosphereController;
  private telemetryPane!: TelemetryPane;

  constructor(opts: OrchestratorOptions) {
    this.opts = opts;
    this.reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  async init(): Promise<void> {
    const res = await fetch(this.opts.manifestUrl);
    if (!res.ok) {
      throw new Error(`Failed to fetch manifest (${res.status})`);
    }
    const manifest = (await res.json()) as MissionManifest;
    this.totalFrames = manifest.totalFrames;
    this.chapters = bindChaptersToManifest(manifest);

    this.buildRunway();

    this.preloader = new FramePreloader(this.opts.framesBaseUrl, this.totalFrames);
    this.scrubCanvas = new ScrubCanvas(this.opts.canvasEl, this.preloader, this.totalFrames);
    this.atmosphere = new AtmosphereController(this.chapters);
    this.telemetryPane = new TelemetryPane(this.opts.telemetryEl);

    this.preloader.onProgress(() => {
      this.scrubCanvas.forceRedraw();
    });

    this.preloader.start(this.chapters);

    window.addEventListener("scroll", this.handleScroll, { passive: true });
    window.addEventListener("resize", this.handleResize, { passive: true });

    this.handleScroll();
    this.smoothedProgress = this.targetProgress;
    this.updateVisuals(this.smoothedProgress);

    await this.preloader.waitForFirstChapter();
    this.scrubCanvas.forceRedraw();

    this.lastTime = performance.now();
    this.rafId = requestAnimationFrame(this.loop);
  }

  destroy(): void {
    cancelAnimationFrame(this.rafId);
    window.removeEventListener("scroll", this.handleScroll);
    window.removeEventListener("resize", this.handleResize);
    this.scrubCanvas.destroy();
  }

  private buildRunway(): void {
    // Generous ~10.5px per frame runway for fine micro-scrubbing across 844 frames
    const totalScrollablePx = Math.max(5200, Math.round(this.totalFrames * 10.5));
    const vh = window.innerHeight || 900;
    this.opts.runwayEl.style.height = `${totalScrollablePx + vh}px`;

    this.opts.runwayEl.replaceChildren();
    for (const ch of this.chapters) {
      const startY = ch.startProgress * totalScrollablePx;
      const endY = ch.endProgress * totalScrollablePx;
      const section = document.createElement("section");
      section.className = "runway-chapter";
      section.dataset.chapter = ch.id;
      section.style.height = `${Math.max(120, endY - startY)}px`;
      this.opts.runwayEl.appendChild(section);
    }
  }

  private handleResize = (): void => {
    this.buildRunway();
    this.handleScroll();
  };

  private handleScroll = (): void => {
    const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
    const y = Math.max(0, Math.min(maxScroll, window.scrollY));
    this.targetProgress = y / maxScroll;
    this.opts.scrollCueEl.classList.toggle("is-hidden", y > 40);
  };

  private loop = (now: number): void => {
    const dt = Math.min(0.05, Math.max(0.001, (now - this.lastTime) / 1000));
    this.lastTime = now;

    if (this.reducedMotion) {
      this.smoothedProgress = this.targetProgress;
      this.scrollVelocity = 0;
    } else {
      // Critically-damped spring: silky wheel inertia without overshoot
      const omega = 13.0;
      const x = this.smoothedProgress - this.targetProgress;
      const exp = Math.exp(-omega * dt);
      const temp = (this.scrollVelocity + omega * x) * dt;
      this.scrollVelocity = (this.scrollVelocity - omega * temp) * exp;
      this.smoothedProgress = this.targetProgress + (x + temp) * exp;

      if (Math.abs(this.targetProgress - this.smoothedProgress) < 0.00004 && Math.abs(this.scrollVelocity) < 0.0005) {
        this.smoothedProgress = this.targetProgress;
        this.scrollVelocity = 0;
      }
    }

    this.updateVisuals(this.smoothedProgress);
    this.rafId = requestAnimationFrame(this.loop);
  };

  private updateVisuals(progress: number): void {
    this.scrubCanvas.renderAtProgress(progress, this.targetProgress);
    const activeChapter = this.resolveActiveChapter(progress);
    this.atmosphere.update(progress);
    this.telemetryPane.update(progress, activeChapter);
  }

  private resolveActiveChapter(progress: number): BoundMissionChapter {
    for (let i = this.chapters.length - 1; i >= 0; i--) {
      if (progress >= this.chapters[i].startProgress - 0.002) {
        return this.chapters[i];
      }
    }
    return this.chapters[0];
  }
}
