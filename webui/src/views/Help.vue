<script setup lang="ts">
import { marked } from 'marked'
import { computed, onMounted, ref } from 'vue'
import { api } from '../api'
import { GROUPS, PARAMS } from '../params'

const tab = ref<'start' | 'params' | 'api' | 'readme'>('start')
const readme = ref('')
const profiles = ref<any[]>([])
const contract = ref<any>(null)

onMounted(async () => {
  api.profiles().then((p) => (profiles.value = p.profiles)).catch(() => {})
  api.contract().then((c) => (contract.value = c)).catch(() => {})
  api
    .readme()
    .then((r) => (readme.value = r.markdown))
    .catch(() => {})
})

// README is our own bundled file (trusted); strip the cover image that points at a repo-relative asset.
const readmeHtml = computed(() => marked.parse(readme.value.replace(/<p align="center">[\s\S]*?<\/p>/, '')) as string)
const origin = window.location.origin
</script>

<template>
  <div class="page-head">
    <div>
      <h1>Help</h1>
      <p>How Ozek thinks about models, profiles and presets — and how agents call it.</p>
    </div>
  </div>

  <div class="tabs">
    <button class="tab" :class="{ active: tab === 'start' }" @click="tab = 'start'">Quick start</button>
    <button class="tab" :class="{ active: tab === 'params' }" @click="tab = 'params'">Preset parameters</button>
    <button class="tab" :class="{ active: tab === 'api' }" @click="tab = 'api'">HTTP API</button>
    <button class="tab" :class="{ active: tab === 'readme' }" @click="tab = 'readme'">README</button>
  </div>

  <div v-if="tab === 'start'" class="grid grid-2">
    <div class="card markdown">
      <h2 style="margin-top: 0">Add a model in 3 steps</h2>
      <ol>
        <li>
          Open <RouterLink to="/hub">Hugging Face</RouterLink>, search (keep <em>MLX only</em> on for ready-to-run
          weights) or paste a link like <code>https://huggingface.co/mlx-community/Qwen3-4B-4bit</code>.
        </li>
        <li>
          Review the suggested preset — sampling from <code>generation_config.json</code>, thinking / Harmony detection,
          and <code>max_context_tokens</code> sized for your RAM — then <strong>Download</strong>.
        </li>
        <li>Watch progress in <RouterLink to="/jobs">Jobs</RouterLink>, then try it in <RouterLink to="/playground">Playground</RouterLink>.</li>
      </ol>
      <h3>Not MLX? Convert it</h3>
      <p>
        Plain Hugging Face repos (safetensors, bf16) get a <strong>Download &amp; convert</strong> option that runs
        <code>mlx_lm convert</code>: 4-bit is the default (≈ 3.5× smaller than bf16), 8-bit for maximum fidelity, mixed
        3/6 for the smallest good quality. Already-downloaded folders can be converted from
        <RouterLink to="/models">Models</RouterLink>. GGUF (llama.cpp) can't be converted — use the original repo.
      </p>
    </div>
    <div class="card markdown">
      <h2 style="margin-top: 0">Concepts</h2>
      <p><strong>Model</strong> — a local MLX folder or a Hub id. Ozek holds <em>one</em> loaded model at a time.</p>
      <p>
        <strong>Profile</strong> — a built-in shortcut to a Hub model (e.g. <code>qwen25-3b-4bit</code>). Used when no
        model is named.
      </p>
      <p>
        <strong>Preset</strong> — a named bundle in <code>ozek.yml</code>: model + sampling + limits + output options.
        Agents pass <code>"preset": "name"</code>; request fields override preset values.
      </p>
      <p><strong>Resolution order</strong>: request body → preset → <code>default_model</code> → <code>default_profile</code>.</p>
      <h3>Formats</h3>
      <p>
        <span class="badge green">MLX</span> loads in Ozek · <span class="badge amber">HF</span> convert first (or load
        directly if the arch is supported, unquantized) · <span class="badge red">GGUF</span> not supported.
      </p>
      <h3>Built-in profiles</h3>
      <table class="table">
        <tr v-for="p in profiles" :key="p.id">
          <td class="mono">{{ p.id }}</td>
          <td class="small muted">{{ p.notes }}</td>
        </tr>
      </table>
    </div>
  </div>

  <div v-if="tab === 'params'" class="card">
    <template v-for="g in GROUPS" :key="g.id">
      <h2 style="margin: 14px 0 6px">{{ g.label }}</h2>
      <table class="table">
        <tr v-for="p in PARAMS.filter((x) => x.group === g.id)" :key="p.key">
          <td style="width: 200px"><code>{{ p.key }}</code></td>
          <td style="width: 110px" class="small muted">{{ p.kind }}{{ p.options ? `: ${p.options.join(' | ')}` : '' }}</td>
          <td>{{ p.help }}</td>
        </tr>
      </table>
    </template>
  </div>

  <div v-if="tab === 'api'" class="grid grid-2">
    <div class="card markdown">
      <h2 style="margin-top: 0">Agent API (<code>/v1</code>)</h2>
      <table>
        <tr><td><code>GET /health</code></td><td>liveness + ready + busy</td></tr>
        <tr><td><code>GET /v1/info</code></td><td>model, RSS, last stats</td></tr>
        <tr><td><code>GET /v1/presets</code></td><td>presets from the config</td></tr>
        <tr><td><code>POST /v1/generate</code></td><td>prompt → text / parsed JSON</td></tr>
        <tr><td><code>POST /v1/chat/completions</code></td><td>OpenAI subset, <code>stream: true</code> → SSE</td></tr>
        <tr><td><code>POST /v1/cancel</code></td><td>cancel in-flight generation</td></tr>
      </table>
      <pre><code>curl -s {{ origin }}/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"preset": "short", "messages": [{"role": "user", "content": "Hi"}]}'</code></pre>
      <p>Busy slot → HTTP 503 <code>{"code": "busy"}</code>. Context over budget → HTTP 400 <code>context_budget</code>.</p>
    </div>
    <div class="card markdown">
      <h2 style="margin-top: 0">Contract</h2>
      <p v-if="contract">
        Version <code>{{ contract.contract_version }}</code> · finish reasons:
        <code v-for="f in contract.finish_reasons" :key="f" style="margin-right: 4px">{{ f }}</code>
      </p>
      <h3>Admin API (<code>/api</code>)</h3>
      <p>
        Powers this UI: models, Hub, jobs, config, logs. Same-origin only and loopback-only unless the server is started
        with <code>--admin-token</code>. Disable the UI with <code>ozek-server --no-ui</code>.
      </p>
      <h3>Develop the UI</h3>
      <pre><code>cd webui && npm install
npm run dev     # http://localhost:5173/ui/ → proxies to :8787
npm run build   # writes ozek/webui_dist</code></pre>
    </div>
  </div>

  <div v-if="tab === 'readme'" class="card markdown" v-html="readmeHtml" />
</template>
