import type { CardEvent } from "../types";
import {
  P1_CATEGORIES,
  displayText,
  fieldsOf,
  fmtMs,
  isClaude,
  isSpecific,
  modelLabel,
  plainLabel,
} from "../format";

interface Props {
  card: CardEvent;
  decision?: "confirmed" | "dismissed";
  showLabel?: boolean;
  onDecide: (id: string, decision: "confirmed" | "dismissed" | null) => void;
  onOpen: (card: CardEvent) => void;
}

type LabelAgreement = "urgent_agree" | "category_mismatch" | "missed_urgent" | "not_urgent";

// Agreement is judged on urgency (P1 vs not P1), not on the exact category:
// - teal "urgent ✓" when both the human label and the pipeline are P1 and the
//   categories match;
// - outlined grey when the human label is not urgent (amber is the urgent colour);
// - neutral grey when the human says urgent but the pipeline disagrees
//   (a different P1 category, or a non-P1 answer).
function labelAgreement(card: CardEvent): LabelAgreement | null {
  const trueLabel = card.true_label ?? null;
  if (!trueLabel) return null;
  const humanP1 = card.true_priority ? card.true_priority === "P1" : P1_CATEGORIES.has(trueLabel);
  const predCategory = card.path.final.category;
  const predP1 = P1_CATEGORIES.has(predCategory);
  if (!humanP1) return "not_urgent";
  if (predP1 && predCategory === trueLabel) return "urgent_agree";
  if (predP1) return "category_mismatch";
  return "missed_urgent";
}

function labelChipText(card: CardEvent, agreement: LabelAgreement): string {
  const human = plainLabel(card.true_label ?? "");
  const pred = plainLabel(card.path.final.category);
  switch (agreement) {
    case "urgent_agree":
      return `Human label: ${human} · urgent ✓`;
    case "not_urgent":
      return `Human label: ${human} · not urgent`;
    case "category_mismatch":
      return `Human label: ${human} · urgent ✓ (pipeline: ${pred})`;
    case "missed_urgent":
      return `Human label: ${human} · urgent (pipeline: not urgent, ${pred})`;
  }
}

export default function CardView({ card, decision, showLabel, onDecide, onOpen }: Props) {
  const urgent = card.lane === "urgent_request";
  const fields = fieldsOf(card);
  const claude = isClaude(card.model);
  const text = displayText(card.display_text ?? card.text);
  const agreement = labelAgreement(card);
  const chipClass =
    agreement === "urgent_agree"
      ? "border-teal-200 bg-teal-50 text-teal-800"
      : agreement === "not_urgent"
        ? "border-stone-400 bg-white text-stone-700"
        : "border-stone-300 bg-stone-100 text-stone-700";
  return (
    <article
      data-card-id={card.id}
      data-lane={card.lane}
      data-specific={isSpecific(card) ? "true" : "false"}
      onClick={() => onOpen(card)}
      className={[
        "cursor-pointer rounded-lg border border-stone-200 bg-white p-3 shadow-sm transition-colors hover:border-stone-400",
        urgent ? "border-l-[3px] border-l-amber-600" : "",
        decision === "dismissed" ? "opacity-50" : "",
      ].join(" ")}
    >
      <p
        className="line-clamp-4 text-[14px] leading-snug text-stone-800"
        title={text.length > 140 ? text : undefined}
      >
        {text}
      </p>

      {fields.length > 0 && (
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-[13px]">
          {fields.map((f) => (
            <div key={f.label} className="contents">
              <dt className="text-stone-500">{f.label}</dt>
              <dd className="break-words text-stone-800">{f.value}</dd>
            </div>
          ))}
        </dl>
      )}

      <p className="mt-2 text-[13px] leading-snug text-stone-500">{card.reason}</p>

      {showLabel && agreement && (
        <div
          data-human-label
          data-agreement={agreement}
          className={[
            "mt-2 rounded border px-1.5 py-0.5 text-[12px] leading-snug font-medium break-words",
            chipClass,
          ].join(" ")}
        >
          {labelChipText(card, agreement)}
        </div>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[12px]">
        <span
          title={card.model}
          className={[
            "rounded border px-1.5 py-0.5 font-medium",
            claude
              ? "border-violet-200 bg-violet-50 text-violet-800"
              : "border-teal-200 bg-teal-50 text-teal-800",
          ].join(" ")}
        >
          {modelLabel(card.model)}
        </span>
        {card.escalated && (
          <span className="rounded border border-stone-300 bg-stone-100 px-1.5 py-0.5 text-stone-700">
            Escalated
          </span>
        )}
        {card.claude_reviewed && (
          <span className="rounded border border-violet-200 bg-violet-50 px-1.5 py-0.5 text-violet-800">
            Claude reviewed
          </span>
        )}
        {card.model_error && (
          <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-amber-900">
            Model error
          </span>
        )}
        {card.group_count > 1 && (
          <span className="rounded border border-stone-300 bg-stone-100 px-1.5 py-0.5 text-stone-700">
            {card.group_count} similar
          </span>
        )}
        <span
          className="rounded border border-stone-200 bg-stone-50 px-1.5 py-0.5 text-stone-600"
          title="Time from arrival to flag"
        >
          {fmtMs(card.latency_ms)} to flag
        </span>
      </div>

      <div className="mt-2.5 flex items-center justify-end gap-2 border-t border-stone-100 pt-2">
        {decision === "confirmed" ? (
          <span className="rounded bg-stone-800 px-2 py-0.5 text-[12px] font-medium text-white">
            Confirmed
          </span>
        ) : decision === "dismissed" ? (
          <button
            onClick={(e) => {
              e.stopPropagation();
              onDecide(card.id, null);
            }}
            className="rounded border border-stone-300 px-2 py-0.5 text-[12px] text-stone-600 hover:bg-stone-100"
          >
            Undo dismiss
          </button>
        ) : (
          <div className="flex gap-1.5">
            <button
              onClick={(e) => {
                e.stopPropagation();
                onDecide(card.id, "confirmed");
              }}
              className="rounded border border-stone-300 bg-white px-2 py-0.5 text-[12px] font-medium text-stone-800 hover:bg-stone-100"
            >
              Confirm
            </button>
            <button
              onClick={(e) => {
                e.stopPropagation();
                onDecide(card.id, "dismissed");
              }}
              className="rounded border border-stone-300 bg-white px-2 py-0.5 text-[12px] text-stone-600 hover:bg-stone-100"
            >
              Dismiss
            </button>
          </div>
        )}
      </div>
    </article>
  );
}
