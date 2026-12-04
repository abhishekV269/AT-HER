export type ChapterId = "pad" | "ignition" | "ascent" | "separation" | "catch";

export interface ManifestChapterRange {
  startFrame: number;
  endFrame: number;
  frameCount: number;
  startProgress: number;
  endProgress: number;
}

export interface MissionManifest {
  totalFrames: number;
  fps: number;
  durationSeconds: number;
  width: number;
  height: number;
  framePattern: string;
  chapters: Record<ChapterId, ManifestChapterRange>;
}

export interface AtmospherePalette {
  bgTop: string;
  bgBottom: string;
  glowColor: string;
  glowAlpha: number;
  accent: string;
}

export interface TelemetryPoint {
  tPlusSec: number;
  altitudeKm: number;
  velocityKmh: number;
  mach: number;
  accelG: number;
}

export interface PhysicsBeat {
  /** Local chapter progress [0..1] when this cause-and-effect action unfolds on screen. */
  revealAt: number;
  text: string;
}

export interface MissionChapterConfig {
  id: ChapterId;
  title: string;
  narrative: string;
  atmosphere: AtmospherePalette;
  telemetryStart: TelemetryPoint;
  telemetryEnd: TelemetryPoint;
  physicsBeats: readonly PhysicsBeat[];
}

export interface BoundMissionChapter extends MissionChapterConfig {
  startFrame: number;
  endFrame: number;
  frameCount: number;
  startProgress: number;
  endProgress: number;
}

export const MISSION_CHAPTERS: readonly MissionChapterConfig[] = [
  {
    id: "pad",
    title: "Cryogenic Readiness",
    narrative:
      "The 121-meter Super Heavy stack stands clamped on Stage Zero as subcooled propellants top off.",
    atmosphere: {
      bgTop: "#060A12",
      bgBottom: "#101A28",
      glowColor: "#5CC8FF",
      glowAlpha: 0.24,
      accent: "#7EC8E3",
    },
    telemetryStart: {
      tPlusSec: -18,
      altitudeKm: 0.0,
      velocityKmh: 0,
      mach: 0.0,
      accelG: 1.0,
    },
    telemetryEnd: {
      tPlusSec: -3,
      altitudeKm: 0.0,
      velocityKmh: 0,
      mach: 0.0,
      accelG: 1.0,
    },
    physicsBeats: [
      {
        revealAt: 0.0,
        text: "Subcooled LOX (~90 K) and methane (~111 K) raise propellant density ~9%, packing higher impulse into the same tank volume.",
      },
      {
        revealAt: 0.34,
        text: "Twenty orbital-mount clamps anchor ~5,000 t against coastal winds until chamber pressure and arm clearance verify.",
      },
      {
        revealAt: 0.68,
        text: "Cryogenic bleed-off vents boil-off vapor through Raptor manifolds to prevent pump cavitation at spin-up.",
      },
    ],
  },
  {
    id: "ignition",
    title: "33-Raptor Ignition",
    narrative:
      "Staggered staged combustion drives ~73 MN of thrust over the water-cooled steel flame deflector.",
    atmosphere: {
      bgTop: "#090605",
      bgBottom: "#241108",
      glowColor: "#FF6B1A",
      glowAlpha: 0.42,
      accent: "#FFA834",
    },
    telemetryStart: {
      tPlusSec: -2,
      altitudeKm: 0.0,
      velocityKmh: 0,
      mach: 0.0,
      accelG: 1.0,
    },
    telemetryEnd: {
      tPlusSec: 12,
      altitudeKm: 0.28,
      velocityKmh: 210,
      mach: 0.17,
      accelG: 1.48,
    },
    physicsBeats: [
      {
        revealAt: 0.0,
        text: "Staggered millisecond ignition prevents simultaneous acoustic overpressure waves from damaging the mount.",
      },
      {
        revealAt: 0.34,
        text: "High-pressure deluge water flashes to steam beneath the pad, absorbing >200 dB shock energy away from the aft skirt.",
      },
      {
        revealAt: 0.68,
        text: "Thrust climbs past 1.5 g weight while 13 center Raptors gimbal hydraulically to hold vertical tower clearance.",
      },
    ],
  },
  {
    id: "ascent",
    title: "Max-Q & Gravity Turn",
    narrative:
      "Accelerating past Mach 1 through peak aerodynamic load, the stack pitches smoothly downrange.",
    atmosphere: {
      bgTop: "#040814",
      bgBottom: "#0D1B38",
      glowColor: "#3B82F6",
      glowAlpha: 0.32,
      accent: "#60A5FA",
    },
    telemetryStart: {
      tPlusSec: 13,
      altitudeKm: 0.35,
      velocityKmh: 240,
      mach: 0.2,
      accelG: 1.52,
    },
    telemetryEnd: {
      tPlusSec: 162,
      altitudeKm: 68.0,
      velocityKmh: 5450,
      mach: 4.9,
      accelG: 3.15,
    },
    physicsBeats: [
      {
        revealAt: 0.0,
        text: "Burning propellant at ~19 t/s lightens the booster rapidly, compounding net acceleration upward.",
      },
      {
        revealAt: 0.30,
        text: "Dynamic pressure q = ½ρv² peaks near 13 km before air thins, prompting brief throttling to shield the airframe.",
      },
      {
        revealAt: 0.62,
        text: "A smooth gravity turn trades vertical climb for horizontal orbital velocity while keeping angle of attack near zero.",
      },
    ],
  },
  {
    id: "separation",
    title: "Hot-Stage & Reentry",
    narrative:
      "Ship fires off the vented interstage as Super Heavy flips and rides hypersonic plasma back home.",
    atmosphere: {
      bgTop: "#030409",
      bgBottom: "#160B1D",
      glowColor: "#FF4A2A",
      glowAlpha: 0.34,
      accent: "#FF7252",
    },
    telemetryStart: {
      tPlusSec: 163,
      altitudeKm: 70.0,
      velocityKmh: 5600,
      mach: 5.1,
      accelG: 0.85,
    },
    telemetryEnd: {
      tPlusSec: 405,
      altitudeKm: 0.42,
      velocityKmh: 380,
      mach: 0.31,
      accelG: 2.85,
    },
    physicsBeats: [
      {
        revealAt: 0.0,
        text: "Hot-staging keeps positive ullage acceleration, keeping cryogenic liquids settled over engine inlets at separation.",
      },
      {
        revealAt: 0.32,
        text: "Four forged titanium grid fins steer Mach 4+ reentry while retro-plumes cushion peak stagnation heating.",
      },
      {
        revealAt: 0.72,
        text: "Inner Raptor relight vectors the 71 m booster laterally onto the Starbase catch-tower glide slope.",
      },
    ],
  },
  {
    id: "catch",
    title: "Hoverslam & Catch",
    narrative:
      "Throttling down on final gimbal, the booster threads into the closing Mechazilla chopsticks.",
    atmosphere: {
      bgTop: "#07090E",
      bgBottom: "#191614",
      glowColor: "#E59A4B",
      glowAlpha: 0.32,
      accent: "#E59A4B",
    },
    telemetryStart: {
      tPlusSec: 406,
      altitudeKm: 0.38,
      velocityKmh: 290,
      mach: 0.24,
      accelG: 2.35,
    },
    telemetryEnd: {
      tPlusSec: 420,
      altitudeKm: 0.11,
      velocityKmh: 0,
      mach: 0.0,
      accelG: 1.0,
    },
    physicsBeats: [
      {
        revealAt: 0.0,
        text: "Because dry booster thrust exceeds weight, a precision hoverslam times zero vertical speed to arm elevation.",
      },
      {
        revealAt: 0.34,
        text: "Tower arms clamp onto reinforced lift pins, absorbing residual drift across compliant damping rails.",
      },
      {
        revealAt: 0.68,
        text: "Offloading landing legs onto Stage Zero saves metric tons of dry mass—boosting reusable orbital payload.",
      },
    ],
  },
];

export function bindChaptersToManifest(manifest: MissionManifest): BoundMissionChapter[] {
  return MISSION_CHAPTERS.map((cfg) => {
    const range = manifest.chapters[cfg.id];
    if (!range) {
      throw new Error(`Manifest missing chapter "${cfg.id}"`);
    }
    return {
      ...cfg,
      startFrame: range.startFrame,
      endFrame: range.endFrame,
      frameCount: range.frameCount,
      startProgress: range.startProgress,
      endProgress: range.endProgress,
    };
  });
}

export function interpolateTelemetry(
  chapter: BoundMissionChapter,
  globalProgress: number
): TelemetryPoint {
  const span = Math.max(1e-5, chapter.endProgress - chapter.startProgress);
  const localT = Math.max(0, Math.min(1, (globalProgress - chapter.startProgress) / span));
  const lerp = (a: number, b: number) => a + (b - a) * localT;

  const { telemetryStart: a, telemetryEnd: b } = chapter;
  return {
    tPlusSec: lerp(a.tPlusSec, b.tPlusSec),
    altitudeKm: lerp(a.altitudeKm, b.altitudeKm),
    velocityKmh: lerp(a.velocityKmh, b.velocityKmh),
    mach: lerp(a.mach, b.mach),
    accelG: lerp(a.accelG, b.accelG),
  };
}
