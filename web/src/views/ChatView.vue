<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { api, type ChatAnswer, type Citation } from '../api'

interface ChatMessage {
  role: 'user' | 'assistant'
  text: string
  answer?: ChatAnswer
}

const route = useRoute()
const router = useRouter()

const input = ref('')
const loading = ref(false)
const messages = ref<ChatMessage[]>([])
const selected = ref<Citation | null>(null)
const logRef = ref<HTMLDivElement | null>(null)
const lastAutoQuery = ref('')

const samples = [
  '介绍一下武都高山戏',
  '剑门豆腐制作技艺归到哪个门类？',
  '非遗项目《麻柳刺绣》属于蜀道哪条线路？',
  '四川省广元市共有多少项国家级非物质文化遗产代表性项目？',
]

const currentAnswer = computed(() => {
  for (let index = messages.value.length - 1; index >= 0; index -= 1) {
    const message = messages.value[index]
    if (message.role === 'assistant' && message.answer) return message.answer
  }
  return null
})

function segments(text: string): Array<{ text: string; label?: string }> {
  return text
    .split(/(\[C\d+\])/g)
    .filter(Boolean)
    .map((part) => {
      const match = part.match(/^\[(C\d+)\]$/)
      return match ? { text: part, label: match[1] } : { text: part }
    })
}

function citationFor(label: string, answer?: ChatAnswer): Citation | undefined {
  return (answer ?? currentAnswer.value)?.citations.find((citation) => citation.label === label)
}

function choose(label: string, answer?: ChatAnswer) {
  const citation = citationFor(label, answer)
  if (citation) selected.value = citation
}

function scrollToBottom() {
  nextTick(() => {
    logRef.value?.scrollTo({ top: logRef.value.scrollHeight, behavior: 'smooth' })
  })
}

async function send(question?: string) {
  const text = (question ?? input.value).trim()
  if (!text || loading.value) return
  input.value = ''
  selected.value = null
  messages.value.push({ role: 'user', text })
  scrollToBottom()
  loading.value = true
  try {
    const answer = await api.chat(text)
    messages.value.push({ role: 'assistant', text: answer.answer, answer })
    if (answer.citations.length) selected.value = answer.citations[0]
  } catch (exc) {
    messages.value.push({
      role: 'assistant',
      text: exc instanceof Error ? `请求失败：${exc.message}` : '请求失败，请检查后端服务。',
    })
  } finally {
    loading.value = false
    scrollToBottom()
  }
}

function openInGraph(citation: Citation) {
  router.push({ path: '/explore', query: { focus: citation.entity_id } })
}

function autoAsk() {
  const value = String(route.query.q || '').trim()
  if (value && value !== lastAutoQuery.value) {
    lastAutoQuery.value = value
    send(value)
  }
}

watch(
  () => route.query.q,
  () => autoAsk(),
)

onMounted(() => {
  autoAsk()
})
</script>

<template>
  <div class="page">
    <div class="page-head">
      <div>
        <p class="eyebrow">图谱增强问答</p>
        <h1>根据图谱与公开文本作答</h1>
        <p class="lead">
          答案逐条附引用；点击答案中的 C1、C2 可查看证据实体、来源字段与原文。证据不足时系统会拒答。
        </p>
      </div>
      <div class="detail-actions">
        <span class="badge badge-jade">图谱事实</span>
        <span class="badge">BM25 文本</span>
        <span class="badge badge-jade">Qwen 生成</span>
      </div>
    </div>

    <div class="chat-layout">
      <section class="panel chat-main">
        <div ref="logRef" class="chat-log">
          <div v-if="!messages.length" class="empty">
            <p>从下面的示例开始，或直接输入项目名、传承人、线路节点。</p>
            <p class="muted">例如：“《剑门豆腐制作技艺》属于哪一类非物质文化遗产？”</p>
          </div>
          <div
            v-for="(message, index) in messages"
            :key="index"
            class="message"
            :class="[message.role, { refused: message.answer?.refused }]"
          >
            <span class="message-meta">
              {{ message.role === 'user' ? '你' : '图谱问答' }}
              <template v-if="message.answer">
                · {{ message.answer.question_type }} · {{ Math.round(message.answer.latency_ms) }} ms
              </template>
            </span>
            <div class="bubble">
              <template v-if="message.answer">
                <template v-for="(segment, segIndex) in segments(message.answer.answer)" :key="segIndex">
                  <button
                    v-if="segment.label"
                    class="citation-chip"
                    type="button"
                    @click="choose(segment.label, message.answer)"
                  >
                    {{ segment.label }}
                  </button>
                  <template v-else>{{ segment.text }}</template>
                </template>
                <div class="answer-actions">
                  <span v-if="message.answer.refused" class="badge badge-rust">证据不足，已拒答</span>
                  <span v-else-if="message.answer.verified" class="badge badge-jade">自检通过</span>
                  <span class="badge" :class="message.answer.generator === 'llm' ? 'badge-jade' : ''">
                    {{ message.answer.generator === 'llm' ? '大模型生成' : '规则作答' }}
                  </span>
                  <span class="badge">引用 {{ message.answer.citations.length }} 条</span>
                  <span v-if="message.answer.citations.length" class="badge">置信度 {{ message.answer.confidence.toFixed(2) }}</span>
                </div>
                <p v-if="message.answer.explanation" class="muted" style="margin: 8px 0 0">
                  <template v-for="(segment, segIndex) in segments(message.answer.explanation)" :key="segIndex">
                    <button
                      v-if="segment.label"
                      class="citation-chip"
                      type="button"
                      @click="choose(segment.label, message.answer)"
                    >
                      {{ segment.label }}
                    </button>
                    <template v-else>{{ segment.text }}</template>
                  </template>
                </p>
              </template>
              <template v-else>{{ message.text }}</template>
            </div>
          </div>
          <div v-if="loading" class="message assistant">
            <span class="message-meta">图谱问答</span>
            <div class="bubble">正在检索图谱子图与文本证据…</div>
          </div>
        </div>

        <div class="chat-samples">
          <button v-for="sample in samples" :key="sample" type="button" @click="send(sample)">
            {{ sample }}
          </button>
        </div>

        <form class="chat-composer" @submit.prevent="send()">
          <input
            v-model="input"
            class="input"
            type="text"
            placeholder="输入关于蜀道非遗的问题…"
            :disabled="loading"
          />
          <button class="button button-primary" type="submit" :disabled="loading || !input.trim()">
            提问
          </button>
        </form>
      </section>

      <aside class="panel chat-side">
        <div class="section-title">
          <h2>证据面板</h2>
          <p v-if="currentAnswer">{{ currentAnswer.citations.length }} 条引用</p>
        </div>

        <div v-if="!currentAnswer" class="empty">
          提问后在这里查看引用实体、来源文件与原文证据。
        </div>

        <template v-else>
          <div v-if="selected" class="evidence-item">
            <h4>{{ selected.label }} · {{ selected.name }}</h4>
            <p>{{ selected.entity_type }} · {{ selected.source_file }}<template v-if="selected.source_field"> · {{ selected.source_field }}</template></p>
            <p>{{ selected.evidence }}</p>
            <div class="detail-actions" style="margin-top: 8px">
              <button class="button button-sm" type="button" @click="openInGraph(selected)">在图谱中查看</button>
              <a
                v-if="selected.source_url"
                class="button button-sm"
                :href="selected.source_url"
                target="_blank"
                rel="noreferrer"
              >
                打开来源
              </a>
            </div>
          </div>

          <div class="evidence-panel">
            <div
              v-for="citation in currentAnswer.citations"
              :key="citation.label"
              class="evidence-item"
              :style="selected?.label === citation.label ? 'border-color: #b98a3b' : ''"
              @click="selected = citation"
            >
              <h4>{{ citation.label }} · {{ citation.name }}</h4>
              <p>{{ citation.entity_type }} · {{ citation.source_file }}</p>
              <p v-if="citation.evidence">{{ citation.evidence.slice(0, 90) }}</p>
            </div>
          </div>
        </template>
      </aside>
    </div>
  </div>
</template>
