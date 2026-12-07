/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

/** 诊断引擎返回的规则命中依据（单条规则）。 */
export type RuleEvidence = {
  rule_id: number
  规则编号: string
  规则条件: string
  故障类型: string
  weight: number
  weight_defaulted?: boolean
  matched: boolean
  matched_terms: string[]
  contribution: number
  parse_error?: string | null
}

export type ModelEvidence = {
  fault: string
  matched_keywords: string[]
  score: number
}

export type CandidateScore = {
  fault: string
  model_score: number
  rule_score: number
  score: number
  confidence: number
  order?: number
}

/** 发起诊断时冻结的规则批次快照。 */
export type RuleSnapshot = {
  rule_id: number
  规则编号: string
  规则条件: string
  故障类型: string
  规则权重_raw?: unknown
  captured_status: string
  weight: number
  weight_defaulted?: boolean
  condition_keywords?: string[]
}

export type ExcludedRule = RuleSnapshot & {
  reason: string
  condition_error?: string
}

export type DiagnosisResult = {
  schema: string
  symptom: string
  model_version: string
  review_threshold: number
  generated_at: string
  batch_captured_at?: string
  top_fault: string
  confidence: number
  needs_review: boolean
  dispatch: string
  reason: string
  candidates: CandidateScore[]
  model_evidence: ModelEvidence[]
  rule_evidence: RuleEvidence[]
  hit_rules: RuleEvidence[]
  batch: RuleSnapshot[]
  excluded_rules: ExcludedRule[]
  replay_check?: { matches: boolean; checked_at: string; replayed_confidence: number }
}

export type PredictionRow = EntryRow & {
  故障描述?: string
  diagnosis?: DiagnosisResult
  issued?: boolean
  claim_status?: string
  review_id?: number | null
  review_no?: string | null
  dispatch?: { to: string; review_no?: string; reason: string } | null
  created_at?: string
  claimed_at?: string
  diagnosis_history?: unknown[]
  diagnosis_versions?: unknown[]
}

export type RecomputeResponse = {
  ok: boolean
  message: string
  entry: PredictionRow
  recompute?: {
    mode: string
    mutated: boolean
    matches?: boolean | null
    message?: string
    note?: string
    recomputed?: DiagnosisResult
    diff?: unknown
  }
}
