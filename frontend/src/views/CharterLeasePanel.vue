<template>
  <section class="lease-panel" data-testid="lease-segment-panel">
    <header class="lease-head">
      <div>
        <h3>租约可用航段表</h3>
        <p class="page-desc">
          按预计返航日筛掉晚于退租日的候选；超出租期的航段不能取得正式排期。
        </p>
      </div>
      <label class="filter-item">
        <span>合约编号</span>
        <select v-model.number="contractId" data-testid="lease-contract" @change="reload">
          <option v-for="item in contracts" :key="item.id" :value="item.id">
            {{ item.id }} · {{ item['租用船舶'] }}（退租 {{ item['退租日期'] }}）
          </option>
        </select>
      </label>
    </header>

    <p v-if="message" class="lease-message" data-testid="lease-message">{{ message }}</p>

    <table class="data-table">
      <thead>
        <tr>
          <th>航段</th>
          <th>可租时段</th>
          <th>预计返航</th>
          <th>退租日期</th>
          <th>占用状态</th>
          <th>凭证编号</th>
          <th>申请方</th>
          <th>可签认人</th>
          <th>关联航次</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in items" :key="row.id" :data-testid="`lease-segment-${row.id}`" :data-status="row['占用状态']">
          <td>{{ row.id }}</td>
          <td>{{ row['可租时段起'] }} 至 {{ row['可租时段止'] }}</td>
          <td>{{ row['预计返航'] }}</td>
          <td>{{ row['退租日期'] }}</td>
          <td>{{ row['占用状态'] }}</td>
          <td>{{ row['凭证编号'] || '—' }}</td>
          <td>{{ row['申请方'] || '—' }}</td>
          <td>{{ row['可签认人'] || '—' }}</td>
          <td>{{ row['关联航次'] || '—' }}</td>
        </tr>
        <tr v-if="!items.length">
          <td colspan="9" class="empty-state">该合约暂无落在租期内的可用航段</td>
        </tr>
      </tbody>
    </table>

    <details v-if="filtered.length" class="lease-filtered" data-testid="lease-filtered">
      <summary>已按退租日筛掉 {{ filtered.length }} 条候选（仍可在检索中查看，但不能排期）</summary>
      <ul>
        <li v-for="row in filtered" :key="row.id">
          航段 {{ row.id }}：{{ row['可租时段起'] }} 至 {{ row['可租时段止'] }}；
          {{ row['不可用原因'] }}
        </li>
      </ul>
    </details>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import { loadLeaseSegments } from '@/api/charter-segment'
import type { CharterSegment, EntryRow } from '@/data/types'

const contracts = ref<EntryRow[]>([])
const contractId = ref(0)
const items = ref<CharterSegment[]>([])
const filtered = ref<CharterSegment[]>([])
const message = ref('')

async function loadContracts() {
  const payload = await listEntries('charter', {}, 1, 200)
  contracts.value = payload.items
  const signed = payload.items.find((row) => row.status === '已签认')
  contractId.value = Number((signed ?? payload.items[0] ?? { id: 0 }).id)
}

async function reload() {
  if (!contractId.value) return
  try {
    const payload = await loadLeaseSegments(contractId.value)
    items.value = payload.items
    filtered.value = payload.filtered
    message.value = payload.message
  } catch (error) {
    message.value = error instanceof Error ? error.message : '租约可用航段读取失败'
  }
}

onMounted(async () => {
  await loadContracts()
  await reload()
})
</script>

<style scoped>
.lease-panel { margin: 16px 0; }
.lease-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.lease-message { color: var(--muted); font-size: 12px; margin: 6px 0; }
.lease-filtered { margin-top: 8px; font-size: 12px; color: var(--muted); }
.lease-filtered li { margin: 2px 0; }
</style>
