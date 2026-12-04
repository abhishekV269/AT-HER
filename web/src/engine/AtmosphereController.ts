import type { AtmospherePalette, BoundMissionChapter } from "../config/missionChapters.ts";

interface RGB {
  r: number;
  g: number;
  b: number;
}

function parseHex(hex: string): RGB {
  const clean = hex.replace("#", "");
  const num = parseInt(clean, 16);
  return {
    r: (num >> 16) & 255,
    g: (num >> 8) & 255,
    b: num & 255,
  };
}

function lerpNum(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

function lerpHex(hexA: string, hexB: string, t: number): string {
  const a = parseHex(hexA);
  const b = parseHex(hexB);
  const r = Math.round(lerpNum(a.r, b.r, t));
  const g = Math.round(lerpNum(a.g, b.g, t));
  const bl = Math.round(lerpNum(a.b, b.b, t));
  return `rgb(${r}, ${g}, ${bl})`;
}

function smootherstep(t: number): number {
  const x = Math.max(0, Math.min(1, t));
  return x * x * x * (10 + x * (-15 + 6 * x));
}

/**
 * Dynamically interpolates edge-glow and HUD accent CSS custom properties continuously
 * as the user scrolls through the 5 atmospheric flight phases.
 */
export class AtmosphereController {
  private readonly rootStyle: CSSStyleDeclaration;
  private readonly chapters: readonly BoundMissionChapter[];
  private lastKey = "";

  constructor(chapters: readonly BoundMissionChapter[]) {
    this.rootStyle = document.documentElement.style;
    this.chapters = chapters;
  }

  update(globalProgress: number): void {
    const p = Math.max(0, Math.min(1, globalProgress));
    const bucket = p.toFixed(3);
    if (bucket === this.lastKey) return;
    this.lastKey = bucket;

    const { a, b, t } = this.resolveBlendPair(p);
    const eased = smootherstep(t);

    this.rootStyle.setProperty("--atmo-bg-top", lerpHex(a.bgTop, b.bgTop, eased));
    this.rootStyle.setProperty("--atmo-bg-bottom", lerpHex(a.bgBottom, b.bgBottom, eased));
    this.rootStyle.setProperty("--atmo-glow-color", lerpHex(a.glowColor, b.glowColor, eased));
    this.rootStyle.setProperty("--atmo-glow-alpha", lerpNum(a.glowAlpha, b.glowAlpha, eased).toFixed(3));
    this.rootStyle.setProperty("--atmo-accent", lerpHex(a.accent, b.accent, eased));
  }

  private resolveBlendPair(p: number): { a: AtmospherePalette; b: AtmospherePalette; t: number } {
    const list = this.chapters;
    if (list.length === 0) {
      throw new Error("No chapters provided to AtmosphereController");
    }

    for (let i = 0; i < list.length; i++) {
      const ch = list[i];
      if (p <= ch.endProgress || i === list.length - 1) {
        const span = Math.max(1e-5, ch.endProgress - ch.startProgress);
        const localT = (p - ch.startProgress) / span;
        if (localT < 0.15 && i > 0) {
          const t = 0.5 + (localT / 0.15) * 0.5;
          return { a: list[i - 1].atmosphere, b: ch.atmosphere, t };
        }
        if (localT > 0.85 && i < list.length - 1) {
          const t = ((localT - 0.85) / 0.15) * 0.5;
          return { a: ch.atmosphere, b: list[i + 1].atmosphere, t };
        }
        return { a: ch.atmosphere, b: ch.atmosphere, t: 0 };
      }
    }
    return { a: list[0].atmosphere, b: list[0].atmosphere, t: 0 };
  }
}
