import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ---- 批次准入清单专用接口 ----

export type AdmissionSelection = { 来源模块: string; 来源行id: number }

export type AdmissionItem = {
  子项id: number
  子项编号: string
  来源模块: string
  来源行id: number
  来源登记编号: string
  来源身份: string
  原文: string
  真实标签: string
  子项状态: string
  失效原因: string
  需转人工?: boolean
  转人工原因?: string
  回执: { 交付状态: string; 时间: string; 说明: string } | null
  来历: { 时间: string; 环节: string; 来源状态: string; 标签: string; 说明: string }[]
}

export type AdmissionBatch = EntryRow & {
  批次编号: string
  批次名称: string
  items: AdmissionItem[]
  receipts: { 子项id: number; 子项编号: string; 交付状态: string; 时间: string }[]
  events: { seq: number; 时间: string; 类型: string; 说明: string }[]
}

async function admissionAction(
  path: string,
  body: Record<string, unknown>,
): Promise<ActionResult> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(body) })
  return await response.json()
}

export function registerAdmissionBatch(payload: {
  批次名称: string
  负责人: string
  selections: AdmissionSelection[]
  来源说明?: string
  备注说明?: string
  batch_id?: number | null
}): Promise<ActionResult> {
  return admissionAction('/api/admission/batches', payload)
}

export function submitFinalReview(
  batchId: number,
  deliveredItemIds: number[] | null,
): Promise<ActionResult> {
  return admissionAction(`/api/admission/batches/${batchId}/final-review`, {
    delivered_item_ids: deliveredItemIds,
  })
}

export function resumeDelivery(batchId: number): Promise<ActionResult> {
  return admissionAction(`/api/admission/batches/${batchId}/resume`, {})
}

export async function fetchAdmissionCorpus(): Promise<{
  total: number
  items: Record<string, string | number>[]
}> {
  const response = await request('/api/admission/corpus')
  if (!response.ok) throw new Error('生效语料读取失败')
  return await response.json()
}

export async function traceAdmissionItem(
  batchId: number,
  itemId: number,
): Promise<Record<string, unknown> | null> {
  const response = await request(`/api/admission/batches/${batchId}/items/${itemId}`)
  if (response.status === 404) return null
  if (!response.ok) throw new Error('准入子项追溯失败')
  return await response.json()
}
