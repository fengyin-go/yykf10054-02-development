/** 诊断闭环接口：发起诊断、领取结果、复算/按当前规则重算、依据详情。 */
import { request } from './client'
import type {
  ActionResult,
  DiagnosisResult,
  PredictionRow,
  RecomputeResponse,
} from '@/data/types'

export type DiagnosePayload = {
  设备编号: string
  故障描述: string
  负责人?: string
  预测编号?: string
  附注?: string
}

export async function diagnosePrediction(
  payload: DiagnosePayload,
): Promise<ActionResult & { entry?: PredictionRow | null }> {
  const response = await request('/api/prediction/diagnose', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  if (!response.ok) throw new Error('诊断发起失败')
  return (await response.json()) as ActionResult & { entry?: PredictionRow | null }
}

export async function claimPrediction(
  id: number,
): Promise<ActionResult & { entry?: PredictionRow | null }> {
  const response = await request(`/api/prediction/${id}/claim`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
  if (!response.ok) throw new Error('领取结果失败')
  return (await response.json()) as ActionResult & { entry?: PredictionRow | null }
}

export async function recomputePrediction(
  id: number,
  mode: 'auto' | 'snapshot' | 'current' = 'auto',
): Promise<RecomputeResponse> {
  const response = await request(`/api/prediction/${id}/recompute`, {
    method: 'POST',
    body: JSON.stringify({ mode }),
  })
  if (!response.ok) throw new Error('重新计算失败')
  return (await response.json()) as RecomputeResponse
}

export async function replayPrediction(id: number): Promise<{
  ok: boolean
  message: string
  entry: PredictionRow
  recompute?: { matches: boolean; recomputed?: DiagnosisResult }
}> {
  const response = await request(`/api/prediction/${id}/recompute`)
  if (!response.ok) throw new Error('复算失败')
  return await response.json()
}

export async function getDiagnosis(id: number): Promise<{
  ok: boolean
  entry_id: number
  预测编号: string
  status: string
  issued: boolean
  diagnosis?: DiagnosisResult
}> {
  const response = await request(`/api/prediction/${id}/diagnosis`)
  if (!response.ok) throw new Error('诊断依据读取失败')
  return await response.json()
}
