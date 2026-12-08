<script setup lang="ts">
import { computed } from 'vue'

import type { NodeDetail } from '../api'

const props = defineProps<{
  detail: NodeDetail | null
  loading?: boolean
}>()

const emit = defineEmits<{
  ask: [name: string]
  expand: [id: string]
  select: [id: string]
}>()

const ATTRIBUTE_LABELS: Record<string, string> = {
  node_type: '类型',
  level: '级别',
  category: '类别',
  batch: '批次',
  batch_year: '公布年份',
  code: '编号',
  province: '省',
  city: '市',
  county: '县区',
  source_quality: '来源质量',
  confidence: '置信度',
  source_file: '来源文件',
  source_id: '来源 ID',
  source_url: '来源链接',
  has_content: '有正文',
  openkg_id: 'OpenKG ID',
  regions: '申报地区',
  shudao_lines: '蜀道线路',
  item_count: '子项数',
  inheritor_count: '传承人数',
}

const rows = computed(() => {
  if (!props.detail) return []
  return Object.entries(props.detail.attributes)
    .filter(([, value]) => value !== '' && value !== null && value !== undefined)
    .map(([key, value]) => ({
      key,
      label: ATTRIBUTE_LABELS[key] || key,
      value: formatValue(value),
      link: typeof value === 'string' && value.startsWith('http') ? value : '',
    }))
})

function formatValue(value: unknown): string {
  if (Array.isArray(value)) {
    return value
      .map((item) => (typeof item === 'object' && item !== null ? Object.values(item).filter(Boolean).join('') : String(item)))
      .join('、')
  }
  if (typeof value === 'object' && value !== null) return JSON.stringify(value)
  return String(value)
}

function askProject() {
  if (props.detail) emit('ask', props.detail.label)
}
</script>

<template>
  <div class="detail-panel">
    <div v-if="loading" class="loading">正在读取节点…</div>
    <div v-else-if="!detail" class="empty">
      <p>点击左侧图谱中的节点，查看属性、来源与关联关系。</p>
      <p class="muted">实线为事实关系，虚线为候选关系。</p>
    </div>
    <template v-else>
      <div class="detail-title">
        <h2>{{ detail.label }}</h2>
        <div class="detail-actions">
          <span class="badge badge-rust">{{ detail.type }}</span>
          <span v-if="detail.level" class="badge badge-jade">{{ detail.level }}</span>
          <span v-if="detail.category" class="badge">{{ detail.category }}</span>
        </div>
      </div>

      <div class="detail-actions">
        <button class="button button-sm button-primary" @click="askProject">以此节点提问</button>
        <button class="button button-sm" @click="emit('expand', detail.id)">展开邻居</button>
        <RouterLink class="button button-sm" :to="`/project/${detail.id}`">独立页打开</RouterLink>
      </div>

      <section>
        <h3>属性</h3>
        <ul class="attribute-list">
          <li v-for="row in rows" :key="row.key">
            <span>{{ row.label }}</span>
            <span>
              <a v-if="row.link" :href="row.link" target="_blank" rel="noreferrer">{{ row.value }}</a>
              <template v-else>{{ row.value }}</template>
            </span>
          </li>
        </ul>
      </section>

      <section>
        <h3>关联关系 <small class="muted">（{{ detail.relations.length }}）</small></h3>
        <div class="relation-list">
          <div
            v-for="relation in detail.relations"
            :key="relation.edge_id"
            class="relation-item"
            @click="emit('select', relation.other_id)"
          >
            <div>
              <strong>{{ relation.other_name }}</strong>
              <span class="muted"> · {{ relation.other_type }}</span>
            </div>
            <div class="relation-meta">
              <span class="badge" :class="{ 'badge-rust': relation.relation_class === 'candidate' }">
                {{ relation.relation }}
              </span>
              <span v-if="relation.relation_class === 'candidate'">候选待核验</span>
              <span v-if="relation.evidence">{{ relation.evidence.slice(0, 40) }}</span>
            </div>
          </div>
          <div v-if="!detail.relations.length" class="empty">暂无关联关系</div>
        </div>
      </section>
    </template>
  </div>
</template>
