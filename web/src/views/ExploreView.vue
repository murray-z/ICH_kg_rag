<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import GraphCanvas from '../components/GraphCanvas.vue'
import NodeDetailCard from '../components/NodeDetail.vue'
import { api, type GraphNode, type NodeDetail, type Overview } from '../api'

type Layer = 'line' | 'project' | 'region'

const route = useRoute()
const router = useRouter()

const layer = ref<Layer>((route.query.layer as Layer) || 'line')
const line = ref(String(route.query.line || ''))
const focusId = ref(String(route.query.focus || ''))
const showCandidates = ref(false)
const graph = ref<Overview>({ layer: 'line', line: '', nodes: [], edges: [] })
const loading = ref(false)
const error = ref('')
const detail = ref<NodeDetail | null>(null)
const detailLoading = ref(false)
const graphRef = ref<InstanceType<typeof GraphCanvas> | null>(null)

const query = ref(String(route.query.q || ''))
const searchResults = ref<GraphNode[]>([])
const searchTimer = ref<number | null>(null)

const lines = ['金牛道', '米仓道', '阴平道', '荔枝道']

const layerLabel = computed(
  () => ({ line: '线路总览', project: '走廊项目', region: '市域分布' })[layer.value],
)

const searchDetail = computed(() => detail.value)

function syncUrl() {
  router.replace({
    query: {
      layer: layer.value,
      line: line.value || undefined,
      focus: focusId.value || undefined,
      q: query.value || undefined,
    },
  })
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    graph.value = await api.overview(layer.value, line.value)
    if (focusId.value) graphRef.value?.focusNode(focusId.value)
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : '图谱加载失败'
  } finally {
    loading.value = false
  }
}

function merge(payload: { nodes: GraphNode[]; edges: Overview['edges'] }) {
  const nodeIds = new Set(graph.value.nodes.map((node) => node.id))
  const edgeIds = new Set(graph.value.edges.map((edge) => edge.id))
  graph.value = {
    ...graph.value,
    nodes: [...graph.value.nodes, ...payload.nodes.filter((node) => !nodeIds.has(node.id))],
    edges: [...graph.value.edges, ...payload.edges.filter((edge) => !edgeIds.has(edge.id))],
  }
}

async function selectNode(id: string | null) {
  if (!id) {
    detail.value = null
    focusId.value = ''
    syncUrl()
    return
  }
  focusId.value = id
  syncUrl()
  detailLoading.value = true
  try {
    const [node, neighbour] = await Promise.all([api.node(id), api.neighbors(id, 1, 40)])
    detail.value = node
    merge(neighbour)
    graphRef.value?.focusNode(id)
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : '节点加载失败'
  } finally {
    detailLoading.value = false
  }
}

async function expandNode(id: string) {
  try {
    const neighbour = await api.neighbors(id, 1, 90)
    merge(neighbour)
    graphRef.value?.focusNode(id)
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : '邻居加载失败'
  }
}

function setLayer(next: Layer) {
  layer.value = next
  focusId.value = ''
  detail.value = null
  syncUrl()
  load()
}

function setLine(next: string) {
  line.value = next
  focusId.value = ''
  detail.value = null
  syncUrl()
  load()
}

function askNode(name: string) {
  const isProject = detail.value?.type === '非遗项目' || detail.value?.type === '子项'
  const question = isProject
    ? `《${name}》属于哪一类非物质文化遗产？`
    : `请介绍${name}的相关非遗信息`
  router.push({ path: '/chat', query: { q: question } })
}

function scheduleSearch() {
  if (searchTimer.value) window.clearTimeout(searchTimer.value)
  const value = query.value.trim()
  if (!value) {
    searchResults.value = []
    return
  }
  searchTimer.value = window.setTimeout(async () => {
    try {
      const result = await api.search(value, 12)
      searchResults.value = result.results
    } catch {
      searchResults.value = []
    }
  }, 220)
}

watch(query, scheduleSearch)

watch(
  () => route.query.focus,
  (value) => {
    const id = String(value || '')
    if (id && id !== focusId.value) selectNode(id)
  },
)

onMounted(() => {
  load()
  if (focusId.value) selectNode(focusId.value)
})
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <p class="eyebrow">知识图谱浏览</p>
        <h1>{{ layerLabel }}</h1>
        <p class="lead">
          点选节点查看属性与来源；展开邻居沿关系追问。虚线为候选关系，默认隐藏。
        </p>
      </div>
      <div class="detail-actions">
        <div class="tabs">
          <button class="tab" :class="{ active: layer === 'line' }" @click="setLayer('line')">线路</button>
          <button class="tab" :class="{ active: layer === 'project' }" @click="setLayer('project')">项目</button>
          <button class="tab" :class="{ active: layer === 'region' }" @click="setLayer('region')">市域</button>
        </div>
      </div>
    </div>

    <div class="explore-layout">
      <aside class="panel filter-panel">
        <div class="filter-group">
          <label for="node-search">搜索节点</label>
          <input
            id="node-search"
            v-model="query"
            class="input"
            type="search"
            placeholder="项目、传承人、线路节点"
          />
          <div v-if="searchResults.length" class="search-results">
            <div
              v-for="result in searchResults"
              :key="result.id"
              class="search-item"
              @click="selectNode(result.id)"
            >
              {{ result.label }}
              <small>{{ result.type }}<template v-if="result.level"> · {{ result.level }}</template></small>
            </div>
          </div>
        </div>

        <div class="filter-group">
          <label for="line-filter">蜀道线路</label>
          <select id="line-filter" class="select" :value="line" @change="setLine(($event.target as HTMLSelectElement).value)">
            <option value="">全部线路</option>
            <option v-for="item in lines" :key="item" :value="item">{{ item }}</option>
          </select>
        </div>

        <div class="filter-group">
          <label>显示选项</label>
          <label class="muted" style="display: flex; align-items: center; gap: 6px; text-transform: none">
            <input v-model="showCandidates" type="checkbox" />
            显示候选关系
          </label>
        </div>

        <div class="filter-group">
          <label>图层说明</label>
          <p class="muted" style="margin: 0; font-size: 12px">
            线路：4 条蜀道与 28 个线路节点；项目：走廊 358 个项目；市域：按地级市聚合项目数。
          </p>
        </div>

        <div class="filter-group">
          <label>快速入口</label>
          <div class="detail-actions">
            <RouterLink class="button button-sm" to="/chat">去问答</RouterLink>
            <button class="button button-sm" @click="graphRef?.fit()">适应画布</button>
          </div>
        </div>
      </aside>

      <section class="graph-panel">
        <div class="graph-toolbar">
          <button title="放大" @click="graphRef?.zoomIn()">+</button>
          <button title="缩小" @click="graphRef?.zoomOut()">−</button>
          <button title="适应" @click="graphRef?.fit()">□</button>
        </div>
        <GraphCanvas
          v-if="graph.nodes.length"
          ref="graphRef"
          :nodes="graph.nodes"
          :edges="graph.edges"
          :focus-id="focusId"
          :show-candidates="showCandidates"
          @select="selectNode"
        />
        <div v-if="loading" class="graph-empty">正在加载图谱…</div>
        <div v-else-if="error" class="graph-empty">{{ error }}</div>
        <div v-else-if="!graph.nodes.length" class="graph-empty">该图层暂无数据</div>
        <div class="graph-legend">
          <span><i class="legend-dot" style="background: #3f4a44" />天府文化</span>
          <span><i class="legend-dot" style="background: #2f6b5f" />蜀道线路</span>
          <span><i class="legend-dot" style="background: #b98a3b" />线路节点</span>
          <span><i class="legend-dot" style="background: #8b3a2f" />非遗项目</span>
          <span>— 事实关系</span>
          <span style="border-top: 1px dashed #b98a3b; width: 18px" />候选关系
        </div>
      </section>

      <NodeDetailCard
        :detail="searchDetail"
        :loading="detailLoading"
        @ask="askNode"
        @expand="expandNode"
        @select="selectNode"
      />
    </div>
  </div>
</template>
