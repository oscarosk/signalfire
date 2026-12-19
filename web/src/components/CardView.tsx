import type { CardEvent } from "../types";
import { displayText, fieldsOf, fmtMs, isClaude, isSpecific, modelLabel } from "../format";

interface Props {
  card: CardEvent;
  decision?: "confirmed" | "dismissed";
  showLabel?: boolean;
  onDecide: (id: string, decision: "confirmed" | "dismissed" | null) => void;
  onOpen: (card: CardEvent) => void;
}

export default function CardView({ card, decision, showLabel, onDecide, onOpen }: Props) {
  const urgent = card.lane === "urgent_request";
  const fields = fieldsOf(card);
  const claude = isClaude(card.model);
  const text = displayText(card.display_text ?? card.text);
  const trueLabel = card.true_label ?? null;
  const agrees = trueLabel !== null && card.path.final.category === trueLabel;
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

      {showLabel && trueLabel && (
        <div
          data-human-label
          className={[
            "mt-2 rounded border px-1.5 py-0.5 text-[12px] leading-snug font-medium break-words",
            agrees
              ? "border-teal-200 bg-teal-50 text-teal-800"
              : "border-amber-300 bg-amber-50 text-amber-900",
          ].join(" ")}
        >
          Human label: {trueLabel} · {agrees ? "agrees" : "disagrees"}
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
