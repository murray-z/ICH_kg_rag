<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
</script>

<template>
  <div class="app-shell">
    <header class="site-header">
      <RouterLink class="brand" to="/">
        <span class="brand-mark">蜀</span>
        <span class="brand-text">
          <strong>蜀道非遗知识图谱</strong>
          <small>Knowledge Graph &amp; RAG</small>
        </span>
      </RouterLink>
      <nav class="site-nav">
        <RouterLink to="/">首页</RouterLink>
        <RouterLink to="/explore">图谱浏览</RouterLink>
        <RouterLink to="/chat">图谱问答</RouterLink>
      </nav>
    </header>

    <main class="site-main">
      <RouterView />
    </main>

    <footer class="site-footer">
      <span>数据来源：中国非物质文化遗产网、四川省与广元市人民政府公开名录、OpenKG 等</span>
      <span>仅用于研究与教学，逐条保留来源与证据</span>
    </footer>
  </div>
</template>
