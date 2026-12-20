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

export const P1_CATEGORIES = new Set([
  "requests_or_urgent_needs",
  "missing_or_found_people",
  "injured_or_dead_people",
]);

const PLAIN_LABELS: Record<string, string> = {
  requests_or_urgent_needs: "urgent request",
  injured_or_dead_people: "injured or dead",
  missing_or_found_people: "missing or found",
  displaced_people_and_evacuations: "displaced people and evacuations",
  infrastructure_and_utility_damage: "infrastructure and utility damage",
  rescue_volunteering_or_donation_effort: "rescue, volunteering or donation effort",
  caution_and_advice: "caution and advice",
  other_relevant_information: "other relevant information",
  sympathy_and_support: "sympathy and support",
  not_humanitarian: "not humanitarian",
  dont_know_cant_judge: "can't judge",
};

export function plainLabel(category: string): string {
  return PLAIN_LABELS[category] ?? category.replace(/_/g, " ");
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

// Detail-panel timestamp: date and time in IST (UTC+5:30, the Kerala local
// time of the August 2018 replay), e.g. "18 Aug 2018, 14:56 IST".
export function fmtDateTimeIST(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(d);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("day")} ${get("month")} ${get("year")}, ${get("hour")}:${get("minute")} IST`;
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
