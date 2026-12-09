<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { api } from '../api'
import Icon from '../components/Icon.vue'
import JobCard from '../components/JobCard.vue'
import Modal from '../components/Modal.vue'
import { time } from '../format'
import { toastError, usePoll } from '../store'
import type { Job } from '../types'

const jobs = ref<Job[]>([])
const openId = ref<string | null>(null)
const logLines = ref<{ id: number; ts: number; msg: string }[]>([])
const openJob = ref<Job | null>(null)
const logBox = ref<HTMLElement | null>(null)

async function refresh() {
  try {
    jobs.value = (await api.jobs()).jobs
  } catch {
    /* offline banner */
  }
}
usePoll(refresh, 1200)

const active = computed(() => jobs.value.filter((j) => j.status === 'running' || j.status === 'queued'))
const finished = computed(() => jobs.value.filter((j) => j.status !== 'running' && j.status !== 'queued'))

async function cancel(id: string) {
  try {
    await api.cancelJob(id)
    refresh()
  } catch (e) {
    toastError(e)
  }
}

async function clear() {
  await api.clearJobs().catch(toastError)
  refresh()
}

let logTimer: number | undefined
async function pollLog() {
  if (!openId.value) return
  const after = logLines.value.length ? logLines.value[logLines.value.length - 1].id : 0
  try {
    const j = await api.job(openId.value, after)
    openJob.value = j
    if (j.log?.length) {
      const box = logBox.value
      const atBottom = !box || box.scrollHeight - box.scrollTop - box.clientHeight < 40
      logLines.value.push(...j.log)
      if (atBottom) nextTick(() => logBox.value && (logBox.value.scrollTop = logBox.value.scrollHeight))
    }
  } catch {
    /* ignore */
  }
}

watch(openId, (id) => {
  window.clearInterval(logTimer)
  logLines.value = []
  openJob.value = null
  if (id) {
    pollLog()
    logTimer = window.setInterval(pollLog, 1000)
  }
})
onBeforeUnmount(() => window.clearInterval(logTimer))
</script>

<template>
  <div class="page-head">
    <div>
      <h1>Jobs</h1>
      <p>Downloads, conversions and model loads. Jobs live in memory until the server restarts.</p>
    </div>
    <button class="btn" :disabled="!finished.length" @click="clear"><Icon name="trash" /> Clear finished</button>
  </div>

  <div v-if="!jobs.length" class="card empty">
    No jobs yet. Start one from <RouterLink to="/hub">Hugging Face</RouterLink> or <RouterLink to="/models">Models</RouterLink>.
  </div>

  <div v-if="active.length" class="col" style="margin-bottom: 20px">
    <h2 style="margin-bottom: 4px">Running</h2>
    <JobCard v-for="j in active" :key="j.id" :job="j" @cancel="cancel" @open="openId = $event" />
  </div>
  <div v-if="finished.length" class="col">
    <h2 style="margin-bottom: 4px">Finished</h2>
    <JobCard v-for="j in finished" :key="j.id" :job="j" @cancel="cancel" @open="openId = $event" />
  </div>

  <Modal v-if="openId" :title="openJob?.title || 'Job log'" wide @close="openId = null">
    <div v-if="openJob" class="row small muted" style="margin-bottom: 10px">
      <span class="badge">{{ openJob.kind }}</span>
      <span class="badge">{{ openJob.status }}</span>
      <span>{{ openJob.stage }}</span>
    </div>
    <div ref="logBox" class="logbox" style="height: 55vh">
      <div v-for="l in logLines" :key="l.id">
        <span class="faint">{{ time(l.ts) }}</span> {{ l.msg }}
      </div>
      <div v-if="!logLines.length" class="faint">No output yet…</div>
    </div>
    <template #foot>
      <button
        v-if="openJob && (openJob.status === 'running' || openJob.status === 'queued') && openJob.kind !== 'load'"
        class="btn danger"
        @click="cancel(openJob.id)"
      >
        <Icon name="stop" /> Cancel job
      </button>
      <button class="btn" @click="openId = null">Close</button>
    </template>
  </Modal>
</template>
