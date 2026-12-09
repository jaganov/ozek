import type {
  ConfigState,
  HubModelResponse,
  HubResult,
  Job,
  LogLine,
  ModelsResponse,
  StatusResponse,
  SuggestResponse,
  Validation,
} from './types'

const TOKEN_KEY = 'ozek.adminToken'

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public body: Record<string, unknown> = {},
  ) {
    super(message)
  }
}

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function setToken(token: string) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  const res = await fetch(path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  const text = await res.text()
  let data: any = {}
  try {
    data = text ? JSON.parse(text) : {}
  } catch {
    data = { error: text }
  }
  if (!res.ok) throw new ApiError(res.status, data.error || res.statusText, data)
  return data as T
}

const enc = encodeURIComponent

export const api = {
  status: () => request<StatusResponse>('GET', '/api/status'),
  history: () => request<{ history: any[] }>('GET', '/api/history'),

  models: (hfCache = true) => request<ModelsResponse>('GET', `/api/models?hf_cache=${hfCache ? 1 : 0}`),
  suggestLocal: (source: string, id: string) =>
    request<SuggestResponse>('POST', '/api/models/suggest', { source, id }),
  deleteModel: (source: string, id: string, removePresets = false) =>
    request<{ ok: boolean; freed_bytes: number; removed_presets?: string[] }>('POST', '/api/models/delete', {
      source,
      id,
      remove_presets: removePresets,
    }),

  hubSearch: (p: { q: string; mlx: boolean; author?: string; sort?: string; limit?: number; pipeline?: string }) =>
    request<{ results: HubResult[] }>(
      'GET',
      `/api/hub/search?q=${enc(p.q)}&mlx=${p.mlx ? 1 : 0}&author=${enc(p.author || '')}&sort=${enc(
        p.sort || 'downloads',
      )}&limit=${p.limit || 30}&pipeline=${enc(p.pipeline ?? 'text-generation')}`,
    ),
  hubModel: (id: string) => request<HubModelResponse>('GET', `/api/hub/model?id=${enc(id)}`),

  download: (body: Record<string, unknown>) => request<Job>('POST', '/api/download', body),
  convert: (body: Record<string, unknown>) => request<Job>('POST', '/api/convert', body),
  jobs: () => request<{ jobs: Job[] }>('GET', '/api/jobs'),
  job: (id: string, logAfter = 0) => request<Job>('GET', `/api/jobs/${id}?log_after=${logAfter}`),
  cancelJob: (id: string) => request<Job>('POST', `/api/jobs/${id}/cancel`),
  clearJobs: () => request<{ removed: number }>('POST', '/api/jobs/clear'),

  load: (body: { model?: string; preset?: string; profile?: string; force?: boolean }) =>
    request<Job>('POST', '/api/runtime/load', body),
  unload: () => request<{ ok: boolean }>('POST', '/api/runtime/unload'),
  cancelGenerate: () => request<{ ok: boolean }>('POST', '/v1/cancel', {}),

  config: () => request<ConfigState>('GET', '/api/config'),
  saveConfigText: (text: string) => request<ConfigState>('PUT', '/api/config', { text }),
  validateConfig: (text: string) => request<Validation>('POST', '/api/config/validate', { text }),
  reloadConfig: () => request<ConfigState>('POST', '/api/config/reload'),
  savePreset: (name: string, body: Record<string, unknown>, oldName?: string) =>
    request<ConfigState>('PUT', '/api/config/preset', { name, body, old_name: oldName }),
  deletePreset: (name: string) => request<ConfigState>('DELETE', `/api/config/preset?name=${enc(name)}`),
  saveSettings: (patch: Record<string, unknown>) => request<ConfigState>('PUT', '/api/config/settings', patch),
  backups: () => request<{ backups: { name: string; size: number; mtime: number }[] }>('GET', '/api/config/backups'),
  backup: (name: string) => request<{ text: string }>('GET', `/api/config/backups/${enc(name)}`),
  profiles: () =>
    request<{ profiles: any[]; aliases: Record<string, string>; default: string }>('GET', '/api/profiles'),

  logs: (after = 0, source = '') =>
    request<{ lines: LogLine[] }>('GET', `/api/logs?after=${after}${source ? `&source=${enc(source)}` : ''}`),
  clearLogs: () => request<{ ok: boolean }>('POST', '/api/logs/clear'),
  readme: () => request<{ markdown: string }>('GET', '/api/docs/readme'),
  contract: () => request<any>('GET', '/v1/contract'),
}
