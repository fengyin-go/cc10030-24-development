<template>
  <section class="page" data-module="charter_segment">
    <header class="page-head">
      <div>
        <h2>租约可用航段</h2>
        <p class="page-desc">
          检索可排航段和占用状态；甲保留夜航、乙候补、丙晚到签认都必须凭仍有效的可租航段凭证核对。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="segment-refresh" type="button" @click="reloadAll">
          刷新航段与办理结果
        </button>
      </div>
    </header>

    <form class="filter-bar" @submit.prevent="reloadSegments">
      <label class="filter-item">
        <span>航次编号</span>
        <input v-model="query.航次编号" data-testid="filter-航次编号" placeholder="按实际航次检索关联航段" />
      </label>
      <label class="filter-item">
        <span>租用船舶</span>
        <input v-model="query.租用船舶" data-testid="filter-租用船舶" placeholder="按船名检索" />
      </label>
      <label class="filter-item">
        <span>可租时段起</span>
        <input v-model="query.可租时段起" data-testid="filter-可租时段起" placeholder="2026-12-20 18:00" />
      </label>
      <label class="filter-item">
        <span>可租时段止</span>
        <input v-model="query.可租时段止" data-testid="filter-可租时段止" placeholder="2026-12-21 10:00" />
      </label>
      <label class="filter-item">
        <span>占用状态</span>
        <select v-model="query.占用状态" data-testid="filter-占用状态">
          <option value="">全部占用状态</option>
          <option v-for="status in segmentStatuses" :key="status" :value="status">{{ status }}</option>
        </select>
      </label>
      <label class="filter-item">
        <span>申请方</span>
        <input v-model="applicant" data-testid="filter-申请方" placeholder="核对谁能签认" />
      </label>
      <label class="filter-item checkbox-item">
        <span>包含超期</span>
        <input v-model="query.包含超期" data-testid="filter-包含超期" type="checkbox" />
      </label>
      <button class="btn" data-testid="segment-query" type="submit">检索可排航段</button>
      <button class="btn ghost" data-testid="segment-reset" type="button" @click="resetQuery">重置条件</button>
    </form>

    <p v-if="errorMessage" class="error-text" data-testid="segment-error">{{ errorMessage }}</p>
    <p v-if="infoMessage" class="info-text" data-testid="segment-info">{{ infoMessage }}</p>

    <div class="stat-row">
      <article v-for="item in segmentStats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <table class="data-table">
      <thead>
        <tr>
          <th>航段</th>
          <th>租用船舶</th>
          <th>可租时段</th>
          <th>预计返航</th>
          <th>占用状态</th>
          <th>凭证编号</th>
          <th>申请方</th>
          <th>可签认人</th>
          <th>可改办</th>
          <th>使用请求</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in segments" :key="row.id" :data-testid="`segment-row-${row.id}`" :data-status="row['占用状态']">
          <td>{{ row.id }}</td>
          <td>{{ row['租用船舶'] }}</td>
          <td>{{ row['可租时段起'] }} 至 {{ row['可租时段止'] }}</td>
          <td>
            {{ row['预计返航'] }}
            <span v-if="row['超出租期'] === '是'" class="badge danger">超出租期</span>
          </td>
          <td>{{ row['占用状态'] }}</td>
          <td>{{ row['凭证编号'] || '—' }}</td>
          <td>{{ row['申请方'] || '—' }}</td>
          <td>{{ row['可签认人'] || '—' }}</td>
          <td>
            {{ row['可办状态'] || row['可排期'] }}
            <span v-if="row['相交占用']" class="hint">相交：{{ row['相交占用'] }}</span>
          </td>
          <td class="row-actions">
            <button
              class="link"
              type="button"
              :disabled="row['可排期'] === '否'"
              :data-testid="`reserve-${row.id}`"
              @click="submit(row, '保留')"
            >
              保留
            </button>
            <button
              class="link"
              type="button"
              :disabled="row['可排期'] === '否'"
              :data-testid="`sign-request-${row.id}`"
              @click="submit(row, '签认')"
            >
              发起签认
            </button>
            <button
              v-if="row['占用状态'] !== '已失效'"
              class="link"
              type="button"
              :data-testid="`expire-${row.id}`"
              @click="markExpired(row)"
            >
              标记占用失效
            </button>
          </td>
        </tr>
        <tr v-if="!segments.length">
          <td colspan="10" class="empty-state">没有符合条件的可排航段</td>
        </tr>
      </tbody>
    </table>

    <section class="request-panel">
      <header class="lease-head">
        <div>
          <h3>航段办理结果</h3>
          <p class="page-desc">
            用待处理号查询保留、候补、撤销与签认结果；调度可在此核对当前谁能凭有效凭证确认航次。
          </p>
        </div>
        <form class="ticket-query" @submit.prevent="queryTicket">
          <label class="filter-item">
            <span>待处理号</span>
            <input v-model="ticket" data-testid="ticket-input" placeholder="REQ-..." />
          </label>
          <button class="btn" data-testid="ticket-query" type="submit">查询办理结果</button>
        </form>
      </header>

      <table class="data-table">
        <thead>
          <tr>
            <th>待处理号</th>
            <th>请求类型</th>
            <th>申请方</th>
            <th>航段</th>
            <th>状态</th>
            <th>可签认人</th>
            <th>凭证是否有效</th>
            <th>办理结果</th>
            <th>调度/申请人操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in requests"
            :key="row.id"
            :data-testid="`request-row-${row['待处理号']}`"
            :data-status="row.status"
          >
            <td>{{ row['待处理号'] }}</td>
            <td>{{ row['请求类型'] }}</td>
            <td>{{ row['申请方'] }}</td>
            <td>{{ row['航段编号'] }}（{{ row['航段时段'] || '—' }}）</td>
            <td>{{ row.status }}</td>
            <td>{{ row['可签认人'] || '—' }}</td>
            <td>{{ row['凭证是否有效'] || '—' }}</td>
            <td>
              {{ row['办理结果'] || '—' }}
              <span v-if="row['不能签认原因']" class="hint">{{ row['不能签认原因'] }}</span>
            </td>
            <td class="row-actions">
              <button
                class="link"
                type="button"
                :data-testid="`cancel-${row['待处理号']}`"
                @click="cancel(row)"
              >
                撤销
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`respond-${row['待处理号']}`"
                @click="respond(row, true)"
              >
                同意撤销
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`reissue-${row['待处理号']}`"
                @click="reissue(row)"
              >
                重发签认
              </button>
              <button
                class="link"
                type="button"
                :data-testid="`confirm-${row['待处理号']}`"
                @click="confirm(row)"
              >
                凭凭证签认航次
              </button>
            </td>
          </tr>
          <tr v-if="!requests.length">
            <td colspan="9" class="empty-state">暂无办理记录，先对航段提交保留或签认请求</td>
          </tr>
        </tbody>
      </table>

      <div class="sign-fields">
        <label class="filter-item">
          <span>签认航次编号</span>
          <input v-model="voyageId" data-testid="sign-voyage" placeholder="例如 5" />
        </label>
        <p class="hint">
          签认会核对实际船、实际时段与航段凭证；晚到的一次签认不得占用相交的船期。
        </p>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  cancelSegmentRequest,
  expireSegment,
  loadRequestByTicket,
  loadRequestHistory,
  respondSegmentCancel,
  searchSegments,
  signSegmentRequest,
  submitSegmentRequest,
} from '@/api/charter-segment'
import { MODULE_BY_KEY } from '@/data/modules'
import type { CharterRequestRow, CharterSegment } from '@/data/charter-segment'

const meta = MODULE_BY_KEY.get('charter_segment')!
const segmentStatuses = ['可租', '保留中', '已签认', '已失效']

const query = ref({
  航次编号: '',
  租用船舶: '',
  可租时段起: '',
  可租时段止: '',
  占用状态: '',
  包含超期: false,
})
const applicant = ref('')
const ticket = ref('')
const voyageId = ref('')
const segments = ref<CharterSegment[]>([])
const requests = ref<CharterRequestRow[]>([])
const errorMessage = ref('')
const infoMessage = ref('')

const segmentStats = computed(() => [
  { label: '可排航段', value: segments.value.length },
  { label: '保留中', value: segments.value.filter((row) => row['占用状态'] === '保留中').length },
  { label: '已签认', value: segments.value.filter((row) => row['占用状态'] === '已签认').length },
])

function resetQuery() {
  query.value = { 航次编号: '', 租用船舶: '', 可租时段起: '', 可租时段止: '', 占用状态: '', 包含超期: false }
  void reloadSegments()
}

async function reloadSegments() {
  errorMessage.value = ''
  try {
    const payload = await searchSegments({
      ...query.value,
      申请方: applicant.value,
      包含超期: query.value.包含超期,
    })
    segments.value = payload.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '可租航段检索失败'
  }
}

async function reloadRequests() {
  try {
    const payload = await loadRequestHistory({ 申请方: applicant.value })
    requests.value = payload.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '办理结果读取失败'
  }
}

async function reloadAll() {
  infoMessage.value = ''
  await Promise.all([reloadSegments(), reloadRequests()])
}

function requireApplicant(): string {
  const name = applicant.value.trim()
  if (!name) {
    errorMessage.value = '请先填写申请方，用于核对谁能凭航段凭证签认'
  }
  return name
}

async function submit(row: CharterSegment, requestType: string) {
  const name = requireApplicant()
  if (!name) return
  errorMessage.value = ''
  infoMessage.value = ''
  try {
    const result = await submitSegmentRequest({
      航段编号: row.id,
      请求类型: requestType,
      申请方: name,
      航次编号: voyageId.value || '',
    })
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = `${result.message}`
    if (result['待处理号']) ticket.value = result['待处理号']
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '航段请求提交失败'
  }
}

async function queryTicket() {
  errorMessage.value = ''
  infoMessage.value = ''
  const wanted = ticket.value.trim()
  if (!wanted) {
    errorMessage.value = '请输入待处理号'
    return
  }
  try {
    const result = await loadRequestByTicket(wanted, applicant.value.trim())
    if (!result.ok) throw new Error(result.message || '待处理号不存在')
    requests.value = result.items
    infoMessage.value = result.message || ''
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '待处理号查询失败'
  }
}

async function cancel(row: CharterRequestRow) {
  const name = row['申请方']
  errorMessage.value = ''
  try {
    const result = await cancelSegmentRequest(row['待处理号'], name)
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '撤销申请失败'
  }
}

async function respond(row: CharterRequestRow, approve: boolean) {
  errorMessage.value = ''
  try {
    const result = await respondSegmentCancel(row['待处理号'], approve)
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '撤销回应失败'
  }
}

async function reissue(row: CharterRequestRow) {
  const name = row['申请方']
  errorMessage.value = ''
  try {
    const result = await submitSegmentRequest({
      航段编号: row['航段编号'],
      请求类型: '签认',
      申请方: name,
      原待处理号: row['待处理号'],
      航次编号: voyageId.value || '',
    })
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    if (result['待处理号']) ticket.value = result['待处理号']
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '重新发出签认请求失败'
  }
}

async function confirm(row: CharterRequestRow) {
  const wanted = voyageId.value.trim()
  if (!wanted) {
    errorMessage.value = '请先填写签认航次编号'
    return
  }
  errorMessage.value = ''
  try {
    const result = await signSegmentRequest(row['待处理号'], row['申请方'], wanted)
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '航次签认失败'
  }
}

async function markExpired(row: CharterSegment) {
  errorMessage.value = ''
  try {
    const result = await expireSegment(row.id)
    if (!result.ok) throw new Error(result.message)
    infoMessage.value = result.message
    await reloadAll()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '占用失效操作失败'
  }
}

onMounted(reloadAll)
</script>

<style scoped>
.hint { display: block; color: var(--muted); font-size: 12px; margin-top: 2px; }
.badge { margin-left: 4px; padding: 0 4px; border-radius: 4px; font-size: 11px; }
.badge.danger { background: #fee4e2; color: #b42318; }
.info-text { color: #067647; font-size: 12px; margin: 4px 0; }
.checkbox-item { flex-direction: row; align-items: center; gap: 6px; }
.ticket-query { display: flex; gap: 8px; align-items: flex-end; }
.request-panel { margin-top: 20px; }
.sign-fields { display: flex; gap: 12px; align-items: flex-end; margin-top: 8px; }
</style>
