import { createRouter, createWebHistory } from 'vue-router'
import Dashboard from './views/Dashboard.vue'

export const router = createRouter({
  history: createWebHistory('/ui/'),
  routes: [
    { path: '/', name: 'dashboard', component: Dashboard, meta: { title: 'Dashboard' } },
    { path: '/models', name: 'models', component: () => import('./views/Models.vue'), meta: { title: 'Models' } },
    { path: '/hub', name: 'hub', component: () => import('./views/Hub.vue'), meta: { title: 'Hugging Face' } },
    { path: '/jobs', name: 'jobs', component: () => import('./views/Jobs.vue'), meta: { title: 'Jobs' } },
    { path: '/config', name: 'config', component: () => import('./views/Config.vue'), meta: { title: 'Config' } },
    {
      path: '/playground',
      name: 'playground',
      component: () => import('./views/Playground.vue'),
      meta: { title: 'Playground' },
    },
    { path: '/logs', name: 'logs', component: () => import('./views/Logs.vue'), meta: { title: 'Logs' } },
    { path: '/help', name: 'help', component: () => import('./views/Help.vue'), meta: { title: 'Help' } },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.afterEach((to) => {
  document.title = `${(to.meta.title as string) || 'Ozek'} · Ozek`
})
