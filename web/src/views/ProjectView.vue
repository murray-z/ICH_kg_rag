<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'

import NodeDetailCard from '../components/NodeDetail.vue'
import { api, type NodeDetail } from '../api'

const route = useRoute()
const router = useRouter()

const detail = ref<NodeDetail | null>(null)
const loading = ref(false)
const error = ref('')

async function load(id: string) {
  loading.value = true
  error.value = ''
  try {
    detail.value = await api.node(id)
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : '节点加载失败'
  } finally {
    loading.value = false
  }
}

function ask(name: string) {
  const isProject = detail.value?.type === '非遗项目' || detail.value?.type === '子项'
  const question = isProject ? `《${name}》属于哪一类非物质文化遗产？` : `请介绍${name}的相关非遗信息`
  router.push({ path: '/chat', query: { q: question } })
}

function openNode(id: string) {
  router.push(`/project/${id}`)
}

onMounted(() => load(String(route.params.id)))

watch(
  () => route.params.id,
  (id) => {
    if (id) load(String(id))
  },
)
</script>

<template>
  <div class="page">
    <div class="breadcrumb">
      <RouterLink to="/">首页</RouterLink>
      <span>/</span>
      <RouterLink to="/explore">图谱浏览</RouterLink>
      <span>/</span>
      <span>{{ detail?.label || '节点详情' }}</span>
    </div>

    <div v-if="loading" class="loading">正在读取节点…</div>
    <div v-else-if="error" class="error">{{ error }}</div>

    <template v-else-if="detail">
      <div class="page-head">
        <div>
          <p class="eyebrow">{{ detail.type }}<template v-if="detail.level"> · {{ detail.level }}</template></p>
          <h1>{{ detail.label }}</h1>
          <p class="lead">
            属性来自公开名录与清洗产物；每条关系保留来源文件、来源字段与证据文本，可在图谱中继续展开。
          </p>
        </div>
        <div class="detail-actions">
          <button class="button button-primary" type="button" @click="ask(detail.label)">以此节点提问</button>
          <RouterLink class="button" :to="{ path: '/explore', query: { focus: detail.id } }">在图谱中查看</RouterLink>
        </div>
      </div>

      <div class="detail-page">
        <section class="panel">
          <NodeDetailCard
            :detail="detail"
            @ask="ask"
            @expand="openNode"
            @select="openNode"
          />
        </section>

        <aside class="panel">
          <div class="section-title">
            <h2>来源与证据</h2>
            <p>{{ detail.relations.length }} 条关系</p>
          </div>
          <div class="evidence-panel">
            <div v-for="relation in detail.relations" :key="relation.edge_id" class="evidence-item">
              <h4>{{ relation.relation }} · {{ relation.other_name }}</h4>
              <p>{{ relation.other_type }}<template v-if="relation.relation_class === 'candidate'"> · 候选待核验</template></p>
              <p v-if="relation.evidence">{{ relation.evidence }}</p>
              <div class="detail-actions" style="margin-top: 8px">
                <button class="button button-sm" type="button" @click="openNode(relation.other_id)">查看节点</button>
                <a
                  v-if="relation.source_url"
                  class="button button-sm"
                  :href="relation.source_url"
                  target="_blank"
                  rel="noreferrer"
                >
                  打开来源
                </a>
              </div>
            </div>
            <div v-if="!detail.relations.length" class="empty">暂无关联关系</div>
          </div>
        </aside>
      </div>
    </template>
  </div>
</template>
