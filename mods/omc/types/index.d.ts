export type OmcView = {
  ok: boolean;
  error?: string;
  mission?: { objective: string; outcome: string; evidence: string; constraints: string } | null;
  rows?: { work_id: string; phase: string; worker: string; pending: string; continuity: string; lease: string }[];
};

declare module "claude-code" {
  interface PluginState {
    omc: { view: OmcView };
  }
}
