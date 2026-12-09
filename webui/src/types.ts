export type Format = 'mlx' | 'hf' | 'gguf' | 'unknown'

export interface Quant {
  kind: string
  bits: number | null
  group_size: number | null
  mode: string | null
  mixed: boolean
}

export interface Fit {
  level: 'ok' | 'tight' | 'too_big' | 'unknown'
  ram_estimate: number | null
  budget: number | null
}

export interface ModelInfo {
  id: string
  name: string
  path: string
  source: 'local' | 'hf_cache'
  repo_id?: string
  format: Format
  loadable: boolean
  convertible: boolean
  model_type: string | null
  architectures: string[] | null
  arch_supported: boolean | null
  quant: Quant | null
  dtype: string | null
  params: number | null
  context_length: number | null
  size_bytes: number
  files: number
  custom_code: boolean
  harmony: boolean
  thinking: boolean
  has_chat_template: boolean
  deletable: boolean
  used_by: string[]
  loaded: boolean
  fit: Fit
}

export interface ModelsResponse {
  models_dir: string
  models_dir_exists: boolean
  local: ModelInfo[]
  hf_cache: ModelInfo[]
  loaded: string | null
}

export interface HubResult {
  id: string
  downloads: number | null
  likes: number | null
  last_modified: string | null
  library_name: string | null
  pipeline_tag: string | null
  gated: boolean | string | null
  is_mlx: boolean
  quant: string | null
  tags: string[]
}

export interface PresetSuggestion {
  name: string
  preset: Record<string, any>
  notes: string[]
  fit: Fit
}

export interface ConversionSuggestion {
  q_bits: number
  q_group_size: number
  recipe: string | null
  dtype: string | null
  trust_remote_code: boolean
  dest_name: string
  estimates: Record<string, number>
}

export interface HubModel extends Omit<ModelInfo, 'source' | 'id' | 'path' | 'deletable' | 'used_by' | 'loaded' | 'fit' | 'files'> {
  repo_id: string
  revision: string | null
  url: string
  tags: string[]
  license: string | null
  gated: boolean | string | null
  downloads: number | null
  likes: number | null
  last_modified: string | null
  pipeline_tag: string | null
  library_name: string | null
  plan: { ignore_patterns: string[]; files: { name: string; size: number }[]; total_bytes: number; skipped: number }
}

export interface HubModelResponse {
  model: HubModel
  preset: PresetSuggestion
  conversion: ConversionSuggestion | null
  dest_name: string
  local_copy: string | null
  in_hf_cache: boolean
  models_dir: string
}

export interface SuggestResponse {
  model: ModelInfo
  preset: PresetSuggestion
  conversion: ConversionSuggestion
  convert_source: string
}

export interface Job {
  id: string
  kind: 'download' | 'convert' | 'load'
  title: string
  params: Record<string, any>
  status: 'queued' | 'running' | 'done' | 'error' | 'cancelled'
  stage: string
  progress: number | null
  bytes_done: number
  bytes_total: number
  speed_bps: number
  eta_s: number | null
  created: number
  started: number | null
  finished: number | null
  error: string | null
  result: Record<string, any>
  parent: string | null
  log?: { id: number; ts: number; msg: string }[]
  log_tail?: string[]
}

export interface RuntimeInfo {
  version: string
  ready: boolean
  busy: boolean
  model: string | null
  load_s: number
  requests: number
  peak_memory_gb: number
  rss_gb: number
  last: Record<string, any> | null
}

export interface SystemInfo {
  platform: string
  machine: string
  chip: string
  python: string
  memory_total: number
  memory_used: number | null
  disk: { total: number; used: number; free: number }
  models_dir: string
}

export interface StatusResponse {
  runtime: RuntimeInfo
  loading: string | null
  config: {
    path: string | null
    is_example: boolean
    write_path: string
    default_profile: string | null
    default_model: string | null
    presets: number
    models_dir: string
  }
  jobs_active: Job[]
  system: SystemInfo
  server_time: number
}

export interface Validation {
  errors: string[]
  warnings: string[]
}

export interface ConfigState {
  active_path: string | null
  write_path: string
  is_example: boolean
  text: string
  data: Record<string, any>
  models_dir: string
  search_paths: { path: string; exists: boolean }[]
  validation: Validation
}

export interface LogLine {
  id: number
  ts: number
  level: 'info' | 'warn' | 'error'
  source: string
  msg: string
}
