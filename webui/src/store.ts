import { onBeforeUnmount, onMounted, reactive } from 'vue'
import { api, ApiError } from './api'
import type { Job, StatusResponse } from './types'

interface Toast {
  id: number
  kind: 'info' | 'ok' | 'error'
  text: string
}

export const state = reactive({
  status: null as StatusResponse | null,
  offline: false,
  authRequired: false,
  toasts: [] as Toast[],
  lastJobs: {} as Record<string, Job['status']>,
})

let toastId = 0

export function toast(text: string, kind: Toast['kind'] = 'info', ms = 4500) {
  const id = ++toastId
  state.toasts.push({ id, kind, text })
  setTimeout(() => {
    const i = state.toasts.findIndex((t) => t.id === id)
    if (i >= 0) state.toasts.splice(i, 1)
  }, ms)
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.message
  if (e instanceof Error) return e.message
  return String(e)
}

export function toastError(e: unknown) {
  toast(errorText(e), 'error', 7000)
}

const jobListeners = new Set<(job: Job) => void>()

/** Called when a job finishes (done / error / cancelled). */
export function onJobFinished(fn: (job: Job) => void) {
  onMounted(() => jobListeners.add(fn))
  onBeforeUnmount(() => jobListeners.delete(fn))
}

let timer: number | undefined

export async function refreshStatus() {
  try {
    const s = await api.status()
    state.status = s
    state.offline = false
    state.authRequired = false
    const activeIds = new Set(s.jobs_active.map((j) => j.id))
    for (const j of s.jobs_active) state.lastJobs[j.id] = j.status
    // Jobs that were active and disappeared from the active list just finished.
    const finished = Object.keys(state.lastJobs).filter((id) => !activeIds.has(id))
    for (const id of finished) {
      delete state.lastJobs[id]
      api
        .job(id)
        .then((job) => {
          if (job.status === 'done') toast(`${job.kind} finished: ${job.title}`, 'ok')
          else if (job.status === 'error') toast(`${job.kind} failed: ${job.error}`, 'error', 9000)
          jobListeners.forEach((fn) => fn(job))
        })
        .catch(() => {})
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) state.authRequired = true
    else state.offline = true
  }
}

export function startPolling(ms = 2000) {
  if (timer) return
  refreshStatus()
  timer = window.setInterval(refreshStatus, ms)
}

export function trackJob(job: Job) {
  state.lastJobs[job.id] = job.status
  refreshStatus()
}

/** Poll a function on an interval while the component is mounted. */
export function usePoll(fn: () => unknown, ms: number) {
  let t: number | undefined
  onMounted(() => {
    fn()
    t = window.setInterval(fn, ms)
  })
  onBeforeUnmount(() => window.clearInterval(t))
}
