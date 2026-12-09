<script setup lang="ts">
import { computed } from 'vue'
import { bytes, duration } from '../format'
import type { Job } from '../types'
import Icon from './Icon.vue'
import ProgressBar from './ProgressBar.vue'

const props = defineProps<{ job: Job; compact?: boolean }>()
const emit = defineEmits<{ cancel: [id: string]; open: [id: string] }>()

const active = computed(() => props.job.status === 'running' || props.job.status === 'queued')
const statusCls = computed(
  () =>
    ({ running: 'blue', queued: '', done: 'green', error: 'red', cancelled: 'amber' })[props.job.status] || '',
)
const elapsed = computed(() => {
  const j = props.job
  if (!j.started) return null
  return (j.finished || Date.now() / 1000) - j.started
})
const pct = computed(() => (props.job.progress == null ? null : Math.round(props.job.progress * 100)))
</script>

<template>
  <div class="card" style="padding: 12px 14px">
    <div class="row" style="margin-bottom: 8px">
      <span class="badge" :class="statusCls">{{ job.status }}</span>
      <span class="badge">{{ job.kind }}</span>
      <strong class="ellipsis" style="flex: 1; min-width: 0" :title="job.title">{{ job.title }}</strong>
      <button v-if="!compact" class="btn ghost sm" @click="emit('open', job.id)">Log</button>
      <button v-if="active && job.kind !== 'load'" class="btn danger sm" @click="emit('cancel', job.id)">
        <Icon name="stop" /> Cancel
      </button>
    </div>
    <ProgressBar
      v-if="active || job.status === 'done'"
      :value="job.status === 'done' ? 1 : job.progress"
    />
    <div class="row small muted" style="margin-top: 6px">
      <span v-if="job.stage">{{ job.stage }}</span>
      <span v-if="pct != null && active">· {{ pct }}%</span>
      <span v-if="job.bytes_total">· {{ bytes(job.bytes_done) }} / {{ bytes(job.bytes_total) }}</span>
      <span v-if="active && job.speed_bps > 1">· {{ bytes(job.speed_bps) }}/s</span>
      <span v-if="active && job.eta_s">· ETA {{ duration(job.eta_s) }}</span>
      <span class="spacer" />
      <span v-if="elapsed != null">{{ duration(elapsed) }}</span>
    </div>
    <div v-if="job.error" class="callout error small" style="margin-top: 8px">{{ job.error }}</div>
    <div v-else-if="!compact && job.log_tail?.length && active" class="mono small faint ellipsis" style="margin-top: 6px">
      {{ job.log_tail[job.log_tail.length - 1] }}
    </div>
    <div v-if="job.status === 'done' && job.result?.preset" class="small" style="margin-top: 6px">
      Preset <code>{{ job.result.preset }}</code> saved.
    </div>
  </div>
</template>
