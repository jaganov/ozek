<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { setToken } from './api'
import Icon from './components/Icon.vue'

const logo = `${import.meta.env.BASE_URL}icon-96.png`
import { refreshStatus, startPolling, state } from './store'

const nav = [
  { to: '/', icon: 'dashboard', label: 'Dashboard' },
  { to: '/models', icon: 'models', label: 'Models' },
  { to: '/hub', icon: 'hub', label: 'Hugging Face' },
  { to: '/jobs', icon: 'jobs', label: 'Jobs', count: true },
  { to: '/config', icon: 'config', label: 'Config' },
  { to: '/playground', icon: 'chat', label: 'Playground' },
  { to: '/logs', icon: 'logs', label: 'Logs' },
  { to: '/help', icon: 'help', label: 'Help' },
]

const activeJobs = computed(() => state.status?.jobs_active.length || 0)
const rt = computed(() => state.status?.runtime)
const slot = computed(() => {
  if (state.status?.loading) return { cls: 'amber pulse', text: 'loading…' }
  if (!rt.value) return { cls: '', text: 'offline' }
  if (rt.value.busy) return { cls: 'amber pulse', text: 'generating' }
  if (rt.value.ready) return { cls: 'green', text: 'ready' }
  return { cls: '', text: 'no model' }
})

const tokenInput = ref('')
function saveToken() {
  setToken(tokenInput.value.trim())
  refreshStatus()
}

onMounted(() => startPolling(2000))
</script>

<template>
  <div class="layout">
    <aside class="sidebar">
      <div class="brand">
        <img class="brand-mark" :src="logo" alt="" />
        <div>
          <div class="brand-name">Ozek</div>
          <div class="brand-sub">MLX runtime · v{{ rt?.version || '0.1' }}</div>
        </div>
      </div>
      <RouterLink v-for="item in nav" :key="item.to" :to="item.to" class="nav-link">
        <Icon :name="item.icon" />
        {{ item.label }}
        <span v-if="item.count && activeJobs" class="nav-count">{{ activeJobs }}</span>
      </RouterLink>
      <div class="sidebar-foot">
        <div class="row" style="gap: 6px">
          <span class="dot" :class="slot.cls" />
          <span>{{ slot.text }}</span>
        </div>
        <div v-if="rt?.model" class="ellipsis faint" style="margin-top: 4px" :title="rt.model">
          {{ rt.model.split('/').slice(-1)[0] }}
        </div>
      </div>
    </aside>

    <div style="min-width: 0">
      <div v-if="state.offline" class="banner">
        Cannot reach ozek-server. Is it running? Retrying…
      </div>
      <div v-if="state.authRequired" class="banner row">
        Admin token required.
        <input v-model="tokenInput" type="password" placeholder="OZEK_ADMIN_TOKEN" style="max-width: 260px" @keyup.enter="saveToken" />
        <button class="btn sm" @click="saveToken">Save</button>
      </div>
      <main class="main">
        <RouterView />
      </main>
    </div>
  </div>

  <div class="toasts">
    <div v-for="t in state.toasts" :key="t.id" class="toast" :class="t.kind">{{ t.text }}</div>
  </div>
</template>
