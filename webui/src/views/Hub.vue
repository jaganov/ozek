<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api'
import Icon from '../components/Icon.vue'
import ModelWizard from '../components/ModelWizard.vue'
import { ago, num } from '../format'
import { errorText } from '../store'
import type { HubResult } from '../types'

const route = useRoute()
const query = ref(String(route.query.q || ''))
const mlxOnly = ref(true)
const author = ref('')
const sort = ref('downloads')
const textOnly = ref(true)
const results = ref<HubResult[]>([])
const loading = ref(false)
const error = ref('')
const open = ref<string | null>(null)

const looksLikeRepo = computed(() => {
  const q = query.value.trim()
  return /huggingface\.co\/|hf\.co\//.test(q) || /^[\w.\-]+\/[\w.\-]+$/.test(q)
})

let seq = 0
async function search() {
  const my = ++seq
  loading.value = true
  error.value = ''
  try {
    const q = looksLikeRepo.value ? query.value.trim().split('/').pop() || '' : query.value.trim()
    const r = await api.hubSearch({
      q,
      mlx: mlxOnly.value,
      author: author.value,
      sort: sort.value,
      limit: 40,
      pipeline: textOnly.value ? 'text-generation' : '',
    })
    if (my === seq) results.value = r.results
  } catch (e) {
    if (my === seq) error.value = errorText(e)
  } finally {
    if (my === seq) loading.value = false
  }
}

let debounce: number | undefined
watch(query, () => {
  window.clearTimeout(debounce)
  debounce = window.setTimeout(search, 450)
})
watch([mlxOnly, author, sort, textOnly], search)
onMounted(search)

function openRef() {
  open.value = query.value.trim()
}

const authors = ['', 'mlx-community', 'lmstudio-community', 'Qwen', 'google', 'meta-llama', 'mistralai', 'llm-jp']
</script>

<template>
  <div class="page-head">
    <div>
      <h1>Hugging Face</h1>
      <p>Search models, or paste a link like <code>https://huggingface.co/org/model</code>.</p>
    </div>
  </div>

  <div class="card">
    <div class="row" style="flex-wrap: nowrap">
      <input
        v-model="query"
        placeholder="Search models… or paste a Hugging Face link / org/name"
        style="font-size: 15px; padding: 9px 12px"
        @keyup.enter="looksLikeRepo ? openRef() : search()"
      />
      <button v-if="looksLikeRepo" class="btn primary" @click="openRef"><Icon name="link" /> Open model</button>
    </div>
    <div class="row" style="margin-top: 12px">
      <label class="check"><input v-model="mlxOnly" type="checkbox" /> MLX only</label>
      <label class="check"><input v-model="textOnly" type="checkbox" /> Text generation</label>
      <span class="spacer" />
      <span class="small muted">Author</span>
      <select v-model="author" style="width: 190px">
        <option v-for="a in authors" :key="a" :value="a">{{ a || 'any' }}</option>
      </select>
      <span class="small muted">Sort</span>
      <select v-model="sort" style="width: 150px">
        <option value="downloads">Downloads</option>
        <option value="trending_score">Trending</option>
        <option value="likes">Likes</option>
        <option value="last_modified">Recently updated</option>
        <option value="created_at">Newest</option>
      </select>
    </div>
  </div>

  <div class="card">
    <div v-if="error" class="callout error">{{ error }}</div>
    <div v-else-if="loading && !results.length" class="empty"><span class="spinner" /> Searching…</div>
    <div v-else-if="!results.length" class="empty">No models found.</div>
    <table v-else class="table">
      <thead>
        <tr>
          <th>Model</th>
          <th>Format</th>
          <th style="text-align: right">Downloads</th>
          <th style="text-align: right">Likes</th>
          <th>Updated</th>
          <th />
        </tr>
      </thead>
      <tbody :style="{ opacity: loading ? 0.6 : 1 }">
        <tr v-for="r in results" :key="r.id" class="clickable" @click="open = r.id">
          <td>
            <div style="font-weight: 500">{{ r.id }}</div>
            <div class="small faint ellipsis" style="max-width: 520px">{{ r.tags.slice(0, 6).join(' · ') }}</div>
          </td>
          <td>
            <span class="row" style="gap: 4px">
              <span v-if="r.is_mlx" class="badge green">MLX</span>
              <span v-else class="badge amber">{{ r.library_name || 'HF' }}</span>
              <span v-if="r.quant" class="badge blue">{{ r.quant }}</span>
              <span v-if="r.gated" class="badge red">gated</span>
            </span>
          </td>
          <td style="text-align: right">{{ num(r.downloads) }}</td>
          <td style="text-align: right">{{ num(r.likes) }}</td>
          <td class="muted small">{{ ago(r.last_modified) }}</td>
          <td class="actions"><button class="btn sm" @click.stop="open = r.id">Details</button></td>
        </tr>
      </tbody>
    </table>
  </div>

  <ModelWizard v-if="open" :repo="open" @close="open = null" />
</template>
