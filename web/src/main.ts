import "./styles/main.css";
import { ScrollyOrchestrator } from "./app/ScrollyOrchestrator.ts";

function getEl<T extends HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`Missing required root element #${id}`);
  return el as T;
}

const orchestrator = new ScrollyOrchestrator({
  manifestUrl: "./sequence/manifest.json",
  framesBaseUrl: "./sequence/scrolly_frames_webp",
  runwayEl: getEl("scroll-runway"),
  telemetryEl: getEl("telemetry-pane"),
  canvasEl: getEl<HTMLCanvasElement>("scrub-canvas"),
  scrollCueEl: getEl("scroll-cue"),
});

orchestrator.init().catch((err: unknown) => {
  console.error("Failed to initialize scrollytelling sequence:", err);
});
