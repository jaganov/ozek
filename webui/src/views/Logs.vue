<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { api } from '../api'
import Icon from '../components/Icon.vue'
import { time } from '../format'
import { toastError, usePoll } from '../store'
import type { LogLine } from '../types'

const lines = ref<LogLine[]>([])
const source = ref('')
const level = ref('')
const query = ref('')
const follow = ref(true)
const paused = ref(false)
const box = ref<HTMLElement | null>(null)
const MAX = 3000

async function poll() {
  if (paused.value) return
  const after = lines.value.length ? lines.value[lines.value.length - 1].id : 0
  try {
    const r = await api.logs(after)
    if (r.lines.length) {
      lines.value.push(...r.lines)
      if (lines.value.length > MAX) lines.value.splice(0, lines.value.length - MAX)
      if (follow.value) nextTick(() => box.value && (box.value.scrollTop = box.value.scrollHeight))
    }
  } catch {
    /* offline banner */
  }
}
usePoll(poll, 1500)

const sources = computed(() => [...new Set(lines.value.map((l) => l.source))].sort())
const shown = computed(() => {
  const q = query.value.toLowerCase()
  return lines.value.filter(
    (l) =>
      (!source.value || l.source === source.value) &&
      (!level.value || l.level === level.value) &&
      (!q || l.msg.toLowerCase().includes(q)),
  )
})

async function clear() {
  try {
    await api.clearLogs()
    lines.value = []
  } catch (e) {
    toastError(e)
  }
}

function download() {
  const text = shown.value.map((l) => `${new Date(l.ts * 1000).toISOString()} [${l.level}] ${l.source}: ${l.msg}`).join('\n')
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }))
  a.download = `ozek-${Date.now()}.log`
  a.click()
}

const levelColor: Record<string, string> = { info: 'var(--muted)', warn: 'var(--amber)', error: 'var(--red)' }
</script>

<template>
  <div class="page-head">
    <div>
      <h1>Logs</h1>
      <p>Server events, API requests, generations and jobs (in-memory, last 2000 lines).</p>
    </div>
    <div class="row">
      <input v-model="query" placeholder="Filter text…" style="width: 200px" />
      <select v-model="source" style="width: 130px">
        <option value="">all sources</option>
        <option v-for="s in sources" :key="s" :value="s">{{ s }}</option>
      </select>
      <select v-model="level" style="width: 110px">
        <option value="">all levels</option>
        <option value="info">info</option>
        <option value="warn">warn</option>
        <option value="error">error</option>
      </select>
      <label class="check small"><input v-model="follow" type="checkbox" /> follow</label>
      <label class="check small"><input v-model="paused" type="checkbox" /> pause</label>
      <button class="btn sm" @click="download"><Icon name="download" /> Save</button>
      <button class="btn sm danger" @click="clear"><Icon name="trash" /> Clear</button>
    </div>
  </div>

  <div ref="box" class="logbox" style="height: calc(100vh - 160px)">
    <div v-if="!shown.length" class="faint">No log lines{{ lines.length ? ' match the filter' : ' yet' }}.</div>
    <div v-for="l in shown" :key="l.id">
      <span class="faint">{{ time(l.ts) }}</span>
      <span :style="{ color: levelColor[l.level], margin: '0 6px' }">{{ l.level.padEnd(5) }}</span>
      <span style="color: var(--blue)">{{ l.source.padEnd(8) }}</span>
      {{ l.msg }}
    </div>
  </div>
</template>
