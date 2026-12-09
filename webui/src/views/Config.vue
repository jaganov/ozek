<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import Icon from '../components/Icon.vue'
import PresetEditor from '../components/PresetEditor.vue'
import { ago, shortPath } from '../format'
import { errorText, toast, toastError, trackJob } from '../store'
import type { ConfigState, Validation } from '../types'

const route = useRoute()
const router = useRouter()
const cfg = ref<ConfigState | null>(null)
const tab = ref<'presets' | 'settings' | 'raw' | 'backups'>((route.query.tab as any) || 'presets')
const error = ref('')
const saving = ref(false)
const profiles = ref<string[]>([])
const localModels = ref<string[]>([])

// presets
const selected = ref<string | null>(null)
const editName = ref('')
const editBody = ref<Record<string, any>>({})
const isNew = ref(false)
const original = ref('')
const snapshot = () => JSON.stringify([editName.value, editBody.value])
const dirty = computed(() => isNew.value || snapshot() !== original.value)

// raw
const rawText = ref('')
const rawValidation = ref<Validation>({ errors: [], warnings: [] })
const rawDirty = computed(() => cfg.value != null && rawText.value !== cfg.value.text)

// settings
const settings = reactive({
  default_profile: '',
  default_model: '',
  max_context_tokens: '' as string | number,
  models_dir: '',
  host: '',
  port: '' as string | number,
})

// backups
const backups = ref<{ name: string; size: number; mtime: number }[]>([])
const backupPreview = ref<{ name: string; text: string } | null>(null)

const presets = computed<Record<string, Record<string, any>>>(() => cfg.value?.data.presets || {})
const presetNames = computed(() => Object.keys(presets.value))

function apply(state: ConfigState) {
  cfg.value = state
  rawText.value = state.text
  rawValidation.value = state.validation
  const d = state.data
  settings.default_profile = d.default_profile || ''
  settings.default_model = d.default_model || ''
  settings.max_context_tokens = d.max_context_tokens ?? ''
  settings.models_dir = d.models_dir || ''
  settings.host = d.server?.host || ''
  settings.port = d.server?.port ?? ''
}

async function load() {
  try {
    apply(await api.config())
    const sel = (route.query.preset as string) || selected.value || presetNames.value[0] || null
    if (sel && presets.value[sel]) pick(sel, true)
  } catch (e) {
    error.value = errorText(e)
  }
}

onMounted(async () => {
  await load()
  api.profiles().then((p) => (profiles.value = [...p.profiles.map((x: any) => x.id), ...Object.keys(p.aliases)])).catch(() => {})
  api
    .models(true)
    .then((m) => (localModels.value = [...m.local.map((x) => x.path), ...m.hf_cache.map((x) => x.id)]))
    .catch(() => {})
})

watch(tab, (t) => {
  router.replace({ query: { ...route.query, tab: t } })
  if (t === 'backups') api.backups().then((b) => (backups.value = b.backups)).catch(toastError)
})

function confirmDiscard(): boolean {
  return !dirty.value || window.confirm('Discard unsaved preset changes?')
}

function pick(name: string, force = false) {
  if (!force && !confirmDiscard()) return
  selected.value = name
  editName.value = name
  editBody.value = JSON.parse(JSON.stringify(presets.value[name] || {}))
  isNew.value = false
  original.value = snapshot()
}

function newPreset(copyFrom?: string) {
  if (!confirmDiscard()) return
  let base = copyFrom ? `${copyFrom}-copy` : 'new-preset'
  let n = 1
  let name = base
  while (presets.value[name]) name = `${base}-${++n}`
  selected.value = null
  editName.value = name
  editBody.value = copyFrom
    ? JSON.parse(JSON.stringify(presets.value[copyFrom]))
    : { temperature: 0.7, max_tokens: 512 }
  isNew.value = true
}

async function savePreset() {
  const name = editName.value.trim()
  if (!name) return toast('Preset name required', 'error')
  if (name !== selected.value && presets.value[name]) return toast(`Preset ${name} already exists`, 'error')
  saving.value = true
  try {
    apply(await api.savePreset(name, editBody.value, isNew.value ? undefined : selected.value || undefined))
    pick(name, true)
    toast(`Preset ${name} saved`, 'ok')
  } catch (e) {
    toastError(e)
  } finally {
    saving.value = false
  }
}

async function deletePreset() {
  if (!selected.value || !window.confirm(`Delete preset ${selected.value}?`)) return
  try {
    apply(await api.deletePreset(selected.value))
    toast(`Preset ${selected.value} deleted`, 'ok')
    isNew.value = false
    const first = presetNames.value[0]
    if (first) pick(first, true)
    else {
      selected.value = null
      original.value = snapshot()
    }
  } catch (e) {
    toastError(e)
  }
}

async function loadPreset() {
  if (!selected.value) return
  try {
    trackJob(await api.load({ preset: selected.value }))
    toast(`Loading ${selected.value}…`)
  } catch (e) {
    toastError(e)
  }
}

async function saveSettings() {
  saving.value = true
  try {
    apply(
      await api.saveSettings({
        default_profile: settings.default_profile,
        default_model: settings.default_model,
        max_context_tokens: settings.max_context_tokens === '' ? null : Number(settings.max_context_tokens),
        models_dir: settings.models_dir,
        server: { host: settings.host, port: settings.port === '' ? null : Number(settings.port) },
      }),
    )
    toast('Settings saved', 'ok')
  } catch (e) {
    toastError(e)
  } finally {
    saving.value = false
  }
}

let vTimer: number | undefined
watch(rawText, (t) => {
  window.clearTimeout(vTimer)
  vTimer = window.setTimeout(async () => {
    try {
      rawValidation.value = await api.validateConfig(t)
    } catch {
      /* ignore */
    }
  }, 400)
})

async function saveRaw() {
  saving.value = true
  try {
    apply(await api.saveConfigText(rawText.value))
    toast('Config saved and reloaded', 'ok')
    if (selected.value && presets.value[selected.value]) pick(selected.value, true)
  } catch (e) {
    toastError(e)
  } finally {
    saving.value = false
  }
}

async function reloadFromDisk() {
  try {
    apply(await api.reloadConfig())
    toast('Reloaded from disk')
  } catch (e) {
    toastError(e)
  }
}

async function previewBackup(name: string) {
  try {
    backupPreview.value = { name, text: (await api.backup(name)).text }
  } catch (e) {
    toastError(e)
  }
}

function restoreBackup() {
  if (!backupPreview.value) return
  rawText.value = backupPreview.value.text
  backupPreview.value = null
  tab.value = 'raw'
  toast('Backup loaded into the editor — review and Save to restore')
}

onBeforeRouteLeave(() => confirmDiscard())

function onKey(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key === 's') {
    e.preventDefault()
    if (tab.value === 'raw') saveRaw()
    else if (tab.value === 'presets') savePreset()
    else if (tab.value === 'settings') saveSettings()
  }
}
</script>

<template>
  <div tabindex="-1" style="outline: none" @keydown="onKey">
    <div class="page-head">
      <div>
        <h1>Config</h1>
        <p v-if="cfg">
          Active: <code>{{ cfg.active_path || 'none' }}</code>
          <template v-if="cfg.write_path !== cfg.active_path">
            · saves to <code>{{ cfg.write_path }}</code>
          </template>
        </p>
      </div>
      <button class="btn" @click="reloadFromDisk"><Icon name="refresh" /> Reload from disk</button>
    </div>

    <div v-if="error" class="callout error">{{ error }}</div>
    <div v-if="cfg?.is_example" class="callout warn" style="margin-bottom: 14px">
      Running on the bundled example config. Your first save creates <code>{{ cfg.write_path }}</code> (gitignored) and
      switches the server to it.
    </div>

    <div class="tabs">
      <button class="tab" :class="{ active: tab === 'presets' }" @click="tab = 'presets'">Presets</button>
      <button class="tab" :class="{ active: tab === 'settings' }" @click="tab = 'settings'">Settings</button>
      <button class="tab" :class="{ active: tab === 'raw' }" @click="tab = 'raw'">
        Raw YAML <span v-if="rawDirty" class="badge amber" style="margin-left: 4px">edited</span>
      </button>
      <button class="tab" :class="{ active: tab === 'backups' }" @click="tab = 'backups'">Backups</button>
    </div>

    <!-- presets -->
    <div v-if="tab === 'presets' && cfg" class="grid" style="grid-template-columns: 260px 1fr; align-items: start">
      <div class="card" style="padding: 8px">
        <button class="btn sm" style="width: 100%; margin-bottom: 6px" @click="newPreset()"><Icon name="plus" /> New preset</button>
        <div v-if="!presetNames.length" class="empty small">No presets yet.</div>
        <button
          v-for="name in presetNames"
          :key="name"
          class="nav-link"
          :class="{ active: name === selected }"
          style="width: 100%; border: none; background: none; text-align: left; cursor: pointer; flex-direction: column; align-items: flex-start; gap: 0"
          :style="name === selected ? 'background: var(--accent-bg)' : ''"
          @click="pick(name)"
        >
          <span style="font-weight: 600">{{ name }}</span>
          <span class="small faint ellipsis" style="max-width: 220px">
            {{ presets[name].model ? shortPath(String(presets[name].model), 1) : presets[name].profile || 'default model' }}
          </span>
        </button>
      </div>

      <div v-if="selected || isNew" class="card">
        <div class="card-head">
          <div class="row" style="flex: 1">
            <input v-model="editName" class="mono" style="max-width: 320px; font-weight: 600" />
            <span v-if="isNew" class="badge blue">new</span>
            <span v-else-if="dirty" class="badge amber">unsaved</span>
          </div>
          <div class="row">
            <button v-if="!isNew" class="btn sm" title="Load this preset's model" @click="loadPreset"><Icon name="power" /> Load</button>
            <button v-if="!isNew" class="btn sm" @click="router.push({ path: '/playground', query: { preset: selected! } })">
              <Icon name="chat" /> Try
            </button>
            <button v-if="!isNew" class="btn sm" @click="newPreset(selected!)"><Icon name="copy" /> Duplicate</button>
            <button v-if="!isNew" class="btn danger sm" @click="deletePreset"><Icon name="trash" /></button>
          </div>
        </div>
        <datalist id="local-models">
          <option v-for="m in localModels" :key="m" :value="m" />
        </datalist>
        <PresetEditor v-model="editBody" :profiles="profiles" />
        <div class="row" style="margin-top: 18px; justify-content: flex-end">
          <button v-if="dirty && !isNew" class="btn" @click="pick(selected!, true)">Revert</button>
          <button class="btn primary" :disabled="saving" @click="savePreset"><Icon name="save" /> Save preset</button>
        </div>
      </div>
      <div v-else class="card empty">Select a preset or create a new one.</div>
    </div>

    <!-- settings -->
    <div v-if="tab === 'settings' && cfg" class="card">
      <div class="grid grid-2">
        <label class="field">
          <span class="field-label">default_profile</span>
          <select v-model="settings.default_profile">
            <option value="">(none)</option>
            <option v-for="p in profiles" :key="p" :value="p">{{ p }}</option>
          </select>
          <span class="field-help">Built-in profile used when nothing else names a model.</span>
        </label>
        <label class="field">
          <span class="field-label">default_model</span>
          <input v-model="settings.default_model" class="mono" list="settings-models" placeholder="(use default_profile)" />
          <datalist id="settings-models"><option v-for="m in localModels" :key="m" :value="m" /></datalist>
          <span class="field-help">Folder or Hub id; wins over default_profile. Preloaded at server start.</span>
        </label>
        <label class="field">
          <span class="field-label">max_context_tokens</span>
          <input v-model="settings.max_context_tokens" type="number" min="256" step="256" placeholder="no limit" />
          <span class="field-help">Global soft RAM guard (presets can override).</span>
        </label>
        <label class="field">
          <span class="field-label">models_dir</span>
          <input v-model="settings.models_dir" class="mono" :placeholder="cfg.models_dir" />
          <span class="field-help">Where downloads / conversions go. Relative paths resolve from the config file. Now: {{ cfg.models_dir }}</span>
        </label>
        <label class="field">
          <span class="field-label">server.host</span>
          <input v-model="settings.host" class="mono" placeholder="127.0.0.1" />
          <span class="field-help">Restart the server to apply.</span>
        </label>
        <label class="field">
          <span class="field-label">server.port</span>
          <input v-model="settings.port" type="number" placeholder="8787" />
          <span class="field-help">Restart the server to apply.</span>
        </label>
      </div>
      <div class="row" style="margin-top: 18px; justify-content: flex-end">
        <button class="btn primary" :disabled="saving" @click="saveSettings"><Icon name="save" /> Save settings</button>
      </div>

      <h3 style="margin: 22px 0 8px">Config search order</h3>
      <div class="col small" style="gap: 4px">
        <div v-for="(p, i) in cfg.search_paths" :key="p.path" class="row mono">
          <span class="faint">{{ i + 1 }}.</span>
          <span :class="p.path === cfg.active_path ? '' : p.exists ? 'muted' : 'faint'">{{ p.path }}</span>
          <span v-if="p.path === cfg.active_path" class="badge green">active</span>
          <span v-else-if="p.exists" class="badge">exists</span>
        </div>
      </div>
    </div>

    <!-- raw -->
    <div v-if="tab === 'raw' && cfg" class="card">
      <div class="row small muted" style="margin-bottom: 8px">
        Full control — comments are preserved. Form saves (Presets / Settings) keep the header comment block but reformat the
        rest. A timestamped backup is written before every save.
      </div>
      <textarea v-model="rawText" class="code" spellcheck="false" style="min-height: 58vh" />
      <div v-if="rawValidation.errors.length" class="callout error" style="margin-top: 10px">
        <ul><li v-for="e in rawValidation.errors" :key="e">{{ e }}</li></ul>
      </div>
      <div v-if="rawValidation.warnings.length" class="callout warn" style="margin-top: 10px">
        <ul><li v-for="w in rawValidation.warnings" :key="w">{{ w }}</li></ul>
      </div>
      <div class="row" style="margin-top: 12px; justify-content: flex-end">
        <span v-if="!rawValidation.errors.length" class="small muted">✓ valid</span>
        <button class="btn" :disabled="!rawDirty" @click="rawText = cfg.text">Discard</button>
        <button class="btn primary" :disabled="saving || !rawDirty || !!rawValidation.errors.length" @click="saveRaw">
          <Icon name="save" /> Save YAML
        </button>
      </div>
    </div>

    <!-- backups -->
    <div v-if="tab === 'backups'" class="card">
      <div v-if="!backups.length" class="empty">No backups yet — they are created on every save.</div>
      <table v-else class="table">
        <thead><tr><th>File</th><th>Saved</th><th /></tr></thead>
        <tbody>
          <tr v-for="b in backups" :key="b.name">
            <td class="mono">{{ b.name }}</td>
            <td class="muted">{{ ago(b.mtime) }}</td>
            <td class="actions"><button class="btn sm" @click="previewBackup(b.name)">View</button></td>
          </tr>
        </tbody>
      </table>
      <div v-if="backupPreview" style="margin-top: 14px">
        <div class="row" style="margin-bottom: 8px">
          <h3>{{ backupPreview.name }}</h3>
          <span class="spacer" />
          <button class="btn sm" @click="backupPreview = null">Close</button>
          <button class="btn primary sm" @click="restoreBackup">Restore into editor</button>
        </div>
        <pre class="logbox" style="max-height: 45vh">{{ backupPreview.text }}</pre>
      </div>
    </div>
  </div>
</template>
