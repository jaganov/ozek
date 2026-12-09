<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import { ago, bytes, num } from '../format'
import { errorText, toast, toastError, trackJob } from '../store'
import type { ConversionSuggestion, HubModelResponse, SuggestResponse } from '../types'
import FormatBadges from './FormatBadges.vue'
import Icon from './Icon.vue'
import Modal from './Modal.vue'
import PresetEditor from './PresetEditor.vue'

const props = defineProps<{ repo?: string; local?: { source: string; id: string }; initialMode?: 'preset' | 'convert' }>()
const emit = defineEmits<{ close: []; started: [] }>()
const router = useRouter()

const loading = ref(true)
const error = ref('')
const hub = ref<HubModelResponse | null>(null)
const loc = ref<SuggestResponse | null>(null)
const existingPresets = ref<string[]>([])
const busy = ref(false)

type Mode = 'download' | 'download_convert' | 'preset' | 'convert'
const mode = ref<Mode>('download')
const destName = ref('')
const makePreset = ref(true)
const presetName = ref('')
const presetBody = ref<Record<string, any>>({})
const notes = ref<string[]>([])
const conv = reactive({
  q_bits: 4,
  q_group_size: 64,
  recipe: '' as string,
  dtype: '' as string,
  trust_remote_code: false,
  dest_name: '',
  delete_source: true,
  quantize: true,
})
const estimates = ref<Record<string, number>>({})

const model = computed(() => hub.value?.model || loc.value?.model || null)
const fmt = computed(() => model.value?.format || 'unknown')
const title = computed(() => props.repo ? hub.value?.model.repo_id || props.repo : loc.value?.model.name || 'Model')
const presetExists = computed(() => existingPresets.value.includes(presetName.value))

function applyConversion(c: ConversionSuggestion | null) {
  if (!c) return
  conv.q_bits = c.q_bits
  conv.q_group_size = c.q_group_size
  conv.trust_remote_code = c.trust_remote_code
  conv.dest_name = c.dest_name
  estimates.value = c.estimates || {}
}

const estimate = computed(() => {
  if (!conv.quantize) return estimates.value.bf16
  if (conv.recipe) return estimates.value[conv.recipe] ?? null
  return estimates.value[`${conv.q_bits}bit`] ?? null
})

function updateDestFromBits() {
  const base = conv.dest_name.replace(/-(\d+bit|mixed_\d_\d|bf16)-mlx$/, '')
  const tag = !conv.quantize ? 'bf16' : conv.recipe || `${conv.q_bits}bit`
  conv.dest_name = `${base}-${tag}-mlx`
}

onMounted(async () => {
  try {
    const [cfg] = await Promise.all([api.config().catch(() => null)])
    existingPresets.value = Object.keys(cfg?.data.presets || {})
    if (props.repo) {
      const r = await api.hubModel(props.repo)
      hub.value = r
      destName.value = r.dest_name
      presetName.value = r.preset.name
      presetBody.value = { ...r.preset.preset }
      notes.value = r.preset.notes
      applyConversion(r.conversion)
      mode.value = r.model.format === 'hf' && r.conversion ? 'download_convert' : 'download'
    } else if (props.local) {
      const r = await api.suggestLocal(props.local.source, props.local.id)
      loc.value = r
      presetName.value = r.preset.name
      presetBody.value = { ...r.preset.preset }
      notes.value = r.preset.notes
      applyConversion(r.conversion)
      mode.value = props.initialMode === 'convert' && r.model.convertible ? 'convert' : 'preset'
    }
  } catch (e) {
    error.value = errorText(e)
  } finally {
    loading.value = false
  }
})

function convPayload() {
  return {
    q_bits: conv.q_bits,
    q_group_size: conv.q_group_size,
    recipe: conv.recipe || null,
    dtype: conv.dtype || null,
    trust_remote_code: conv.trust_remote_code,
    dest_name: conv.dest_name,
    quantize: conv.quantize,
  }
}

function presetPayload() {
  if (!makePreset.value || !presetName.value.trim()) return null
  const body = { ...presetBody.value }
  delete body.model // filled in by the server with the final folder
  return { name: presetName.value.trim(), body }
}

async function submit() {
  busy.value = true
  try {
    if (mode.value === 'preset') {
      await api.savePreset(presetName.value.trim(), presetBody.value)
      toast(`Preset ${presetName.value} saved`, 'ok')
      emit('close')
      return
    }
    let job
    if (mode.value === 'convert' && loc.value) {
      job = await api.convert({ source: loc.value.convert_source, ...convPayload(), preset: presetPayload() })
    } else if (hub.value) {
      job = await api.download({
        repo_id: hub.value.model.repo_id,
        revision: hub.value.model.revision,
        dest_name: destName.value,
        plan: hub.value.model.plan,
        preset: presetPayload(),
        convert:
          mode.value === 'download_convert' ? { ...convPayload(), delete_source: conv.delete_source } : null,
      })
    }
    if (job) {
      trackJob(job)
      toast(`Started ${job.kind}: ${job.title}`)
      emit('started')
      emit('close')
      router.push('/jobs')
    }
  } catch (e) {
    toastError(e)
  } finally {
    busy.value = false
  }
}

const submitLabel = computed(
  () =>
    ({
      download: 'Download',
      download_convert: 'Download & convert',
      preset: 'Save preset',
      convert: 'Convert to MLX',
    })[mode.value],
)

const canSubmit = computed(() => {
  if (busy.value || !model.value) return false
  if (mode.value === 'preset') return !!presetName.value.trim()
  if (mode.value === 'convert' || mode.value === 'download_convert') return !!conv.dest_name.trim()
  return !!destName.value.trim()
})

function searchMlxVariant() {
  const base = (model.value?.name || '').split('/').pop() || ''
  emit('close')
  router.push({ path: '/hub', query: { q: base.replace(/[-_](gguf|GGUF).*$/, '') } })
}
</script>

<template>
  <Modal :title="title" wide @close="emit('close')">
    <template #head>
      <a v-if="hub" :href="hub.model.url" target="_blank" class="btn ghost sm" title="Open on Hugging Face">
        <Icon name="external" />
      </a>
    </template>

    <div v-if="loading" class="empty"><span class="spinner" /> Inspecting model…</div>
    <div v-else-if="error" class="callout error">{{ error }}</div>
    <template v-else-if="model">
      <!-- summary -->
      <div class="row" style="margin-bottom: 10px">
        <FormatBadges
          :format="model.format"
          :quant="model.quant"
          :arch-supported="model.arch_supported"
          :model-type="model.model_type"
          :thinking="model.thinking"
          :harmony="model.harmony"
          :fit="hub?.preset.fit || loc?.preset.fit"
        />
      </div>
      <div class="kv" style="margin-bottom: 14px">
        <span>Size</span>
        <span>
          {{ bytes(model.size_bytes) }}
          <span v-if="hub?.model.plan.skipped" class="faint small">({{ hub.model.plan.skipped }} unneeded files skipped)</span>
        </span>
        <span v-if="model.params">Parameters</span><span v-if="model.params">{{ num(model.params) }}</span>
        <span v-if="model.context_length">Context window</span><span v-if="model.context_length">{{ num(model.context_length) }} tokens</span>
        <span v-if="model.dtype">dtype</span><span v-if="model.dtype">{{ model.dtype }}</span>
        <template v-if="hub">
          <span>Hub</span>
          <span>
            ⬇ {{ num(hub.model.downloads) }} · ♥ {{ num(hub.model.likes) }} · updated {{ ago(hub.model.last_modified) }}
            <span v-if="hub.model.license"> · {{ hub.model.license }}</span>
          </span>
        </template>
        <template v-if="loc">
          <span>Path</span><span class="mono break">{{ loc.model.path }}</span>
        </template>
      </div>

      <div v-if="hub?.model.gated" class="callout warn" style="margin-bottom: 10px">
        Gated repo: accept the license on Hugging Face and log in (<code>hf auth login</code>) before downloading.
      </div>
      <div v-if="model.custom_code" class="callout small" style="margin-bottom: 10px">
        Ships custom Python code (tokenizer / model). Ozek loads with <code>trust_remote_code</code>; review the repo if
        you don't trust the author.
      </div>
      <div v-if="hub?.local_copy" class="callout ok small" style="margin-bottom: 10px">
        Already downloaded to <code>{{ hub.local_copy }}</code> — downloading again resumes / verifies files.
      </div>

      <div v-if="fmt === 'gguf'" class="callout error">
        GGUF is a llama.cpp format — MLX can't load or convert it. Look for an MLX build or the original safetensors
        repo instead.
        <div style="margin-top: 8px"><button class="btn sm" @click="searchMlxVariant">Search MLX variants</button></div>
      </div>
      <div v-else-if="model.arch_supported === false" class="callout error">
        Architecture <code>{{ model.model_type }}</code> is not supported by the installed mlx-lm. Try
        <code>pip install -U mlx-lm</code>.
      </div>

      <template v-if="fmt !== 'gguf'">
        <!-- mode -->
        <div class="tabs">
          <template v-if="hub">
            <button class="tab" :class="{ active: mode === 'download' }" @click="mode = 'download'">
              Download{{ fmt === 'hf' ? ' as-is' : '' }}
            </button>
            <button
              v-if="fmt === 'hf'"
              class="tab"
              :class="{ active: mode === 'download_convert' }"
              :disabled="!model.convertible"
              @click="mode = 'download_convert'"
            >
              Download &amp; convert to MLX
            </button>
          </template>
          <template v-else>
            <button class="tab" :class="{ active: mode === 'preset' }" @click="mode = 'preset'">Create preset</button>
            <button v-if="model.convertible" class="tab" :class="{ active: mode === 'convert' }" @click="mode = 'convert'">
              Convert / quantize
            </button>
          </template>
        </div>

        <div v-if="mode === 'download'" class="grid grid-2" style="margin-bottom: 16px">
          <label class="field">
            <span class="field-label">Folder name</span>
            <input v-model="destName" class="mono" />
            <span class="field-help">{{ hub?.models_dir }}/{{ destName }}</span>
          </label>
          <div v-if="fmt === 'hf'" class="callout small">
            Unquantized HF weights{{ model.loadable ? ' load in MLX directly, but' : '' }} use ~{{ bytes(model.size_bytes) }} of
            memory. Converting to 4-bit is usually 3–4× smaller and faster.
          </div>
        </div>

        <div v-if="mode === 'download_convert' || mode === 'convert'" style="margin-bottom: 16px">
          <div class="grid grid-3">
            <label class="field">
              <span class="field-label">Quantization</span>
              <select
                :value="!conv.quantize ? 'none' : conv.recipe || String(conv.q_bits)"
                @change="
                  (e) => {
                    const v = (e.target as HTMLSelectElement).value
                    conv.quantize = v !== 'none'
                    conv.recipe = v.startsWith('mixed') ? v : ''
                    if (/^\d+$/.test(v)) conv.q_bits = Number(v)
                    updateDestFromBits()
                  }
                "
              >
                <option value="4">4-bit (default, best size/speed)</option>
                <option value="6">6-bit</option>
                <option value="8">8-bit (highest fidelity)</option>
                <option value="3">3-bit</option>
                <option value="mixed_3_6">mixed 3/6-bit (~4.1 bpw)</option>
                <option value="mixed_4_6">mixed 4/6-bit (~5 bpw)</option>
                <option value="mixed_2_6">mixed 2/6-bit (~3.2 bpw)</option>
                <option value="none">none (bf16 / fp16)</option>
              </select>
              <span class="field-help">Estimated output: {{ estimate ? bytes(estimate) : '—' }}</span>
            </label>
            <label class="field">
              <span class="field-label">Group size</span>
              <select v-model.number="conv.q_group_size" :disabled="!conv.quantize">
                <option :value="32">32 (more accurate)</option>
                <option :value="64">64 (default)</option>
                <option :value="128">128 (smaller)</option>
              </select>
            </label>
            <label class="field">
              <span class="field-label">dtype (non-quantized params)</span>
              <select v-model="conv.dtype">
                <option value="">from config</option>
                <option value="bfloat16">bfloat16</option>
                <option value="float16">float16</option>
                <option value="float32">float32</option>
              </select>
            </label>
            <label class="field" style="grid-column: span 2">
              <span class="field-label">Output folder</span>
              <input v-model="conv.dest_name" class="mono" />
            </label>
            <div class="col" style="justify-content: flex-end">
              <label class="check small">
                <input v-model="conv.trust_remote_code" type="checkbox" /> trust_remote_code
              </label>
              <label v-if="mode === 'download_convert'" class="check small">
                <input v-model="conv.delete_source" type="checkbox" /> delete HF download after convert
              </label>
            </div>
          </div>
          <div class="callout small" style="margin-top: 10px">
            Conversion runs <code>mlx_lm convert</code> in a separate process and needs roughly the full-precision model
            size in memory. Unload the runtime model first on smaller Macs.
          </div>
        </div>

        <!-- preset -->
        <div class="card" style="background: var(--bg-2)">
          <div class="card-head">
            <label v-if="mode !== 'preset'" class="check">
              <input v-model="makePreset" type="checkbox" />
              <h3>Create a preset when finished</h3>
            </label>
            <h3 v-else>Preset</h3>
            <div class="row" style="flex: 1; justify-content: flex-end">
              <input v-model="presetName" class="mono" placeholder="preset-name" style="max-width: 280px" :disabled="!makePreset && mode !== 'preset'" />
            </div>
          </div>
          <div v-if="presetExists && (makePreset || mode === 'preset')" class="callout warn small" style="margin-bottom: 10px">
            A preset named <code>{{ presetName }}</code> exists and will be overwritten.
          </div>
          <div v-if="notes.length && (makePreset || mode === 'preset')" class="callout ok small" style="margin-bottom: 12px">
            <strong>Suggested defaults</strong>
            <ul>
              <li v-for="n in notes" :key="n">{{ n }}</li>
            </ul>
          </div>
          <PresetEditor v-if="makePreset || mode === 'preset'" v-model="presetBody" :hide-model="mode !== 'preset'" />
        </div>
      </template>
    </template>

    <template #foot>
      <button class="btn" @click="emit('close')">Cancel</button>
      <button v-if="model && fmt !== 'gguf'" class="btn primary" :disabled="!canSubmit" @click="submit">
        <span v-if="busy" class="spinner" />
        <Icon v-else :name="mode === 'preset' ? 'save' : mode === 'convert' ? 'convert' : 'download'" />
        {{ submitLabel }}
      </button>
    </template>
  </Modal>
</template>
