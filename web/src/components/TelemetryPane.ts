import {
  interpolateTelemetry,
  type BoundMissionChapter,
  type ChapterId,
} from "../config/missionChapters.ts";

function formatTPlus(seconds: number): string {
  const rounded = Math.round(seconds);
  const sign = rounded < 0 ? "-" : "+";
  const abs = Math.abs(rounded);
  const mins = String(Math.floor(abs / 60)).padStart(2, "0");
  const secs = String(abs % 60).padStart(2, "0");
  return `T${sign}${mins}:${secs}`;
}

function formatAltitude(km: number): string {
  if (km < 1.0) {
    return `${Math.round(km * 1000).toLocaleString()} m`;
  }
  return `${km.toFixed(1)} km`;
}

/**
 * Floating cinema subtitle HUD:
 * T+MM:SS, bold Scene Title, 1-2 line subtitle, 3 stacked telemetry bullets,
 * and 3 frame-synced cause-and-effect Key Physics bullets.
 */
export class TelemetryPane {
  private readonly root: HTMLElement;
  private readonly reducedMotion: boolean;

  private tPlusEl!: HTMLElement;
  private titleEl!: HTMLElement;
  private narrativeEl!: HTMLElement;
  private altEl!: HTMLElement;
  private velEl!: HTMLElement;
  private accelEl!: HTMLElement;
  private bulletsEl!: HTMLUListElement;
  private bulletEls: HTMLLIElement[] = [];

  private activeChapterId: ChapterId | null = null;

  constructor(root: HTMLElement) {
    this.root = root;
    this.reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.buildDom();
  }

  update(globalProgress: number, activeChapter: BoundMissionChapter): void {
    if (this.activeChapterId !== activeChapter.id) {
      this.activeChapterId = activeChapter.id;
      this.titleEl.textContent = activeChapter.title;
      this.narrativeEl.textContent = activeChapter.narrative;

      this.bulletEls = activeChapter.physicsBeats.map((beat) => {
        const li = document.createElement("li");
        li.className = "physics-bullet";

        const dot = document.createElement("span");
        dot.className = "bullet-dot";
        dot.setAttribute("aria-hidden", "true");
        dot.textContent = "•";

        const copy = document.createElement("span");
        copy.textContent = beat.text;

        li.append(dot, copy);
        return li;
      });
      this.bulletsEl.replaceChildren(...this.bulletEls);
    }

    const telem = interpolateTelemetry(activeChapter, globalProgress);
    this.tPlusEl.textContent = formatTPlus(telem.tPlusSec);
    this.altEl.textContent = formatAltitude(telem.altitudeKm);
    this.velEl.textContent = `${Math.round(telem.velocityKmh).toLocaleString()} km/h · M ${telem.mach.toFixed(1)}`;
    this.accelEl.textContent = `${telem.accelG.toFixed(2)} g`;

    const span = Math.max(1e-5, activeChapter.endProgress - activeChapter.startProgress);
    const localT = Math.max(0, Math.min(1, (globalProgress - activeChapter.startProgress) / span));

    activeChapter.physicsBeats.forEach((beat, idx) => {
      const el = this.bulletEls[idx];
      if (!el) return;
      if (this.reducedMotion || beat.revealAt <= 0.01) {
        el.style.opacity = "1";
        el.style.transform = "translateY(0)";
        return;
      }
      const fadeStart = beat.revealAt - 0.06;
      const fadeEnd = beat.revealAt + 0.08;
      const t = Math.max(0, Math.min(1, (localT - fadeStart) / Math.max(1e-4, fadeEnd - fadeStart)));
      // Keep upcoming bullets faintly anchored (0.24) -> crisp full contrast (1.0) as the action hits
      const opacity = 0.24 + 0.76 * t;
      const shiftY = (1 - t) * 4;
      el.style.opacity = opacity.toFixed(3);
      el.style.transform = `translateY(${shiftY.toFixed(1)}px)`;
    });
  }

  private buildDom(): void {
    this.root.innerHTML = `
      <header class="pane-header">
        <span class="t-plus" data-ref="tplus">T-00:18</span>
        <h1 class="phase-title" data-ref="title"></h1>
        <p class="phase-narrative" data-ref="narrative"></p>
      </header>

      <ul class="telemetry-list" aria-label="Live Telemetry">
        <li class="telemetry-row">
          <span class="bullet-dot" aria-hidden="true">•</span>
          <span class="telemetry-label">Altitude</span>
          <span class="telemetry-value" data-ref="alt">0 m</span>
        </li>
        <li class="telemetry-row">
          <span class="bullet-dot" aria-hidden="true">•</span>
          <span class="telemetry-label">Velocity / Mach</span>
          <span class="telemetry-value" data-ref="vel">0 km/h · M 0.0</span>
        </li>
        <li class="telemetry-row">
          <span class="bullet-dot" aria-hidden="true">•</span>
          <span class="telemetry-label">Axial Load</span>
          <span class="telemetry-value" data-ref="accel">1.00 g</span>
        </li>
      </ul>

      <section class="physics-section" aria-label="Key Physics">
        <span class="physics-kicker">KEY PHYSICS</span>
        <ul class="physics-bullets" data-ref="bullets"></ul>
      </section>
    `;

    this.tPlusEl = this.q('[data-ref="tplus"]');
    this.titleEl = this.q('[data-ref="title"]');
    this.narrativeEl = this.q('[data-ref="narrative"]');
    this.altEl = this.q('[data-ref="alt"]');
    this.velEl = this.q('[data-ref="vel"]');
    this.accelEl = this.q('[data-ref="accel"]');
    this.bulletsEl = this.q('[data-ref="bullets"]') as HTMLUListElement;
  }

  private q(selector: string): HTMLElement {
    const el = this.root.querySelector(selector);
    if (!el) throw new Error(`Missing TelemetryPane element ${selector}`);
    return el as HTMLElement;
  }
}
