export interface TriageAnswer {
  category: string;
  confidence: number;
  possibly_urgent: boolean;
  need: string | null;
  place: string | null;
  people_count: number | null;
  contact: string | null;
  reason: string;
}

export interface CallInfo {
  model: string;
  effort: string;
  latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
}

export interface PathStep {
  first: (TriageAnswer & CallInfo) | null;
  safety_net_triggers: string[];
  escalate_reasons: string[];
  escalated: boolean;
  second: (TriageAnswer & CallInfo) | null;
  claude_review: (TriageAnswer & CallInfo) | null;
  final: TriageAnswer & { lane: string; priority: string | null; route: string };
  route: string;
  records: CallInfo[];
}

export interface MessageEventT {
  id: string;
  text: string;
  display_text?: string;
  true_label?: string | null;
  true_priority?: string | null;
  timestamp: string;
}

export interface CardEvent {
  id: string;
  text: string;
  display_text?: string;
  true_label?: string | null;
  true_priority?: string | null;
  timestamp: string;
  lane: string;
  priority: string | null;
  need: string | null;
  place: string | null;
  people_count: number | null;
  contact: string | null;
  reason: string;
  model: string;
  escalated: boolean;
  claude_reviewed: boolean;
  model_error: string | null;
  latency_ms: number;
  group_id: string | null;
  group_count: number;
  path: PathStep;
}

export interface CounterEvent {
  messages_in: number;
  msgs_per_sec: number;
  p50_flag_ms: number;
  p95_flag_ms: number;
  cards: number;
  board_share: number;
  escalation_share: number;
  model_split: { open: number; claude: number; by_model: Record<string, number> };
  est_cost_usd: number;
}

export interface FeedItem {
  id: string;
  text: string;
  display_text?: string;
  true_label?: string | null;
  true_priority?: string | null;
  timestamp: string;
}

export interface ArmMetrics {
  n: number;
  p1_true: number;
  tp: number;
  fn: number;
  p1_recall: number;
  p1_on_board: number;
  p1_on_board_recall: number;
  board: number;
  board_load: number;
  p1_precision: number;
  model_errors: number;
  time_to_flag_ms_median: number;
  time_to_flag_ms_p95: number;
  est_cost_per_1k_usd: number;
  claude_call_share: number;
  reviewer?: { calls: number; cost_usd: number; changed_category: number; p1_fixed: number; p1_lost: number };
}

export interface Benchmark {
  split: string;
  n: number;
  p1_true: number;
  arms: Record<string, ArmMetrics & { [k: string]: unknown }>;
  comparisons: {
    same_subset_600_seed42: { arms: Record<string, ArmMetrics> };
    realtime_claude_50_seed7: {
      latency_ms_median: number;
      latency_ms_p95: number;
      est_cost_per_1k_usd: number;
      est_cost_usd: number;
      n: number;
    };
    arm_a_missed_board_p1: { count: number };
    arm_a_board_p1_specific: {
      count: number;
      total: number;
      cards_specific: number;
      cards_total: number;
      definition: string;
    };
  };
  notes: string[];
}

export interface SpecificStats {
  specific_total: number;
  specific_urgent: number;
  specific_share: number;
  board_total: number;
  board_urgent: number;
  board_share: number;
}

export interface RoutingStage {
  calls: number;
  messages: number;
  by_model: Record<string, number>;
}

export interface Routing {
  source: string;
  messages: number;
  total_calls: number;
  first_pass: RoutingStage;
  escalation: RoutingStage;
  claude_reviewer: RoutingStage & { share_of_calls: number };
  notes: string[];
}

export interface GeneralizationArm {
  n: number;
  p1_true: number;
  tp: number;
  fp: number;
  fn: number;
  p1_recall: number;
  p1_precision: number;
  p1_on_board: number;
  p1_on_board_recall: number;
  board: number;
  board_load: number;
  model_errors: number;
  time_to_flag_ms_median: number;
  time_to_flag_ms_p95: number;
  est_cost_per_1k_usd: number;
  claude_calls: number;
  calls: number;
}

export interface Generalization {
  event: string;
  split: string;
  n: number;
  p1_true: number;
  arms: Record<string, GeneralizationArm & { skipped?: boolean; reason?: string }>;
  notes: string[];
}

export interface SpeedModelResult {
  model: string;
  n: number;
  ok?: number;
  errors?: number;
  latency_ms_median: number;
  latency_ms_p95: number;
  est_cost_per_1k_usd: number;
}

export interface SpeedAgreement {
  both_ok: number;
  category_agree: number;
  category_agree_share?: number;
  p1_urgency_agree: number;
  p1_urgency_agree_share?: number;
}

export interface SpeedRun {
  seed: number;
  n: number;
  results: Record<string, SpeedModelResult>;
  agreement: SpeedAgreement;
}

export interface SpeedSummary {
  n_per_run?: number;
  seeds?: number[];
  runs?: SpeedRun[];
  results?: Record<string, SpeedModelResult>;
  agreement?: SpeedAgreement;
  summary?: {
    runs: number;
    total_samples: number;
    ultrafast: {
      median_latency_ms_runs: number[];
      median_latency_ms_range: [number, number];
      p95_ms_runs: number[];
      p95_ms_range: [number, number];
      est_cost_per_1k_usd_runs: number[];
      est_cost_per_1k_usd_range: [number, number];
    };
    standard: {
      median_latency_ms_runs: number[];
      median_latency_ms_range: [number, number];
      p95_ms_runs: number[];
      p95_ms_range: [number, number];
      est_cost_per_1k_usd_runs: number[];
      est_cost_per_1k_usd_range: [number, number];
    };
    both_ok: number;
    category_agree: number;
    p1_urgency_agree: number;
  };
}

export interface Summary {
  benchmark: Benchmark | null;
  summary_md: string;
  config: Record<string, unknown> | null;
  specific_stats?: SpecificStats | null;
  routing?: Routing | null;
  generalization?: Generalization | null;
  speed?: SpeedSummary | null;
}
