<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import FormatBadges from '../components/FormatBadges.vue'
import Icon from '../components/Icon.vue'
import Modal from '../components/Modal.vue'
import ModelWizard from '../components/ModelWizard.vue'
import { bytes, num, shortPath } from '../format'
import { errorText, onJobFinished, toast, toastError, trackJob } from '../store'
import type { ModelInfo, ModelsResponse } from '../types'

const router = useRouter()
const data = ref<ModelsResponse | null>(null)
const loading = ref(false)
const error = ref('')
const filter = ref('')
const showCache = ref(true)
const wizard = ref<{ source: string; id: string; mode: 'preset' | 'convert' } | null>(null)
const toDelete = ref<ModelInfo | null>(null)
const removePresets = ref(false)
const deleting = ref(false)

async function refresh() {
  loading.value = true
  error.value = ''
  try {
    data.value = await api.models(showCache.value)
  } catch (e) {
    error.value = errorText(e)
  } finally {
    loading.value = false
  }
}
onMounted(refresh)
onJobFinished((job) => {
  if (job.kind !== 'load') refresh()
})

function match(m: ModelInfo) {
  const f = filter.value.trim().toLowerCase()
  return !f || m.name.toLowerCase().includes(f) || (m.model_type || '').includes(f)
}
const local = computed(() => (data.value?.local || []).filter(match))
const cache = computed(() => (data.value?.hf_cache || []).filter(match))
const totalSize = computed(() =>
  [...(data.value?.local || []), ...(data.value?.hf_cache || [])].reduce((a, m) => a + (m.size_bytes || 0), 0),
)

async function load(m: ModelInfo) {
  try {
    trackJob(await api.load({ model: m.source === 'hf_cache' ? m.id : m.path }))
    toast(`Loading ${m.name}…`)
  } catch (e) {
    toastError(e)
  }
}

async function confirmDelete() {
  if (!toDelete.value) return
  deleting.value = true
  try {
    const r = await api.deleteModel(toDelete.value.source, toDelete.value.id, removePresets.value)
    toast(
      `Deleted ${toDelete.value.name} (${bytes(r.freed_bytes)} freed)` +
        (r.removed_presets?.length ? `; removed presets ${r.removed_presets.join(', ')}` : ''),
      'ok',
    )
    toDelete.value = null
    refresh()
  } catch (e) {
    toastError(e)
  } finally {
    deleting.value = false
  }
}

function askDelete(m: ModelInfo) {
  removePresets.value = false
  toDelete.value = m
}
</script>

<template>
  <div class="page-head">
    <div>
      <h1>Models</h1>
      <p>
        Local folders in <code>{{ data?.models_dir || '…' }}</code> and the Hugging Face cache ·
        {{ bytes(totalSize) }} total
      </p>
    </div>
    <div class="row">
      <input v-model="filter" placeholder="Filter…" style="width: 200px" />
      <label class="check small"><input v-model="showCache" type="checkbox" @change="refresh" /> HF cache</label>
      <button class="btn" :disabled="loading" @click="refresh"><Icon name="refresh" /> Refresh</button>
      <button class="btn primary" @click="router.push('/hub')"><Icon name="plus" /> Add model</button>
    </div>
  </div>

  <div v-if="error" class="callout error">{{ error }}</div>
  <div v-if="data && !data.models_dir_exists" class="callout warn" style="margin-bottom: 14px">
    Models folder <code>{{ data.models_dir }}</code> does not exist yet — it is created on the first download. Change it in
    <RouterLink to="/config">Config → Settings</RouterLink>.
  </div>

  <template v-for="section in [
    { title: 'Local folders', items: local, hint: 'Downloads and conversions land here.' },
    { title: 'Hugging Face cache', items: cache, hint: 'Models fetched by id (e.g. mlx-community/…) on first load.' },
  ]" :key="section.title">
    <div v-if="section.title === 'Local folders' || showCache" class="card">
      <div class="card-head">
        <div>
          <h2>{{ section.title }} <span class="muted small">({{ section.items.length }})</span></h2>
          <div class="small faint">{{ section.hint }}</div>
        </div>
        <span v-if="loading" class="spinner" />
      </div>
      <div v-if="!section.items.length" class="empty small">Nothing here.</div>
      <table v-else class="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Format</th>
            <th style="text-align: right">Size</th>
            <th>Used by presets</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="m in section.items" :key="m.source + m.id">
            <td style="max-width: 300px">
              <div style="font-weight: 500" class="ellipsis" :title="m.name">{{ m.name }}</div>
              <div class="small faint ellipsis mono" :title="m.path">
                {{ shortPath(m.path, 3) }}
                <span v-if="m.params"> · {{ num(m.params) }} params</span>
                <span v-if="m.context_length"> · ctx {{ num(m.context_length) }}</span>
              </div>
            </td>
            <td style="min-width: 260px">
              <FormatBadges
                :format="m.format"
                :quant="m.quant"
                :arch-supported="m.arch_supported"
                :model-type="m.model_type"
                :thinking="m.thinking"
                :harmony="m.harmony"
                :fit="m.fit"
                :loaded="m.loaded"
              />
            </td>
            <td style="text-align: right; white-space: nowrap">{{ bytes(m.size_bytes) }}</td>
            <td style="max-width: 220px">
              <span v-if="!m.used_by.length" class="faint small">—</span>
              <span class="row" style="gap: 4px">
                <code v-for="p in m.used_by" :key="p" class="small">{{ p }}</code>
              </span>
            </td>
            <td class="actions">
              <button class="btn sm" :disabled="!m.loadable || m.loaded" title="Load into the runtime slot" @click="load(m)">
                <Icon name="power" /> Load
              </button>
              <button class="btn sm" :disabled="m.format === 'gguf'" @click="wizard = { source: m.source, id: m.id, mode: 'preset' }">
                <Icon name="plus" /> Preset
              </button>
              <button
                v-if="m.convertible"
                class="btn sm"
                title="Convert / quantize to MLX"
                @click="wizard = { source: m.source, id: m.id, mode: 'convert' }"
              >
                <Icon name="convert" /> Convert
              </button>
              <button
                class="btn danger sm"
                :disabled="!m.deletable || m.loaded"
                :title="m.deletable ? 'Delete from disk' : 'Outside models_dir — delete manually'"
                @click="askDelete(m)"
              >
                <Icon name="trash" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </template>

  <ModelWizard
    v-if="wizard"
    :local="{ source: wizard.source, id: wizard.id }"
    :initial-mode="wizard.mode"
    @close="wizard = null"
    @started="refresh"
  />

  <Modal v-if="toDelete" title="Delete model" @close="toDelete = null">
    <p>
      Permanently delete <strong>{{ toDelete.name }}</strong> ({{ bytes(toDelete.size_bytes) }})?
    </p>
    <p class="mono small muted break">{{ toDelete.path }}</p>
    <div v-if="toDelete.used_by.length" class="callout warn">
      Used by: <code v-for="p in toDelete.used_by" :key="p">{{ p }}</code>
      <div style="margin-top: 8px">
        <label class="check"><input v-model="removePresets" type="checkbox" /> Also remove these presets from the config</label>
      </div>
    </div>
    <template #foot>
      <button class="btn" @click="toDelete = null">Cancel</button>
      <button class="btn danger" :disabled="deleting" @click="confirmDelete">
        <span v-if="deleting" class="spinner" /> <Icon v-else name="trash" /> Delete
      </button>
    </template>
  </Modal>
</template>
