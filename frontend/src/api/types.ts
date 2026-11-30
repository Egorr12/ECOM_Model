export type Role = "viewer" | "planner" | "admin";
export type Row = Record<string, unknown>;

export interface Me {
  id: number;
  login: string;
  name: string | null;
  role: Role;
}

export interface TableResponse {
  snapshot_id: number;
  total_rows: number;
  offset: number;
  limit: number;
  group_by: string[];
  totals: Row;
  groups: Row[];
  rows: Row[];
}

export interface Snapshot {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: "running" | "ok" | "partial" | "failed";
  trigger: string;
  error_text: string | null;
  warnings: string[];
}

export interface SourceLoad {
  source_code: string;
  title: string;
  status: "ok" | "no_data" | "stale" | "error";
  rows: number;
  qty_sum: number;
  source_ts: string | null;
  file_name: string | null;
  error_text: string | null;
  duration_ms: number;
  copied_from_snapshot_id: number | null;
}

export interface Check {
  code: string;
  severity: "error" | "warning" | "info";
  title: string;
  message: string;
  count: number;
  details: string[];
  blocks: string[];
  source_code: string | null;
}

export interface Control {
  snapshot_id: number;
  light: "green" | "yellow" | "red";
  blocked: string[];
  overrides: { block: string; comment: string; created_by: string | null; created_at: string }[];
  checks: Check[];
  sources: SourceLoad[];
  runs: (Snapshot & { created_by: string | null })[];
}

export interface Dashboard {
  snapshot: { id: number; started_at: string; status: string; trigger: string; sources: Record<string, number> };
  cards: (Row & { platform: string; channel: string })[];
  status_matrix: { pair: string; status: string; rows: number; skus: number }[];
  fbs: { platform: string; signal: string; rows: number; needs_cover: number }[];
  fbs_totals: Row;
  cs: Row & { skus_deficit: number; skus_no_cs: number; by_status: Record<string, number> };
  network: { platform: string; indicator: string; qty: number }[];
  dos_trend: { date: string; platform: string; channel: string; dos_now: number | null; dos_inbound: number | null }[];
  quality: { light: "green" | "yellow" | "red"; blocked: string[]; errors: number; warnings: number };
}

export interface Decision {
  id: number;
  kind: "fbs" | "replenishment";
  snapshot_id: number | null;
  platform: string;
  channel: string | null;
  location: string | null;
  article: string;
  qty: number;
  comment: string | null;
  status: "draft" | "approved" | "exported" | "done" | "cancelled";
  created_by: string | null;
  created_at: string;
  approved_by: string | null;
  export_id: number | null;
  warnings?: string[];
}

export interface CsCheck {
  article: string;
  name: string | null;
  fbs_add: number;
  fbs_already: number;
  replenishment: number;
  cs_free: number;
  cs_left: number;
  check: string;
}

export interface SettingItem {
  key: string;
  label: string;
  kind: "date" | "float" | "int" | "bool" | "text" | "dict";
  value: unknown;
  comment: string;
  in_workbook: boolean;
  role: Role;
}

export interface RefInfo {
  name: string;
  title: string;
  columns: Record<string, string>;
  rows: number;
}

export interface PlanVersion {
  id: number;
  name: string;
  file_name: string | null;
  uploaded_by: string | null;
  uploaded_at: string;
  is_active: boolean;
  months: string[];
}

export interface User {
  id: number;
  login: string;
  name: string | null;
  role: Role;
  active: boolean;
}

export interface SkuCard {
  snapshot_id: number;
  article: string;
  attributes: Row | null;
  totals: Row;
  by_channel: Row[];
  calc_rows: Row[];
  stock_by_warehouse: Row[];
  fbs: Row[];
  supplies: Row[];
  cs: Row | null;
  history: Row[];
  decisions: Decision[];
}

export interface ExportPending {
  kind: string;
  title: string;
  decisions: number;
  skus: number;
}

export interface ExportLine {
  platform?: string;
  article: string;
  published_before?: number;
  add?: number;
  expected?: number;
  actual?: number | null;
  match?: boolean | null;
  [k: string]: unknown;
}

export interface ExportBatch {
  id: number;
  kind: string;
  file_name: string;
  rows: number;
  snapshot_id: number | null;
  created_by: string | null;
  created_at: string;
  done_at: string | null;
  done_by: string | null;
  reconcile: { state: "pending" | "ok" | "mismatch" | "n/a"; snapshot_id?: number | null; mismatches?: number };
  lines?: ExportLine[];
}

export interface ExportCreated {
  id: number;
  kind: string;
  file_name: string;
  rows: number;
  decisions: number[];
  snapshot_id: number;
  warnings: string[];
}
