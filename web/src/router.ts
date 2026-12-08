import { createRouter, createWebHistory } from 'vue-router'

import ChatView from './views/ChatView.vue'
import ExploreView from './views/ExploreView.vue'
import HomeView from './views/HomeView.vue'
import ProjectView from './views/ProjectView.vue'

export const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    { path: '/', name: 'home', component: HomeView },
    { path: '/explore', name: 'explore', component: ExploreView },
    { path: '/chat', name: 'chat', component: ChatView },
    { path: '/project/:id', name: 'project', component: ProjectView },
  ],
})
