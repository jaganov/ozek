<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import Icon from '../components/Icon.vue'
import JobCard from '../components/JobCard.vue'
import ProgressBar from '../components/ProgressBar.vue'
import Sparkline from '../components/Sparkline.vue'
import { bytes, shortPath, time } from '../format'
import { state, toast, toastError, trackJob, usePoll } from '../store'

const router = useRouter()
const history = ref<any[]>([])
const presets = ref<string[]>([])
const loadTarget = ref('')

usePoll(async () => {
  try {
    history.value = (await api.history()).history
  } catch {
    /* offline banner handles it */
  }
}, 4000)

usePoll(async () => {
  try {
    const cfg = await api.config()
    presets.value = Object.keys(cfg.data.presets || {})
    if (!loadTarget.value && presets.value.length) loadTarget.value = presets.value[0]
  } catch {
    /* ignore */
  }
}, 30000)

const s = computed(() => state.status)
const rt = computed(() => s.value?.runtime)
const sys = computed(() => s.value?.system)
const memPct = computed(() =>
  sys.value?.memory_used && sys.value.memory_total ? sys.value.memory_used / sys.value.memory_total : null,
)
const diskPct = computed(() => (sys.value?.disk.total ? sys.value.disk.used / sys.value.disk.total : null))
const tps = computed(() => history.value.map((h) => h.generation_tps || 0))
const ttft = computed(() => history.value.map((h) => h.ttft_s || 0))
const avgTps = computed(() => {
  const v = tps.value.filter((x) => x > 0).slice(-20)
  return v.length ? (v.reduce((a, b) => a + b, 0) / v.length).toFixed(1) : '—'
})

async function load() {
  if (!loadTarget.value) return
  try {
    trackJob(await api.load({ preset: loadTarget.value }))
    toast(`Loading preset ${loadTarget.value}…`)
  } catch (e) {
    toastError(e)
  }
}

async function unload() {
  try {
    await api.unload()
    toast('Model unloaded', 'ok')
  } catch (e) {
    toastError(e)
  }
}

async function cancelGen() {
  await api.cancelGenerate().catch(toastError)
}

async function cancelJob(id: string) {
  await api.cancelJob(id).catch(toastError)
}
</script>

<template>
  <div class="page-head">
    <div>
      <h1>Dashboard</h1>
      <p>Runtime slot, memory and recent throughput.</p>
    </div>
    <div class="row">
      <button class="btn" @click="router.push('/hub')"><Icon name="plus" /> Add model</button>
      <button class="btn" @click="router.push('/playground')"><Icon name="chat" /> Playground</button>
    </div>
  </div>

  <div v-if="!s" class="card empty">Connecting to ozek-server…</div>
  <template v-else>
    <div v-if="s.config.is_example && !rt?.ready && !s.loading" class="callout" style="margin-bottom: 16px">
      <strong>Welcome to Ozek.</strong> No model yet — open
      <RouterLink to="/hub">Hugging Face</RouterLink>, search or paste a model link, and download it. A preset with
      suggested defaults is created for you in <code class="mono">{{ s.config.write_path }}</code>.
    </div>
    <div class="grid grid-4">
      <div class="card">
        <div class="stat-label">Runtime</div>
        <div class="stat-value row" style="gap: 8px">
          <span
            class="dot"
            :class="s.loading ? 'amber pulse' : rt?.busy ? 'amber pulse' : rt?.ready ? 'green' : ''"
          />
          {{ s.loading ? 'Loading' : rt?.busy ? 'Busy' : rt?.ready ? 'Ready' : 'Empty' }}
        </div>
        <div class="stat-sub ellipsis" :title="rt?.model || s.loading || ''">
          {{ shortPath(s.loading || rt?.model || 'no model loaded') }}
        </div>
      </div>
      <div class="card">
        <div class="stat-label">Throughput</div>
        <div class="stat-value">{{ rt?.last?.generation_tps ?? '—' }} <span class="small muted">tok/s</span></div>
        <div class="stat-sub">avg {{ avgTps }} · TTFT {{ rt?.last?.ttft_s ?? '—' }}s · {{ rt?.requests ?? 0 }} req</div>
      </div>
      <div class="card">
        <div class="stat-label">Memory</div>
        <div class="stat-value">
          {{ bytes(sys?.memory_used ?? null) }}
          <span class="small muted">/ {{ bytes(sys?.memory_total ?? null, 0) }}</span>
        </div>
        <ProgressBar v-if="memPct != null" :value="memPct" style="margin: 6px 0 4px" />
        <div class="stat-sub">MLX peak {{ rt?.peak_memory_gb ?? 0 }} GB · RSS {{ rt?.rss_gb ?? 0 }} GB</div>
      </div>
      <div class="card">
        <div class="stat-label">Disk (models)</div>
        <div class="stat-value">{{ bytes(sys?.disk.free ?? null) }} <span class="small muted">free</span></div>
        <ProgressBar v-if="diskPct != null" :value="diskPct" style="margin: 6px 0 4px" />
        <div class="stat-sub ellipsis" :title="sys?.models_dir">{{ sys?.models_dir }}</div>
      </div>
    </div>

    <div class="grid grid-2" style="margin-top: 14px">
      <div class="card">
        <div class="card-head">
          <h2>Model slot</h2>
          <span class="small muted">{{ sys?.chip }}</span>
        </div>
        <div class="row" style="margin-bottom: 12px">
          <select v-model="loadTarget" style="flex: 1; min-width: 180px">
            <option v-for="p in presets" :key="p" :value="p">{{ p }}</option>
          </select>
          <button class="btn primary" :disabled="!loadTarget || !!s.loading" @click="load">
            <Icon name="power" /> Load preset
          </button>
          <button class="btn" :disabled="!rt?.ready || rt?.busy" @click="unload">Unload</button>
          <button v-if="rt?.busy" class="btn danger" @click="cancelGen"><Icon name="stop" /> Cancel generate</button>
        </div>
        <div class="kv">
          <span>Model</span><span class="break mono">{{ rt?.model || '—' }}</span>
          <span>Load time</span><span>{{ rt?.load_s ? `${rt.load_s.toFixed(2)} s` : '—' }}</span>
          <span>Config</span><span class="break mono">{{ s.config.path || 'none (built-in defaults)' }}</span>
          <span>Default</span><span class="mono">{{ s.config.default_profile || '—' }}</span>
          <span>Presets</span>
          <span>
            {{ s.config.presets }} ·
            <RouterLink to="/config">edit</RouterLink>
          </span>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <h2>Generation tok/s</h2>
          <span class="small muted">last {{ history.length }} requests</span>
        </div>
        <Sparkline :values="tps" :height="80" />
        <div class="row small muted" style="margin-top: 10px">
          <span>TTFT (s)</span>
        </div>
        <Sparkline :values="ttft" :height="40" color="#60a5fa" />
        <div v-if="history.length" class="small faint" style="margin-top: 6px">
          last: {{ time(history[history.length - 1].ts) }} · {{ history[history.length - 1].generation_tokens }} tokens ·
          finish={{ history[history.length - 1].finish_reason }}
        </div>
      </div>
    </div>

    <div class="card" style="margin-top: 14px">
      <div class="card-head">
        <h2>Active jobs</h2>
        <RouterLink to="/jobs" class="small">All jobs →</RouterLink>
      </div>
      <div v-if="!s.jobs_active.length" class="muted small">No downloads or conversions running.</div>
      <div class="col">
        <JobCard v-for="j in s.jobs_active" :key="j.id" :job="j" compact @cancel="cancelJob" />
      </div>
    </div>
  </template>
</template>
