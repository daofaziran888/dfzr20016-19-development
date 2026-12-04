<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th v-if="showAdmissionReference">准入引用</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td v-if="showAdmissionReference" class="admission-ref">
            <template v-if="(row as Record<string, unknown>).准入引用">
              <button
                class="link"
                type="button"
                :data-testid="`admission-ref-${row.id}`"
                @click="openAdmissionTrace(row)"
              >
                {{ admissionRefText(row) }}
              </button>
            </template>
            <span v-else class="muted-text">无准入语料命中</span>
          </td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2 + (showAdmissionReference ? 1 : 0)" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="traceDetail" class="modal-backdrop" data-testid="admission-trace-modal">
      <div class="modal">
        <h3>命中原话的准入子项详情</h3>
        <dl class="trace-grid">
          <template v-for="(value, key) in traceDetail" :key="String(key)">
            <dt v-if="key !== '来历' && key !== '准入快照'">{{ key }}</dt>
            <dd v-if="key !== '来历' && key !== '准入快照'">{{ value }}</dd>
          </template>
        </dl>
        <h4>来历留痕</h4>
        <ul class="trace-history">
          <li v-for="(h, idx) in (traceDetail.来历 as Array<Record<string, string>>)" :key="idx">
            <strong>{{ h.环节 }}</strong>（来源状态：{{ h.来源状态 }} → 标签：{{ h.标签 }}）：{{ h.说明 }}
          </li>
        </ul>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="traceDetail = null">关闭</button>
        </div>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
  traceAdmissionItem,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const traceDetail = ref<Record<string, unknown> | null>(null)

// 意图预测从批次准入清单取得生效标注，列表里直接说明引用到了哪个实质公开子项
const showAdmissionReference = computed(() => props.moduleKey === 'intent_predict')

type AdmissionReference = {
  批次编号: string
  子项编号: string
  来源身份: string
  真实标签: string
  准入子项id: number
}

function admissionRefText(row: EntryRow): string {
  const ref = row.准入引用 as unknown as AdmissionReference | undefined
  return ref ? `${ref.批次编号}/${ref.子项编号}（${ref.来源身份} → ${ref.真实标签}）` : ''
}

async function openAdmissionTrace(row: EntryRow) {
  errorMessage.value = ''
  const ref = row.准入引用 as unknown as AdmissionReference | undefined
  if (!ref) return
  // 通用工作台不加载批次列表，通过批次编号解析批次 id，再关联实质公开子项
  const batchId = await resolveBatchId(ref.批次编号)
  if (!batchId) {
    errorMessage.value = '未找到对应准入批次'
    return
  }
  const detail = await traceAdmissionItem(batchId, ref.准入子项id)
  if (!detail) {
    errorMessage.value = '该子项尚未实质公开，无法关联'
    return
  }
  traceDetail.value = detail
}

async function resolveBatchId(code: string): Promise<number | null> {
  const payload = await listEntries('admission_batch', { 批次编号: code })
  const hit = payload.items.find((item) => item.批次编号 === code)
  return hit ? Number(hit.id) : null
}
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.admission-ref { max-width: 260px; font-size: 12px; }
.muted-text { color: var(--muted); font-size: 11px; }
.trace-grid { display: grid; grid-template-columns: 140px 1fr; gap: 6px 10px; margin: 0 0 12px; }
.trace-grid dt { color: var(--muted); font-size: 12px; }
.trace-grid dd { margin: 0; font-size: 13px; word-break: break-all; }
.trace-history { margin: 0; padding-left: 18px; font-size: 12px; }
.trace-history li { margin-bottom: 6px; }
h4 { margin: 12px 0 8px; }
</style>
