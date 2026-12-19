import type { CardEvent } from "./types";

export const LANES = [
  { id: "urgent_request", title: "Urgent request" },
  { id: "injured", title: "Injured or dead" },
  { id: "missing_found", title: "Missing or found" },
  { id: "needs_human_check", title: "Needs human check" },
] as const;

export function fmtMs(ms: number): string {
  if (!isFinite(ms)) return "-";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

export function fmtUsd(usd: number, digits = 2): string {
  return `$${usd.toFixed(digits)}`;
}

export function fmtPct(share: number): string {
  return `${(share * 100).toFixed(1)}%`;
}

export function isClaude(model: string): boolean {
  return model.startsWith("claude");
}

export function modelLabel(model: string): string {
  if (model === "claude-sonnet-5-5") return "Claude Sonnet 5.5";
  if (model.startsWith("deepseek")) return "DeepSeek V4.1 Flash";
  if (model.startsWith("kimi")) return "Kimi K3.1 Pro";
  if (model.startsWith("glm")) return "GLM 5.3";
  return model;
}

// Display-only cleanup: hide leftover bare "http"/"https" fragments (link
// remains left by URL stripping). The pipeline's clean() and the replay text
// sent to the model are not changed.
export function displayText(text: string): string {
  return text
    .replace(/\bhttps?\b/gi, "")
    .replace(/\s{2,}/g, " ")
    .replace(/\s+([,.;:!?])/g, "$1")
    .trim();
}

const STATE_WORDS = new Set(["kerala", "india", "state", "south", "southern"]);

// A card is "Specific" when the extracted place is more specific than the
// state (present and not made only of state-level words such as Kerala /
// India) AND it has a need, people count or contact.
export function isSpecific(card: {
  place: string | null;
  need: string | null;
  people_count: number | null;
  contact: string | null;
}): boolean {
  const words = (card.place ?? "")
    .toLowerCase()
    .replace(/[^a-z\s]/g, " ")
    .split(/\s+/)
    .filter(Boolean);
  const placeMoreSpecific = words.some((w) => !STATE_WORDS.has(w));
  const hasDetail = !!card.need || card.people_count != null || !!card.contact;
  return placeMoreSpecific && hasDetail;
}

export function fmtClock(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function fieldsOf(card: CardEvent): { label: string; value: string }[] {
  const out: { label: string; value: string }[] = [];
  if (card.need) out.push({ label: "Need", value: card.need });
  if (card.place) out.push({ label: "Place", value: card.place });
  if (card.people_count != null) out.push({ label: "People", value: String(card.people_count) });
  if (card.contact) out.push({ label: "Contact", value: card.contact });
  return out;
}
