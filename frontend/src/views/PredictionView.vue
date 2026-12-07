<template>
  <section class="page prediction-page" data-testid="prediction-page" data-module="prediction">
    <header class="page-head">
      <div>
        <h2>诊断预测</h2>
        <p class="page-desc">
          运维员发起诊断：本地模型词表先给出故障倾向，已确认的诊断规则按权重追加分数。
          每笔预测冻结当时参加计算的规则批次，领取时按实际置信度决定是否派给研判工程师；已发出的结果可用同一批规则复算。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-diagnose" type="button" @click="openDiagnose">
          发起诊断
        </button>
        <button class="btn" data-testid="refresh-prediction" type="button" @click="reload">刷新</button>
      </div>
    </header>

    <div v-if="notice" class="notice" :class="notice.type" data-testid="action-notice" role="status">
      <span>{{ notice.text }}</span>
      <button class="link" type="button" @click="notice = null">关闭</button>
    </div>
    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">预测总数</span><strong class="stat-value">{{ rows.length }}</strong></article>
      <article class="stat-card"><span class="stat-label">待领取结果</span><strong class="stat-value claim">{{ countByStatus('待领取') }}</strong></article>
      <article class="stat-card"><span class="stat-label">已派人工研判</span><strong class="stat-value review">{{ reviewCount }}</strong></article>
      <article class="stat-card"><span class="stat-label">置信度达标直接办理</span><strong class="stat-value direct">{{ countByStatus('已确认') }}</strong></article>
    </div>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>状态</span>
        <select v-model="statusFilter" data-testid="prediction-status-filter">
          <option value="">全部状态</option>
          <option v-for="status in statusOptions" :key="status" :value="status">{{ status }}</option>
        </select>
      </label>
      <label class="filter-item grow">
        <span>检索</span>
        <input v-model="keyword" data-testid="prediction-keyword" placeholder="预测编号 / 设备编号 / 故障描述 / 预测故障" />
      </label>
      <button class="btn" data-testid="prediction-query" type="submit">查询</button>
      <button class="btn ghost" type="button" @click="resetFilters">重置</button>
    </form>

    <div class="table-scroll">
      <table class="data-table prediction-table">
        <thead>
          <tr>
            <th>预测编号</th>
            <th>设备编号</th>
            <th>故障描述</th>
            <th>预测故障 / 置信度</th>
            <th>当前状态</th>
            <th>命中规则（编号 × 权重）</th>
            <th>研判派单</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in filteredRows"
            :key="String(row.id)"
            :data-testid="`prediction-row-${row.id}`"
            :data-status="String(row.status)"
          >
            <td class="nowrap">
              <strong>{{ row['预测编号'] }}</strong>
              <span class="row-id">#{{ row.id }}</span>
            </td>
            <td class="nowrap">{{ row['设备编号'] ?? '—' }}</td>
            <td class="symptom-cell" :title="String(row['故障描述'] ?? '')">{{ row['故障描述'] ?? '—' }}</td>
            <td>
              <div class="fault-line">
                <span class="fault-name">{{ row['预测故障'] ?? '—' }}</span>
                <span class="conf-value" :class="confidenceClass(row)">{{ confidenceText(row) }}</span>
              </div>
              <div class="conf-bar"><span :style="{ width: confidencePercent(row) + '%' }" :class="confidenceClass(row)" /></div>
            </td>
            <td><span class="status-badge" :class="statusClass(String(row.status))">{{ row.status }}</span></td>
            <td>
              <div class="chip-list" :data-testid="`hit-rules-${row.id}`">
                <template v-if="row.diagnosis && row.diagnosis.hit_rules.length">
                  <span
                    v-for="hit in row.diagnosis.hit_rules"
                    :key="hit.rule_id"
                    class="rule-chip hit"
                    :title="`${hit.规则条件} → ${hit.故障类型}，权重 ${hit.weight}`"
                  >
                    {{ hit.规则编号 }} ×{{ formatWeight(hit.weight) }}
                  </span>
                </template>
                <span v-else class="muted">无规则命中</span>
              </div>
            </td>
            <td class="nowrap">
              <span v-if="row.review_no" class="review-link" :data-testid="`review-no-${row.id}`">{{ row.review_no }}</span>
              <span v-else class="muted">{{ row.status === '已确认' ? '直接办理' : '—' }}</span>
            </td>
            <td class="row-actions">
              <button class="link" :data-testid="`evidence-${row.id}`" type="button" @click="openEvidence(row)">查看依据</button>
              <button
                v-if="row.status === '待领取'"
                class="link"
                :data-testid="`recompute-${row.id}`"
                type="button"
                :disabled="busyId === row.id"
                @click="recomputeCurrent(row)"
              >
                {{ busyId === row.id ? '计算中…' : '重新计算' }}
              </button>
              <button
                v-if="row.status === '待领取'"
                class="link primary-link"
                :data-testid="`claim-${row.id}`"
                type="button"
                :disabled="busyId === row.id"
                @click="claim(row)"
              >
                领取结果
              </button>
              <button
                v-else-if="row.diagnosis"
                class="link"
                :data-testid="`replay-${row.id}`"
                type="button"
                :disabled="busyId === row.id"
                @click="replayFromRow(row)"
              >
                复算
              </button>
              <span v-else class="muted">未诊断</span>
            </td>
          </tr>
          <tr v-if="!filteredRows.length">
            <td colspan="8" class="empty-state">暂无诊断预测，点击右上角「发起诊断」开始一笔带规则依据的诊断</td>
          </tr>
        </tbody>
      </table>
    </div>

    <footer class="page-foot">
      <span>共 {{ rows.length }} 笔预测（当前筛选 {{ filteredRows.length }} 笔）</span>
      <span>阈值：置信度 &lt; {{ thresholdText }} 自动派给人工研判工程师</span>
    </footer>

    <!-- 发起诊断弹窗 -->
    <div v-if="showDiagnose" class="modal-backdrop" data-testid="diagnose-modal">
      <form class="modal diagnose-modal" @submit.prevent="submitDiagnose">
        <h3>发起诊断</h3>
        <p class="modal-hint">填写设备与故障现象；系统只使用当前「已确认」且条件可解析的诊断规则，并冻结本笔规则批次。</p>
        <label class="create-field">
          <span>设备编号 <em>*</em></span>
          <input
            v-model="diagnoseForm.设备编号"
            data-testid="diagnose-device"
            list="device-options"
            placeholder="如 DEVI-0001 或现场设备编号"
            required
          />
          <datalist id="device-options">
            <option v-for="device in devices" :key="String(device.id)" :value="String(device['设备编号'] ?? '')" />
          </datalist>
        </label>
        <label class="create-field">
          <span>故障描述 / 症状 <em>*</em></span>
          <textarea
            v-model="diagnoseForm.故障描述"
            data-testid="diagnose-symptom"
            rows="4"
            placeholder="例如：电机出现振动异常，同时绝缘现象明显（可同时描述多种现象，系统会分别匹配规则）"
            required
          />
        </label>
        <label class="create-field">
          <span>运维负责人</span>
          <input v-model="diagnoseForm.负责人" data-testid="diagnose-owner" placeholder="可选" />
        </label>
        <p v-if="diagnoseError" class="error-text" data-testid="diagnose-error">{{ diagnoseError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showDiagnose = false">取消</button>
          <button class="btn primary" data-testid="submit-diagnose" type="submit" :disabled="submitting">
            {{ submitting ? '诊断计算中…' : '开始诊断' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 命中依据弹窗 -->
    <div v-if="selected" class="modal-backdrop" data-testid="evidence-modal" @click.self="closeEvidence">
      <div class="modal evidence-modal" role="dialog" aria-label="诊断命中依据">
        <div class="evidence-head">
          <div>
            <h3>
              诊断依据 · {{ selected['预测编号'] }}
              <span class="status-badge" :class="statusClass(String(selected.status))">{{ selected.status }}</span>
            </h3>
            <p class="modal-hint">
              设备 {{ selected['设备编号'] ?? '—' }}｜模型 {{ diagnosis?.model_version ?? '—' }}｜
              发起于 {{ selected.created_at ?? diagnosis?.generated_at ?? '—' }}
            </p>
          </div>
          <button class="btn ghost close-btn" data-testid="close-evidence" type="button" @click="closeEvidence">关闭</button>
        </div>

        <div v-if="diagnosis" class="evidence-body">
          <div class="decision-banner" :class="diagnosis.needs_review ? 'review' : 'direct'" data-testid="decision-banner">
            <div class="decision-main">
              <span class="decision-fault">{{ diagnosis.top_fault }}</span>
              <span class="decision-conf">置信度 <strong>{{ formatConfidence(diagnosis.confidence) }}</strong></span>
            </div>
            <div class="decision-text">
              <strong>{{ diagnosis.dispatch }}</strong>
              <span>{{ diagnosis.reason }}</span>
              <span v-if="selected.review_no" class="review-tag">已生成研判单 {{ selected.review_no }}</span>
            </div>
          </div>

          <section class="evidence-section">
            <h4>结论分数构成</h4>
            <div class="table-scroll inner">
              <table class="data-table compact">
                <thead>
                  <tr><th>候选故障</th><th>模型词表分</th><th>规则加分</th><th>总分</th><th>置信度</th></tr>
                </thead>
                <tbody>
                  <tr v-for="candidate in diagnosis.candidates" :key="candidate.fault" :class="{ 'top-candidate': candidate.fault === diagnosis.top_fault }">
                    <td>{{ candidate.fault }}<span v-if="candidate.fault === diagnosis.top_fault" class="top-tag">最终结论</span></td>
                    <td>{{ candidate.model_score.toFixed(2) }}</td>
                    <td>{{ candidate.rule_score.toFixed(2) }}</td>
                    <td><strong>{{ candidate.score.toFixed(2) }}</strong></td>
                    <td>{{ formatConfidence(candidate.confidence) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section class="evidence-section">
            <h4>模型词表命中（区分模型结论与规则结论）</h4>
            <div v-if="diagnosis.model_evidence.length" class="model-hits">
              <div v-for="item in diagnosis.model_evidence" :key="item.fault" class="model-hit-card">
                <span class="hit-fault">{{ item.fault }}</span>
                <span class="chip-list">
                  <span v-for="kw in item.matched_keywords" :key="kw" class="keyword-chip">{{ kw }}</span>
                </span>
                <span class="score-pill">模型分 {{ item.score.toFixed(2) }}</span>
              </div>
            </div>
            <p v-else class="muted">模型词表未命中特征词，本笔结论完全由诊断规则给出。</p>
          </section>

          <section class="evidence-section">
            <h4>诊断规则命中依据（含权重）</h4>
            <div v-if="diagnosis.hit_rules.length" class="hit-rule-cards">
              <div
                v-for="hit in diagnosis.hit_rules"
                :key="hit.rule_id"
                class="hit-rule-card"
                :data-testid="`hit-rule-item-${hit.rule_id}`"
              >
                <div class="hit-rule-top">
                  <span class="rule-no">{{ hit.规则编号 }}</span>
                  <span class="fault-badge">{{ hit.故障类型 }}</span>
                  <span class="weight-pill">权重 {{ formatWeight(hit.weight) }}</span>
                  <span class="contrib-pill">+{{ hit.contribution.toFixed(2) }} 分</span>
                </div>
                <div class="hit-rule-cond">条件：{{ hit.规则条件 }}</div>
                <div class="hit-rule-terms">命中词形：{{ hit.matched_terms.join('、') || '—' }}</div>
              </div>
            </div>
            <p v-else class="muted">没有规则命中当前故障描述。</p>
          </section>

          <section class="evidence-section">
            <h4>
              本笔参与计算的规则批次（发起时冻结）
              <span class="section-note">之后规则撤回或修改都不改变本笔结果</span>
            </h4>
            <div class="table-scroll inner">
              <table class="data-table compact" data-testid="rule-batch">
                <thead>
                  <tr><th>规则编号</th><th>规则条件</th><th>目标故障</th><th>权重</th><th>发起时状态</th><th>当前状态</th><th>是否命中</th></tr>
                </thead>
                <tbody>
                  <tr v-for="batch in diagnosis.batch" :key="batch.rule_id">
                    <td class="nowrap">{{ batch.规则编号 }}</td>
                    <td class="cond-cell">{{ batch.规则条件 }}</td>
                    <td>{{ batch.故障类型 }}</td>
                    <td>{{ formatWeight(batch.weight) }}<span v-if="batch.weight_defaulted" class="warn-text">（缺省）</span></td>
                    <td>{{ batch.captured_status }}</td>
                    <td>
                      <span v-if="currentRule(batch.rule_id)" class="status-badge mini" :class="statusClass(String(currentRule(batch.rule_id)?.status))">
                        {{ currentRule(batch.rule_id)?.status }}
                      </span>
                      <span v-else class="muted">—</span>
                    </td>
                    <td>
                      <span v-if="batchHit(batch.rule_id)" class="hit-yes">命中</span>
                      <span v-else class="muted">未命中</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p v-if="diagnosis.replay_check" class="replay-check" :class="diagnosis.replay_check.matches ? 'ok' : 'bad'" data-testid="replay-check">
              领取时复算校验：{{ diagnosis.replay_check.matches ? '同一批规则重现一致' : '复算不一致' }}（{{ diagnosis.replay_check.checked_at }}）
            </p>
          </section>

          <section v-if="diagnosis.excluded_rules.length" class="evidence-section">
            <h4>未参加计算的规则（草稿 / 待确认 / 已撤回 / 条件无法解析）</h4>
            <ul class="excluded-list" data-testid="excluded-rules">
              <li v-for="excluded in diagnosis.excluded_rules" :key="`ex-${excluded.rule_id}`">
                <span class="rule-no">{{ excluded.规则编号 }}</span>
                <span class="excluded-reason">{{ excluded.reason }}</span>
              </li>
            </ul>
          </section>

          <div v-if="replayInfo" class="replay-result" :class="replayInfo.matches ? 'ok' : 'bad'" data-testid="replay-result">
            {{ replayInfo.message }}
          </div>

          <div class="evidence-actions">
            <template v-if="selected.status === '待领取'">
              <button
                class="btn"
                data-testid="modal-recompute-current"
                type="button"
                :disabled="modalBusy"
                @click="recomputeCurrent(selected, true)"
              >
                {{ modalBusy ? '计算中…' : '按当前规则重新计算' }}
              </button>
              <button class="btn primary" data-testid="modal-claim" type="button" :disabled="modalBusy" @click="claim(selected, true)">
                领取结果
              </button>
            </template>
            <template v-else-if="diagnosis">
              <button class="btn" data-testid="modal-replay" type="button" :disabled="modalBusy" @click="replayFromModal">
                {{ modalBusy ? '复算中…' : '用冻结批次复算' }}
              </button>
            </template>
            <span v-else class="muted">该预测记录尚未执行诊断，请先在诊断流程中发起。</span>
          </div>
        </div>
        <p v-else class="muted">该预测没有诊断结果。</p>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  claimPrediction,
  diagnosePrediction,
  recomputePrediction,
  replayPrediction,
} from '@/api/diagnosis'
import type {
  DiagnosisResult,
  EntryRow,
  PredictionRow,
} from '@/data/types'

const STATUS_OPTIONS = ['待领取', '待确认', '已确认', '已撤回']

const rows = ref<PredictionRow[]>([])
const rules = ref<EntryRow[]>([])
const devices = ref<EntryRow[]>([])
const errorMessage = ref('')
const notice = ref<{ type: 'ok' | 'err'; text: string } | null>(null)

const statusFilter = ref('')
const keyword = ref('')

const showDiagnose = ref(false)
const submitting = ref(false)
const diagnoseError = ref('')
const diagnoseForm = ref({ 设备编号: '', 故障描述: '', 负责人: '' })

const selected = ref<PredictionRow | null>(null)
const busyId = ref<number | null>(null)
const modalBusy = ref(false)
const replayInfo = ref<{ matches: boolean | null; message: string } | null>(null)

const statusOptions = STATUS_OPTIONS

const diagnosis = computed<DiagnosisResult | undefined>(() => selected.value?.diagnosis)
const thresholdText = computed(() => String(diagnosis.value?.review_threshold ?? 0.6))

const ruleMap = computed(() => new Map<number, EntryRow>(rules.value.map((rule) => [Number(rule.id), rule])))

const reviewCount = computed(() => rows.value.filter((row) => Boolean(row.review_no)).length)

const filteredRows = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return rows.value.filter((row) => {
    if (statusFilter.value && String(row.status) !== statusFilter.value) return false
    if (!kw) return true
    const haystack = [
      row['预测编号'], row['设备编号'], row['故障描述'], row['预测故障'], row.review_no,
    ].map((value) => String(value ?? '').toLowerCase()).join('\n')
    return haystack.includes(kw)
  })
})

function countByStatus(status: string): number {
  return rows.value.filter((row) => String(row.status) === status).length
}

function statusClass(status: string): string {
  if (status === '已确认') return 'green'
  if (status === '待确认') return 'blue'
  if (status === '待领取') return 'amber'
  if (status === '已撤回') return 'gray'
  return 'gray'
}

function confidenceText(row: PredictionRow): string {
  const value = row.diagnosis?.confidence
  if (typeof value === 'number') return formatConfidence(value)
  return row['置信度值'] != null && row['置信度值'] !== '' ? String(row['置信度值']) : '—'
}

function confidencePercent(row: PredictionRow): number {
  const value = row.diagnosis?.confidence
  if (typeof value !== 'number') return 0
  return Math.max(0, Math.min(100, Math.round(value * 100)))
}

function confidenceClass(row: PredictionRow): string {
  const value = row.diagnosis?.confidence
  if (typeof value !== 'number') return ''
  return value >= 0.6 ? 'high' : 'low'
}

function formatConfidence(value: number): string {
  return value.toFixed(2)
}

function formatWeight(weight: number | string | undefined | null): string {
  if (weight === null || weight === undefined || weight === '') return '—'
  const numeric = typeof weight === 'number' ? weight : Number(weight)
  if (!Number.isFinite(numeric)) return String(weight)
  return String(Number(numeric.toFixed(4)))
}

function currentRule(ruleId: number): EntryRow | undefined {
  return ruleMap.value.get(Number(ruleId))
}

function batchHit(ruleId: number): boolean {
  return Boolean(diagnosis.value?.hit_rules.some((hit) => hit.rule_id === ruleId))
}

function showNotice(type: 'ok' | 'err', text: string) {
  notice.value = { type, text }
}

function resetFilters() {
  statusFilter.value = ''
  keyword.value = ''
}

async function reload() {
  errorMessage.value = ''
  try {
    const [predictionPage, rulePage] = await Promise.all([
      listEntries('prediction'),
      listEntries('rule'),
    ])
    rows.value = predictionPage.items as PredictionRow[]
    rules.value = rulePage.items
    if (selected.value) {
      const refreshed = rows.value.find((row) => Number(row.id) === Number(selected.value?.id))
      if (refreshed) selected.value = refreshed
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '预测数据读取失败'
  }
}

async function loadDevices() {
  if (devices.value.length) return
  try {
    const page = await listEntries('device')
    devices.value = page.items
  } catch {
    devices.value = []
  }
}

function openDiagnose() {
  diagnoseForm.value = { 设备编号: '', 故障描述: '', 负责人: '' }
  diagnoseError.value = ''
  showDiagnose.value = true
  void loadDevices()
}

async function submitDiagnose() {
  diagnoseError.value = ''
  if (!diagnoseForm.value.设备编号.trim()) {
    diagnoseError.value = '请填写设备编号'
    return
  }
  if (!diagnoseForm.value.故障描述.trim()) {
    diagnoseError.value = '请填写故障描述'
    return
  }
  submitting.value = true
  try {
    const result = await diagnosePrediction({
      设备编号: diagnoseForm.value.设备编号.trim(),
      故障描述: diagnoseForm.value.故障描述.trim(),
      负责人: diagnoseForm.value.负责人.trim() || undefined,
    })
    if (!result.ok || !result.entry) throw new Error(result.message || '诊断失败')
    showDiagnose.value = false
    await reload()
    selected.value = result.entry
    replayInfo.value = null
    showNotice('ok', result.message)
  } catch (error) {
    diagnoseError.value = error instanceof Error ? error.message : '诊断发起失败'
  } finally {
    submitting.value = false
  }
}

function openEvidence(row: PredictionRow) {
  selected.value = row
  replayInfo.value = null
}

function closeEvidence() {
  selected.value = null
  replayInfo.value = null
}

function syncSelected(entry: PredictionRow) {
  const index = rows.value.findIndex((row) => Number(row.id) === Number(entry.id))
  if (index >= 0) rows.value[index] = entry
  selected.value = entry
}

async function claim(row: PredictionRow, fromModal = false) {
  busyId.value = row.id
  modalBusy.value = fromModal
  try {
    const result = await claimPrediction(Number(row.id))
    if (!result.ok || !result.entry) throw new Error(result.message || '领取失败')
    await reload()
    if (result.entry) syncSelected(result.entry)
    showNotice('ok', result.message)
  } catch (error) {
    const text = error instanceof Error ? error.message : '领取结果失败'
    errorMessage.value = text
    showNotice('err', text)
  } finally {
    busyId.value = null
    modalBusy.value = false
  }
}

async function recomputeCurrent(row: PredictionRow, fromModal = false) {
  busyId.value = row.id
  modalBusy.value = fromModal
  replayInfo.value = null
  try {
    const result = await recomputePrediction(Number(row.id), 'current')
    if (!result.ok || !result.entry) throw new Error(result.message || '重新计算失败')
    await reload()
    syncSelected(result.entry)
    replayInfo.value = { matches: null, message: result.message }
    showNotice('ok', result.message)
  } catch (error) {
    const text = error instanceof Error ? error.message : '重新计算失败'
    errorMessage.value = text
    showNotice('err', text)
  } finally {
    busyId.value = null
    modalBusy.value = false
  }
}

async function replayFromRow(row: PredictionRow) {
  busyId.value = row.id
  try {
    const result = await replayPrediction(Number(row.id))
    if (!result.ok) throw new Error(result.message)
    const matches = Boolean(result.recompute?.matches)
    showNotice(matches ? 'ok' : 'err', result.message)
  } catch (error) {
    const text = error instanceof Error ? error.message : '复算失败'
    errorMessage.value = text
    showNotice('err', text)
  } finally {
    busyId.value = null
  }
}

async function replayFromModal() {
  if (!selected.value) return
  modalBusy.value = true
  replayInfo.value = null
  try {
    const result = await replayPrediction(Number(selected.value.id))
    const matches = Boolean(result.recompute?.matches)
    replayInfo.value = {
      matches,
      message: `${result.message}（复算置信度 ${result.recompute?.recomputed?.confidence ?? '—'}）`,
    }
  } catch (error) {
    replayInfo.value = {
      matches: false,
      message: error instanceof Error ? error.message : '复算失败',
    }
  } finally {
    modalBusy.value = false
  }
}

onMounted(reload)
</script>

<style scoped>
.prediction-page .page-desc {
  max-width: 900px;
  line-height: 1.7;
}
.notice {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 14px;
  border-radius: 8px;
  margin-bottom: 12px;
  font-size: 13px;
  border: 1px solid var(--border);
  background: #fff;
}
.notice.ok { border-color: #b7dfc4; background: #eef8f1; color: #1d6b3c; }
.notice.err { border-color: #f0c4be; background: #fdf1ef; color: #b42318; }
.stat-value.claim { color: #b7791f; }
.stat-value.review { color: #1f6feb; }
.stat-value.direct { color: #1d6b3c; }
.filter-item.grow { flex: 1; min-width: 220px; }
.filter-item select,
.filter-item input {
  font: inherit;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  min-width: 180px;
}
.nowrap { white-space: nowrap; }
.row-id { color: var(--muted); font-size: 11px; margin-left: 6px; }
.symptom-cell {
  max-width: 260px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.fault-line { display: flex; align-items: baseline; gap: 8px; }
.fault-name { font-weight: 700; }
.conf-value { font-family: 'IBM Plex Mono', monospace; font-size: 13px; }
.conf-value.high { color: #1d6b3c; }
.conf-value.low { color: #b42318; }
.conf-bar { height: 6px; background: #e8ede9; border-radius: 999px; margin-top: 4px; overflow: hidden; min-width: 90px; }
.conf-bar span { display: block; height: 100%; border-radius: 999px; background: #d9822b; }
.conf-bar span.high { background: #2f9e63; }
.conf-bar span.low { background: #d64545; }
.status-badge {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
  background: #eef2f0;
  color: #50665e;
}
.status-badge.green { background: #e3f4ea; color: #1d6b3c; }
.status-badge.blue { background: #e4eefc; color: #1f56c0; }
.status-badge.amber { background: #fdf0d9; color: #9a6208; }
.status-badge.gray { background: #eef0f2; color: #5b6572; }
.status-badge.mini { padding: 1px 8px; font-size: 11px; }
.chip-list { display: flex; flex-wrap: wrap; gap: 4px; }
.rule-chip {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  background: #eef4ff;
  border: 1px solid #cdddf5;
  color: #1f56c0;
  white-space: nowrap;
}
.rule-chip.hit { background: #e7f6ec; border-color: #b7dfc4; color: #1d6b3c; font-weight: 700; }
.keyword-chip {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  background: #f1f4f2;
  border: 1px solid var(--border);
  color: #344e40;
}
.review-link { color: #1f56c0; font-weight: 700; }
.muted { color: var(--muted); font-size: 12px; }
.link.primary-link { color: #175849; font-weight: 700; }
.modal-hint { color: var(--muted); font-size: 12px; line-height: 1.7; margin: 6px 0 12px; }
.diagnose-modal { width: min(620px, 100%); }
.create-field textarea {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  resize: vertical;
}
.create-field em { color: #b42318; font-style: normal; }
.evidence-modal { width: min(980px, 100%); }
.evidence-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.evidence-head h3 { margin: 0 0 4px; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.close-btn { min-height: auto; padding: 4px 12px; }
.evidence-body { display: flex; flex-direction: column; gap: 16px; }
.decision-banner {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  align-items: center;
  border-radius: 10px;
  padding: 14px 16px;
  border: 1px solid;
  flex-wrap: wrap;
}
.decision-banner.review { background: #fdf1ef; border-color: #f0c4be; }
.decision-banner.direct { background: #eef8f1; border-color: #b7dfc4; }
.decision-main { display: flex; flex-direction: column; gap: 4px; }
.decision-fault { font-size: 22px; font-weight: 800; }
.decision-conf { font-size: 13px; color: var(--muted); }
.decision-conf strong { font-family: 'IBM Plex Mono', monospace; font-size: 20px; color: #192e27; }
.decision-text { display: flex; flex-direction: column; gap: 4px; font-size: 13px; max-width: 560px; }
.review-tag { align-self: flex-start; background: #1f56c0; color: #fff; border-radius: 6px; padding: 2px 10px; font-size: 12px; }
.evidence-section h4 { margin: 0 0 8px; font-size: 14px; }
.section-note { font-weight: 400; color: var(--muted); font-size: 12px; margin-left: 8px; }
.table-scroll.inner { max-height: 260px; }
.data-table.compact th, .data-table.compact td { padding: 6px 8px; font-size: 12px; }
.top-candidate td { background: #f3f9f4; }
.top-tag { margin-left: 8px; background: #175849; color: #fff; border-radius: 4px; padding: 1px 6px; font-size: 11px; }
.model-hits { display: flex; flex-direction: column; gap: 8px; }
.model-hit-card {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 8px 10px;
  background: #fafcfb;
}
.hit-fault { font-weight: 700; min-width: 96px; }
.score-pill, .weight-pill, .contrib-pill {
  border-radius: 6px;
  padding: 2px 8px;
  font-size: 12px;
  font-family: 'IBM Plex Mono', monospace;
  white-space: nowrap;
}
.score-pill { background: #eef2f0; color: #344e40; }
.weight-pill { background: #fdf0d9; color: #9a6208; font-weight: 700; }
.contrib-pill { background: #e7f6ec; color: #1d6b3c; font-weight: 700; }
.hit-rule-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 10px; }
.hit-rule-card { border: 1px solid #b7dfc4; background: #f4faf6; border-radius: 10px; padding: 10px 12px; }
.hit-rule-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
.rule-no { font-weight: 800; font-family: 'IBM Plex Mono', monospace; font-size: 12px; }
.fault-badge { background: #175849; color: #fff; border-radius: 6px; padding: 1px 8px; font-size: 12px; }
.hit-rule-cond, .hit-rule-terms { font-size: 12px; color: #344e40; line-height: 1.7; }
.cond-cell { max-width: 220px; }
.warn-text { color: #b7791f; font-size: 11px; }
.hit-yes { color: #1d6b3c; font-weight: 700; }
.replay-check { font-size: 12px; margin: 8px 0 0; }
.replay-check.ok { color: #1d6b3c; }
.replay-check.bad { color: #b42318; }
.excluded-list { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 6px; }
.excluded-list li { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; border-left: 3px solid #d64545; background: #fdf6f5; padding: 6px 10px; border-radius: 0 6px 6px 0; font-size: 12px; }
.excluded-reason { color: #7a3a33; }
.replay-result { border-radius: 8px; padding: 10px 12px; font-size: 13px; }
.replay-result.ok { background: #eef8f1; color: #1d6b3c; border: 1px solid #b7dfc4; }
.replay-result.bad { background: #fdf1ef; color: #b42318; border: 1px solid #f0c4be; }
.evidence-actions { display: flex; justify-content: flex-end; gap: 10px; border-top: 1px solid var(--border); padding-top: 14px; }
@media (max-width: 720px) {
  .decision-banner { flex-direction: column; align-items: flex-start; }
  .evidence-actions { flex-direction: column-reverse; }
  .evidence-actions .btn { width: 100%; }
}
</style>
