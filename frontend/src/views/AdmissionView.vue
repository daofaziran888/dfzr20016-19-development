<template>
  <section class="page admission-page" data-module="admission_batch">
    <header class="page-head">
      <div>
        <h2>批次准入清单</h2>
        <p class="page-desc">
          管理员多选核对过的原文和真实标签登记批次；终审投递后，只有实际交付成功的子项才会提供给意图预测。
          同文不同来源分别保留身份，草稿与已撤回来源不计入训练。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-register" type="button" @click="openRegister">
          登记选中批次
        </button>
        <button class="btn" type="button" @click="loadCorpus">查看生效语料</button>
      </div>
    </header>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">准入批次总数</span>
        <strong class="stat-value">{{ batches.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">投递中断批次</span>
        <strong class="stat-value">{{ interruptedCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">实际交付子项</span>
        <strong class="stat-value">{{ deliveredCount }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">失效/转人工子项</span>
        <strong class="stat-value">{{ invalidCount }}</strong>
      </article>
    </div>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
    <p v-if="infoMessage" class="info-text">{{ infoMessage }}</p>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>批次编号</th>
            <th>批次名称</th>
            <th>负责人</th>
            <th>批次状态</th>
            <th>子项/已交付/失效</th>
            <th>更新时间</th>
            <th>办理动作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="batch in batches" :key="String(batch.id)" :data-status="String(batch.status)">
            <td>
              <button class="link" type="button" @click="openDetail(batch)">{{ batch.批次编号 }}</button>
            </td>
            <td>{{ batch.批次名称 }}</td>
            <td>{{ batch.负责人 }}</td>
            <td>{{ batch.status }}</td>
            <td>{{ batch.准入子项数 }} / {{ batch.已交付数 }} / {{ batch.失效子项数 }}</td>
            <td>{{ batch.更新时间 }}</td>
            <td class="row-actions">
              <button
                v-if="batch.status === '草稿' || batch.status === '投递中断'"
                class="link" type="button"
                :data-testid="`final-review-${batch.id}`"
                @click="openFinalReview(batch)"
              >
                提交终审投递
              </button>
              <button
                v-if="batch.status === '投递中断'"
                class="link" type="button"
                :data-testid="`resume-${batch.id}`"
                @click="onResume(batch.id)"
              >
                恢复交接
              </button>
              <button
                v-if="batch.status !== '已关闭' && batch.status !== '已交付'"
                class="link" type="button"
                @click="onClose(batch.id)"
              >
                关闭批次
              </button>
              <span v-if="!hasActions(batch)" class="muted-text">—</span>
            </td>
          </tr>
          <tr v-if="!batches.length">
            <td colspan="7" class="empty-state">暂无准入批次，请先多选核对过的标注登记批次</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 登记批次：多选来源行 -->
    <div v-if="showRegister" class="modal-backdrop" data-testid="register-modal">
      <form class="modal modal-wide" @submit.prevent="submitRegister">
        <h3>登记选中批次</h3>
        <div class="create-field">
          <span>批次名称 *</span>
          <input v-model="registerForm.批次名称" data-testid="reg-name" required />
        </div>
        <div class="create-field">
          <span>负责人 *</span>
          <input v-model="registerForm.负责人" data-testid="reg-owner" required />
        </div>
        <div class="create-field">
          <span>来源说明</span>
          <input v-model="registerForm.来源说明" placeholder="例如：12月第一批人工核对标注" />
        </div>

        <div class="source-picker">
          <div class="picker-head">
            <span>核对过的原文和真实标签（仅已确认、未撤回来源可入选；同文不同来源分别保留身份）</span>
            <button class="btn ghost" type="button" @click="toggleAllEligible">
              {{ allEligibleSelected ? '取消全选' : '全选可入选' }}
            </button>
          </div>
          <table class="data-table inner-table">
            <thead>
              <tr>
                <th>选择</th>
                <th>来源</th>
                <th>原文</th>
                <th>真实标签</th>
                <th>来源身份</th>
                <th>来源状态</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="src in eligibleSources" :key="`${src.来源模块}-${src.id}`">
                <td>
                  <input
                    v-model="selectedKeys"
                    type="checkbox"
                    :value="sourceKey(src)"
                    :data-testid="`pick-${src.来源模块}-${src.id}`"
                  />
                </td>
                <td>{{ src.来源模块 }}#{{ src.id }}</td>
                <td class="cell-text">{{ src.原文 }}</td>
                <td>{{ src.真实标签 }}</td>
                <td>{{ src.来源身份 }}</td>
                <td>{{ src.status }}</td>
              </tr>
            </tbody>
          </table>
          <p v-if="!eligibleSources.length" class="empty-state">没有可入选的已确认来源，请先在标注工具或人工复核中确认</p>
        </div>

        <div class="page-actions">
          <button class="btn" type="button" @click="showRegister = false">取消</button>
          <button class="btn primary" data-testid="submit-register" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : `确认登记（${selectedKeys.length}）` }}
          </button>
        </div>
      </form>
    </div>

    <!-- 终审投递：模拟回执中断选择 -->
    <div v-if="finalReviewBatch" class="modal-backdrop" data-testid="final-review-modal">
      <form class="modal" @submit.prevent="submitFinalReview">
        <h3>终审投递：{{ finalReviewBatch.批次编号 }}</h3>
        <p class="page-desc">
          勾选本次能拿到模型交付回执的子项；未勾选的子项按「投递中断」处理，可随后恢复交接。
          草稿或已撤回来源会在终审时自动判失效。
        </p>
        <table class="data-table inner-table">
          <thead>
            <tr><th>交付回执</th><th>子项</th><th>原文</th><th>真实标签</th><th>当前状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in pendingItems(finalReviewBatch)" :key="item.子项id">
              <td>
                <input v-model="deliveredKeys" type="checkbox" :value="item.子项id" />
              </td>
              <td>{{ item.子项编号 }}</td>
              <td class="cell-text">{{ item.原文 }}</td>
              <td>{{ item.真实标签 }}</td>
              <td>{{ item.子项状态 }}</td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions">
          <button class="btn" type="button" @click="finalReviewBatch = null">取消</button>
          <button class="btn ghost" type="button" @click="markAllDelivered">全部交付成功</button>
          <button class="btn primary" data-testid="submit-final-review" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '受理终审并投递' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 批次详情：子项、回执、来历、事件 -->
    <div v-if="detailBatch" class="modal-backdrop" data-testid="detail-modal">
      <div class="modal modal-wide">
        <h3>{{ detailBatch.批次编号 }} · {{ detailBatch.批次名称 }}</h3>
        <p class="page-desc">
          批次状态：{{ detailBatch.status }} ｜ 子项 {{ detailBatch.准入子项数 }} ｜
          已交付 {{ detailBatch.已交付数 }} ｜ 失效 {{ detailBatch.失效子项数 }}
        </p>

        <h4>准入子项与交付回执</h4>
        <table class="data-table inner-table">
          <thead>
            <tr>
              <th>子项编号</th><th>原文</th><th>真实标签</th><th>来源身份</th>
              <th>子项状态</th><th>回执</th><th>来历</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in detailBatch.items" :key="item.子项id">
              <td>{{ item.子项编号 }}</td>
              <td class="cell-text">{{ item.原文 }}</td>
              <td>{{ item.真实标签 }}</td>
              <td>{{ item.来源身份 }}</td>
              <td>
                {{ item.子项状态 }}
                <span v-if="item.需转人工" class="badge badge-warn">转人工</span>
                <div v-if="item.失效原因" class="muted-text">{{ item.失效原因 }}</div>
                <div v-if="item.转人工原因" class="muted-text">{{ item.转人工原因 }}</div>
              </td>
              <td>
                <template v-if="item.回执">
                  {{ item.回执.交付状态 }}
                  <div class="muted-text">{{ item.回执.时间 }}</div>
                </template>
                <span v-else class="muted-text">—</span>
              </td>
              <td>
                <ul class="history-list">
                  <li v-for="(h, idx) in item.来历" :key="idx">
                    <strong>{{ h.环节 }}</strong>（{{ h.来源状态 }} → {{ h.标签 }}）：{{ h.说明 }}
                  </li>
                </ul>
              </td>
            </tr>
          </tbody>
        </table>

        <h4>批次交接事件</h4>
        <ul class="history-list">
          <li v-for="ev in detailBatch.events" :key="ev.seq">
            {{ ev.时间 }} 【{{ ev.类型 }}】{{ ev.说明 }}
          </li>
        </ul>

        <div class="page-actions">
          <button class="btn primary" type="button" @click="detailBatch = null">关闭</button>
        </div>
      </div>
    </div>

    <!-- 生效语料 -->
    <div v-if="showCorpus" class="modal-backdrop" data-testid="corpus-modal">
      <div class="modal modal-wide">
        <h3>意图预测实际生效语料（{{ corpus.length }}）</h3>
        <p class="page-desc">只包含实际交付成功的准入快照；终审前草稿与已撤回来源不在其中。</p>
        <table class="data-table inner-table">
          <thead>
            <tr><th>批次/子项</th><th>原文</th><th>真实标签</th><th>来源身份</th><th>交付时间</th></tr>
          </thead>
          <tbody>
            <tr v-for="(snap, idx) in corpus" :key="idx">
              <td>{{ snap.批次编号 }} / {{ snap.子项编号 }}</td>
              <td class="cell-text">{{ snap.原文 }}</td>
              <td>{{ snap.真实标签 }}</td>
              <td>{{ snap.来源身份 }}</td>
              <td>{{ snap.交付时间 }}</td>
            </tr>
          </tbody>
        </table>
        <div class="page-actions">
          <button class="btn primary" type="button" @click="showCorpus = false">关闭</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  listEntries,
  registerAdmissionBatch,
  resumeDelivery,
  runAction,
  submitFinalReview as submitFinalReviewRequest,
  fetchAdmissionCorpus,
  type AdmissionBatch,
  type AdmissionItem,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

type SourceRow = EntryRow & {
  来源模块: string
  原文: string
  真实标签: string
  来源身份: string
}

const batches = ref<AdmissionBatch[]>([])
const sourceRows = ref<SourceRow[]>([])
const errorMessage = ref('')
const infoMessage = ref('')
const submitting = ref(false)

const showRegister = ref(false)
const registerForm = ref({ 批次名称: '', 负责人: '', 来源说明: '' })
const selectedKeys = ref<string[]>([])

const finalReviewBatch = ref<AdmissionBatch | null>(null)
const deliveredKeys = ref<number[]>([])

const detailBatch = ref<AdmissionBatch | null>(null)
const showCorpus = ref(false)
const corpus = ref<Record<string, string | number>[]>([])

const interruptedCount = computed(
  () => batches.value.filter((b) => b.status === '投递中断').length,
)
const deliveredCount = computed(() =>
  batches.value.reduce((sum, b) => sum + Number(b.已交付数 || 0), 0),
)
const invalidCount = computed(() =>
  batches.value.reduce((sum, b) => sum + Number(b.失效子项数 || 0), 0),
)

// 只有已确认、未撤回的来源允许入选；同文不同来源作为独立行各自保留身份
const eligibleSources = computed<SourceRow[]>(() =>
  sourceRows.value.filter((row) => row.status === '已确认'),
)
const allEligibleSelected = computed(
  () =>
    eligibleSources.value.length > 0 &&
    eligibleSources.value.every((s) => selectedKeys.value.includes(sourceKey(s))),
)

function sourceKey(src: SourceRow): string {
  return `${src.来源模块}#${src.id}`
}

function toggleAllEligible() {
  if (allEligibleSelected.value) {
    selectedKeys.value = []
  } else {
    selectedKeys.value = eligibleSources.value.map(sourceKey)
  }
}

function pendingItems(batch: AdmissionBatch): AdmissionItem[] {
  return batch.items.filter(
    (it) => it.子项状态 === '待终审' || it.子项状态 === '投递中断',
  )
}

function hasActions(batch: AdmissionBatch): boolean {
  return (
    batch.status === '草稿' ||
    batch.status === '投递中断' ||
    (batch.status !== '已关闭' && batch.status !== '已交付')
  )
}

async function loadBatches() {
  const payload = await listEntries('admission_batch', {})
  batches.value = (payload.items as unknown as AdmissionBatch[]).sort((a, b) => Number(b.id) - Number(a.id))
}

async function loadSources() {
  const [labels, reviews] = await Promise.all([
    listEntries('label_tool', {}),
    listEntries('human_review', {}),
  ])
  const rows: SourceRow[] = []
  for (const row of labels.items) {
    rows.push({
      ...row,
      来源模块: 'label_tool',
      原文: String(row.原始文本 ?? ''),
      真实标签: String(row.标注类别 ?? ''),
      来源身份: `${String(row.标注人员 ?? '未知来源')}/${String(row.登记编号 ?? '')}`,
    } as SourceRow)
  }
  for (const row of reviews.items) {
    rows.push({
      ...row,
      来源模块: 'human_review',
      原文: String(row.修正原因 ?? ''),
      真实标签: String(row.人工判定 ?? ''),
      来源身份: `${String(row.复核人 ?? '未知来源')}/${String(row.登记编号 ?? '')}`,
    } as SourceRow)
  }
  sourceRows.value = rows
}

function openRegister() {
  errorMessage.value = ''
  infoMessage.value = ''
  registerForm.value = { 批次名称: '', 负责人: '', 来源说明: '' }
  selectedKeys.value = []
  showRegister.value = true
}

async function submitRegister() {
  errorMessage.value = ''
  if (!selectedKeys.value.length) {
    errorMessage.value = '请至少勾选一条核对过的原文和真实标签'
    return
  }
  submitting.value = true
  try {
    const selections = selectedKeys.value.map((key) => {
      const [module, id] = key.split('#')
      return { 来源模块: module, 来源行id: Number(id) }
    })
    const result = await registerAdmissionBatch({
      批次名称: registerForm.value.批次名称,
      负责人: registerForm.value.负责人,
      来源说明: registerForm.value.来源说明,
      selections,
    })
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    showRegister.value = false
    await loadBatches()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批次登记失败'
  } finally {
    submitting.value = false
  }
}

function openFinalReview(batch: AdmissionBatch) {
  errorMessage.value = ''
  finalReviewBatch.value = batch
  deliveredKeys.value = pendingItems(batch).map((it) => it.子项id)
}

function markAllDelivered() {
  if (finalReviewBatch.value) {
    deliveredKeys.value = pendingItems(finalReviewBatch.value).map((it) => it.子项id)
  }
}

async function submitFinalReview() {
  if (!finalReviewBatch.value) return
  submitting.value = true
  errorMessage.value = ''
  try {
    const pending = pendingItems(finalReviewBatch.value)
    const allIds = pending.map((it) => it.子项id)
    // 全部勾选视为全部交付成功（传 null）；否则只给勾选子项回执，其余中断
    const interrupted = allIds.filter((id) => !deliveredKeys.value.includes(id))
    const payload = interrupted.length === 0 ? null : deliveredKeys.value
    const result = await submitFinalReviewRequest(finalReviewBatch.value.id, payload)
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    finalReviewBatch.value = null
    await loadBatches()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '终审投递失败'
  } finally {
    submitting.value = false
  }
}

async function onResume(batchId: number) {
  errorMessage.value = ''
  try {
    const result = await resumeDelivery(batchId)
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    await loadBatches()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '恢复交接失败'
  }
}

async function onClose(batchId: number) {
  errorMessage.value = ''
  try {
    const result = await runAction('admission_batch', batchId, '关闭批次')
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    await loadBatches()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '关闭批次失败'
  }
}

function openDetail(batch: AdmissionBatch) {
  detailBatch.value = batch
}

async function loadCorpus() {
  errorMessage.value = ''
  try {
    const payload = await fetchAdmissionCorpus()
    corpus.value = payload.items
    showCorpus.value = true
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '生效语料读取失败'
  }
}

onMounted(async () => {
  try {
    await Promise.all([loadBatches(), loadSources()])
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批次清单读取失败'
  }
})
</script>

<style scoped>
.modal-wide { width: min(960px, 96vw); }
.inner-table { font-size: 12px; }
.cell-text { max-width: 260px; white-space: normal; word-break: break-all; }
.source-picker { margin: 12px 0; border: 1px solid var(--border); border-radius: 8px; padding: 8px; max-height: 360px; overflow: auto; }
.picker-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; font-size: 12px; color: var(--muted); }
.history-list { margin: 0; padding-left: 16px; font-size: 12px; max-width: 320px; }
.history-list li { margin-bottom: 4px; }
.badge { display: inline-block; border-radius: 10px; padding: 1px 8px; font-size: 11px; margin-left: 4px; }
.badge-warn { background: #fef3c7; color: #92400e; }
.muted-text { color: var(--muted); font-size: 11px; }
.info-text { color: #166534; }
h4 { margin: 16px 0 8px; }
</style>
