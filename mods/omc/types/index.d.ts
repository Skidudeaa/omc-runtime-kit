export type OmcHill = {
  id: string;
  completed: number;
  stable_after: number;
  consecutive_losses: number;
  fresh_losses?: number;
  slots: number;
  phase: string;
  champion: { commit: string; entrant: string; epoch: number; score: { eligible: boolean; metrics: Record<string, number> } } | null;
  active: { name: string; model: string; spawn_epoch: number; mechanism?: string; effort?: string }[];
  dead_count: number;
};

export type OmcObservation = {
  id: string;
  outcome: string;
  finding: "supported" | "contradicted" | "inconclusive";
  observed: string;
  receipt: string;
  source: { tree: string; workspace: string };
  runtime: { target?: string; build_id?: string; source_tree?: string; binding: "reported" | "mismatch" | "unknown" };
  source_unchanged: boolean | null;
  status: "running" | "complete" | "interrupted";
  error?: string;
  elapsed_seconds: number;
};

export type OmcView = {
  charter?: string;
  ok: boolean;
  error?: string;
  mission?: { objective: string; outcome: string; evidence: string; constraints: string } | null;
  rows?: { work_id: string; phase: string; worker: string; pending: string; continuity: string; lease: string }[];
  hills?: OmcHill[];
  observations?: OmcObservation[];
  builds?: { provider?: "codex" | "antigravity"; id: string; phase: string; attempt?: number; model: string; effort: string; workspace: string; objective: string;
    tokens: number; result?: { mechanism: string; summary: string } | null; delivery?: string; attention?: string | null;
    checkpoint?: { id: string; state: "due" | "parked" } | null;
    source?: { changed_paths: string[]; implementation_paths: string[]; error?: string; first_source_at?: number | null; last_change_at?: number };
    budget?: { tokens_remaining: number; seconds_remaining: number };
    observations?: OmcObservation[];
  }[];
};

declare module "claude-code" {
  interface PluginState {
    omc: { view: OmcView };
  }
}
