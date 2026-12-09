<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api'
import Icon from '../components/Icon.vue'
import { state, toastError } from '../store'

interface Msg {
  role: 'user' | 'assistant' | 'system'
  content: string
  stats?: Record<string, any>
  error?: string
}

const route = useRoute()
const presets = ref<string[]>([])
const presetBodies = ref<Record<string, Record<string, any>>>({})
const preset = ref<string>((route.query.preset as string) || '')
const system = ref('')
const maxTokens = ref<number | ''>('')
const temperature = ref<number | ''>('')
const stream = ref(true)
const showThinking = ref(false)
const messages = ref<Msg[]>([])
const input = ref('')
const running = ref(false)
const scroller = ref<HTMLElement | null>(null)
let abort: AbortController | null = null

onMounted(async () => {
  try {
    const cfg = await api.config()
    presetBodies.value = cfg.data.presets || {}
    presets.value = Object.keys(presetBodies.value)
    if (!preset.value && presets.value.length) preset.value = presets.value[0]
  } catch (e) {
    toastError(e)
  }
})

/** Split Harmony / <think> markup into thinking + answer. */
function split(text: string): { thinking: string; answer: string } {
  const finalTag = '<|channel|>final<|message|>'
  const fi = text.indexOf(finalTag)
  if (text.includes('<|channel|>')) {
    const clean = (s: string) => s.replace(/<\|[^|]*\|>/g, '').replace(/^analysis/, '').trim()
    if (fi >= 0) return { thinking: clean(text.slice(0, fi)), answer: clean(text.slice(fi + finalTag.length)) }
    return { thinking: clean(text), answer: '' }
  }
  const m = text.match(/^\s*<think>([\s\S]*?)(<\/think>|$)([\s\S]*)$/)
  if (m) return { thinking: m[1].trim(), answer: m[3].trim() }
  return { thinking: '', answer: text }
}

function body(extra: Record<string, unknown>) {
  const msgs = messages.value
    .filter((m) => !m.error && (m.role !== 'assistant' || m.content))
    .map((m) => ({ role: m.role, content: m.role === 'assistant' ? split(m.content).answer || m.content : m.content }))
  // With messages[], the server does not inject the preset's `system`; do it here.
  const sys = system.value.trim() || String(presetBodies.value[preset.value]?.system || '').trim()
  if (sys) msgs.unshift({ role: 'system', content: sys })
  return {
    messages: msgs,
    preset: preset.value || undefined,
    ...(maxTokens.value !== '' ? { max_tokens: maxTokens.value } : {}),
    ...(temperature.value !== '' ? { temperature: temperature.value } : {}),
    ...extra,
  }
}

function scrollDown() {
  nextTick(() => scroller.value && (scroller.value.scrollTop = scroller.value.scrollHeight))
}

async function send() {
  const text = input.value.trim()
  if (!text || running.value) return
  messages.value.push({ role: 'user', content: text })
  input.value = ''
  const reply: Msg = { role: 'assistant', content: '' }
  messages.value.push(reply)
  const idx = messages.value.length - 1
  running.value = true
  abort = new AbortController()
  scrollDown()
  try {
    if (stream.value) {
      // final_only=false: we want raw chunks and split thinking locally.
      const res = await fetch('/v1/chat/completions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body({ stream: true, final_only: false })),
        signal: abort.signal,
      })
      if (!res.ok || !res.body) {
        const err = await res.json().catch(() => ({ error: res.statusText }))
        throw new Error(err.error || res.statusText)
      }
      const reader = res.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      let finished = false
      while (!finished) {
        const { value, done } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        let i
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, i)
          buf = buf.slice(i + 2)
          for (const line of chunk.split('\n')) {
            if (!line.startsWith('data: ')) continue
            const data = line.slice(6)
            if (data === '[DONE]') {
              finished = true
              continue
            }
            const obj = JSON.parse(data)
            if (obj.error) throw new Error(obj.error)
            const delta = obj.choices?.[0]?.delta?.content
            if (delta) {
              messages.value[idx].content += delta
              scrollDown()
            }
            if (obj.ozek_finish_reason) messages.value[idx].stats = { finish_reason: obj.ozek_finish_reason }
          }
        }
      }
      reader.cancel().catch(() => {})
      const h = (await api.history()).history
      if (h.length) messages.value[idx].stats = h[h.length - 1]
    } else {
      const res = await fetch('/v1/chat/completions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body({ final_only: false })),
        signal: abort.signal,
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.error || res.statusText)
      messages.value[idx].content = data.raw ?? data.choices?.[0]?.message?.content ?? ''
      messages.value[idx].stats = { ...data.ozek_stats, parsed: data.parsed, parse_error: data.parse_error }
    }
  } catch (e) {
    if ((e as Error).name !== 'AbortError') messages.value[idx].error = (e as Error).message
  } finally {
    running.value = false
    abort = null
    scrollDown()
  }
}

async function stop() {
  await api.cancelGenerate().catch(() => {})
  abort?.abort()
}

function clearChat() {
  messages.value = []
}

const slotNote = computed(() => {
  if (state.status?.loading) return `Loading ${state.status.loading.split('/').pop()}…`
  if (!state.status?.runtime.ready) return 'No model loaded — the preset model loads on the first message.'
  return ''
})
</script>

<template>
  <div class="page-head">
    <div>
      <h1>Playground</h1>
      <p>Try a preset end-to-end through <code>/v1/chat/completions</code>.</p>
    </div>
    <button class="btn" :disabled="!messages.length" @click="clearChat"><Icon name="trash" /> Clear</button>
  </div>

  <div class="grid" style="grid-template-columns: 1fr 280px; align-items: start">
    <div class="card" style="display: flex; flex-direction: column; height: calc(100vh - 170px); padding: 0">
      <div ref="scroller" style="flex: 1; overflow: auto; padding: 16px 18px" class="col">
        <div v-if="!messages.length" class="empty">Send a message to test the selected preset.</div>
        <div
          v-for="(m, i) in messages"
          :key="i"
          :style="{
            alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start',
            maxWidth: '85%',
            background: m.role === 'user' ? 'var(--accent-bg)' : 'var(--panel-2)',
            border: '1px solid var(--border)',
            borderRadius: '10px',
            padding: '9px 13px',
          }"
        >
          <template v-if="m.role === 'assistant'">
            <details v-if="split(m.content).thinking" :open="showThinking" style="margin-bottom: 6px">
              <summary class="small muted" style="cursor: pointer">thinking</summary>
              <div class="small muted" style="white-space: pre-wrap; margin-top: 4px">{{ split(m.content).thinking }}</div>
            </details>
            <div style="white-space: pre-wrap">{{ split(m.content).answer }}<span v-if="running && i === messages.length - 1" class="spinner" style="margin-left: 6px; vertical-align: middle" /></div>
            <div v-if="m.error" class="callout error small" style="margin-top: 6px">{{ m.error }}</div>
            <div v-if="m.stats" class="small faint" style="margin-top: 6px">
              <template v-if="m.stats.generation_tps != null">
                {{ m.stats.generation_tokens }} tok · {{ m.stats.generation_tps }} tok/s · TTFT {{ m.stats.ttft_s }}s ·
              </template>
              finish={{ m.stats.finish_reason }}
              <template v-if="m.stats.parse_error"> · parse_error: {{ m.stats.parse_error }}</template>
            </div>
            <pre v-if="m.stats?.parsed" class="logbox small" style="margin-top: 6px">{{ JSON.stringify(m.stats.parsed, null, 2) }}</pre>
          </template>
          <div v-else style="white-space: pre-wrap">{{ m.content }}</div>
        </div>
      </div>
      <div style="border-top: 1px solid var(--border); padding: 12px 14px">
        <div v-if="slotNote" class="small muted" style="margin-bottom: 6px">{{ slotNote }}</div>
        <div class="row" style="flex-wrap: nowrap; align-items: flex-end">
          <textarea
            v-model="input"
            rows="2"
            placeholder="Message… (Enter to send, Shift+Enter for newline)"
            style="min-height: 44px"
            @keydown.enter.exact.prevent="send"
          />
          <button v-if="running" class="btn danger" @click="stop"><Icon name="stop" /> Stop</button>
          <button v-else class="btn primary" :disabled="!input.trim()" @click="send"><Icon name="play" /> Send</button>
        </div>
      </div>
    </div>

    <div class="card col" style="gap: 12px">
      <label class="field">
        <span class="field-label">Preset</span>
        <select v-model="preset">
          <option value="">(server default)</option>
          <option v-for="p in presets" :key="p" :value="p">{{ p }}</option>
        </select>
        <RouterLink v-if="preset" :to="{ path: '/config', query: { preset } }" class="small">Edit preset →</RouterLink>
      </label>
      <label class="field">
        <span class="field-label">System prompt override</span>
        <textarea v-model="system" rows="3" :placeholder="presetBodies[preset]?.system || '(none)'" />
      </label>
      <div class="grid grid-2">
        <label class="field">
          <span class="field-label">max_tokens</span>
          <input v-model.number="maxTokens" type="number" min="1" placeholder="preset" />
        </label>
        <label class="field">
          <span class="field-label">temperature</span>
          <input v-model.number="temperature" type="number" min="0" max="2" step="0.05" placeholder="preset" />
        </label>
      </div>
      <label class="check small"><input v-model="stream" type="checkbox" /> Stream tokens</label>
      <label class="check small"><input v-model="showThinking" type="checkbox" /> Expand thinking</label>
      <div class="small faint">
        Non-streaming mode returns full stats and parsed JSON for presets with <code>response_format: json</code>.
      </div>
    </div>
  </div>
</template>
