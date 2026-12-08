<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { api, type Stats } from '../api'

const stats = ref<Stats | null>(null)
const error = ref('')

const scenes = [
  {
    kicker: '金牛道 · 关隘',
    title: '剑门关',
    desc: '以关隘为入口，浏览蜀道沿线的非遗项目、传承人与历史叙事。',
    line: '金牛道',
  },
  {
    kicker: '金牛道 · 古柏群',
    title: '翠云廊',
    desc: '沿古柏群查看线路节点与周边非遗，理解线性遗产的连续性。',
    line: '金牛道',
  },
  {
    kicker: '金牛道 · 古城',
    title: '昭化古城',
    desc: '从古城空间出发，串联民俗活动、传统技艺与地方传说。',
    line: '金牛道',
  },
]

const lines = ['金牛道', '米仓道', '阴平道', '荔枝道']

const samples = [
  '《剑门豆腐制作技艺》属于哪一类非物质文化遗产？',
  '省级非遗项目有哪些对应国家级项目？',
  '四川省广元市共有多少项国家级非物质文化遗产代表性项目？',
  '非遗项目《麻柳刺绣》属于蜀道哪条线路？',
]

onMounted(async () => {
  try {
    stats.value = await api.stats()
  } catch (exc) {
    error.value = exc instanceof Error ? exc.message : '统计信息加载失败'
  }
})
</script>

<template>
  <div class="page">
    <section class="hero">
      <div class="hero-copy">
        <p class="eyebrow">天府文化 · 蜀道非遗</p>
        <h1>让蜀道非遗<br />可浏览、可追问、可溯源</h1>
        <p class="lead">
          以“点—线—面”组织蜀道非遗知识：关隘与项目是点，金牛道、米仓道、阴平道、荔枝道是线，
          文化生态区是面。问答结果逐条附引用，点击即可回到图谱与公开来源。
        </p>
        <div class="hero-actions">
          <RouterLink class="button button-primary" to="/explore">浏览知识图谱</RouterLink>
          <RouterLink class="button" to="/chat">开始图谱问答</RouterLink>
        </div>
        <div class="hero-stats">
          <div class="stat-card">
            <span class="stat-value">{{ stats?.nodes?.toLocaleString() ?? '—' }}</span>
            <span class="stat-label">图谱节点</span>
          </div>
          <div class="stat-card">
            <span class="stat-value">{{ stats?.edges?.toLocaleString() ?? '—' }}</span>
            <span class="stat-label">关系边</span>
          </div>
          <div class="stat-card">
            <span class="stat-value">{{ stats?.corridor_projects ?? '—' }}</span>
            <span class="stat-label">蜀道走廊项目</span>
          </div>
          <div class="stat-card">
            <span class="stat-value">{{ stats?.inheritors?.toLocaleString() ?? '—' }}</span>
            <span class="stat-label">传承人</span>
          </div>
        </div>
        <p v-if="error" class="error">{{ error }}</p>
      </div>

      <aside class="hero-aside">
        <div class="panel">
          <p class="eyebrow">从哪里开始</p>
          <h2>三个场景入口</h2>
          <p class="muted">
            面向导览与研学：先看线路，再看项目，最后追问证据。每个节点都保留来源与置信度。
          </p>
          <div class="detail-actions" style="margin-top: 12px">
            <RouterLink class="button button-sm" to="/explore?layer=line">线路总览</RouterLink>
            <RouterLink class="button button-sm" to="/explore?layer=project">走廊项目</RouterLink>
            <RouterLink class="button button-sm" to="/explore?layer=region">市域分布</RouterLink>
          </div>
        </div>
        <div class="panel">
          <p class="eyebrow">四条蜀道</p>
          <div class="detail-actions">
            <RouterLink
              v-for="line in lines"
              :key="line"
              class="button button-sm"
              :to="{ path: '/explore', query: { line } }"
            >
              {{ line }}
            </RouterLink>
          </div>
          <p class="muted" style="margin-bottom: 0">
            共 {{ stats?.line_nodes ?? '—' }} 个线路节点，覆盖关隘、驿铺、栈道段、古柏群与渡口。
          </p>
        </div>
      </aside>
    </section>

    <section>
      <div class="section-title">
        <h2>场景入口</h2>
        <p>从具体地点进入图谱，再沿关系追问</p>
      </div>
      <div class="scene-grid">
        <RouterLink v-for="scene in scenes" :key="scene.title" class="scene-card" :to="{ path: '/explore', query: { line: scene.line } }">
          <span class="scene-kicker">{{ scene.kicker }}</span>
          <h3>{{ scene.title }}</h3>
          <p>{{ scene.desc }}</p>
        </RouterLink>
      </div>
    </section>

    <section class="panel">
      <div class="section-title">
        <h2>可以这样问</h2>
        <p>答案附引用，可点击定位到证据节点</p>
      </div>
      <div class="detail-actions">
        <RouterLink
          v-for="sample in samples"
          :key="sample"
          class="button button-sm"
          :to="{ path: '/chat', query: { q: sample } }"
        >
          {{ sample }}
        </RouterLink>
      </div>
    </section>

    <section class="scene-grid">
      <div class="panel">
        <p class="eyebrow">双路召回</p>
        <h3>图谱事实 + 文本证据</h3>
        <p class="muted">
          图谱通道回答类别、批次、传承人、线路等结构化问题；文本通道用 BM25 检索项目正文，
          两路证据经 RRF 融合。
        </p>
      </div>
      <div class="panel">
        <p class="eyebrow">可溯源</p>
        <h3>每条答案都有引用</h3>
        <p class="muted">
          引用带实体 ID、来源文件、来源字段与来源链接；图谱中的候选关系以虚线显示，默认隐藏。
        </p>
      </div>
      <div class="panel">
        <p class="eyebrow">可复现</p>
        <h3>离线运行与固定评测</h3>
        <p class="muted">
          管线不依赖外部模型服务；435 题评测集覆盖 10 类题型，引用率与证据实体定位率均为 100%。
        </p>
      </div>
    </section>
  </div>
</template>
