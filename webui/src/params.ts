// Preset fields: types + help text shown in the editor and the Help page.

export type ParamKind = 'string' | 'text' | 'int' | 'float' | 'bool' | 'select' | 'stop' | 'json'

export interface ParamDef {
  key: string
  label: string
  kind: ParamKind
  group: 'model' | 'sampling' | 'output' | 'limits' | 'structured'
  help: string
  min?: number
  max?: number
  step?: number
  options?: string[]
  placeholder?: string
}

export const PARAMS: ParamDef[] = [
  {
    key: 'model',
    label: 'Model',
    kind: 'string',
    group: 'model',
    help: 'Local MLX folder (absolute path) or a Hugging Face id like mlx-community/Qwen2.5-3B-Instruct-4bit. Wins over profile.',
    placeholder: '/path/to/model or org/name',
  },
  {
    key: 'profile',
    label: 'Profile',
    kind: 'string',
    group: 'model',
    help: 'Built-in profile id (see Help → Profiles). Used only when model is empty.',
    placeholder: 'qwen25-3b-4bit',
  },
  {
    key: 'system',
    label: 'System prompt',
    kind: 'text',
    group: 'model',
    help: 'Prepended as the system message for every request using this preset.',
  },
  {
    key: 'temperature',
    label: 'Temperature',
    kind: 'float',
    group: 'sampling',
    min: 0,
    max: 2,
    step: 0.05,
    help: '0 = greedy / deterministic. 0.6–0.8 for natural chat. Higher = more random.',
  },
  {
    key: 'top_p',
    label: 'Top-p',
    kind: 'float',
    group: 'sampling',
    min: 0,
    max: 1,
    step: 0.01,
    help: 'Nucleus sampling: keep the smallest token set with cumulative probability ≥ p. 0 = off.',
  },
  {
    key: 'top_k',
    label: 'Top-k',
    kind: 'int',
    group: 'sampling',
    min: 0,
    step: 1,
    help: 'Sample only from the k most likely tokens. 0 = off.',
  },
  {
    key: 'min_p',
    label: 'Min-p',
    kind: 'float',
    group: 'sampling',
    min: 0,
    max: 1,
    step: 0.01,
    help: 'Drop tokens whose probability is below min_p × the top token. 0 = off.',
  },
  {
    key: 'repetition_penalty',
    label: 'Repetition penalty',
    kind: 'float',
    group: 'sampling',
    min: 0.5,
    max: 2,
    step: 0.01,
    help: '>1 discourages repeating tokens. Leave empty unless the model loops.',
  },
  {
    key: 'seed',
    label: 'Seed',
    kind: 'int',
    group: 'sampling',
    min: 0,
    step: 1,
    help: 'Fix the random seed for reproducible sampling.',
  },
  {
    key: 'max_tokens',
    label: 'Max tokens',
    kind: 'int',
    group: 'limits',
    min: 1,
    step: 1,
    help: 'Upper bound on generated tokens (thinking + answer).',
  },
  {
    key: 'max_context_tokens',
    label: 'Max context tokens',
    kind: 'int',
    group: 'limits',
    min: 256,
    step: 256,
    help: 'Soft RAM guard: prompt + max_tokens above this returns HTTP 400 instead of swapping.',
  },
  {
    key: 'timeout_s',
    label: 'Timeout (s)',
    kind: 'float',
    group: 'limits',
    min: 0.1,
    step: 1,
    help: 'Stop decoding after this many seconds (finish_reason=timeout).',
  },
  {
    key: 'stop',
    label: 'Stop sequences',
    kind: 'stop',
    group: 'limits',
    help: 'Truncate output at the first match. One per line; use \\n for a newline.',
  },
  {
    key: 'think',
    label: 'Think',
    kind: 'bool',
    group: 'output',
    help: 'Pass enable_thinking=true to the chat template (Qwen3-style reasoning).',
  },
  {
    key: 'final_only',
    label: 'Final only',
    kind: 'bool',
    group: 'output',
    help: 'Return only the Harmony final channel (hide thinking). Default true.',
  },
  {
    key: 'reasoning_effort',
    label: 'Reasoning effort',
    kind: 'select',
    group: 'output',
    options: ['low', 'medium', 'high', 'off'],
    help: 'Harmony models (LLM-jp thinking): how much analysis to do. off = best-effort skip.',
  },
  {
    key: 'stop_after_final',
    label: 'Stop after final',
    kind: 'bool',
    group: 'output',
    help: 'End decoding as soon as the Harmony final channel closes (finish_reason=final).',
  },
  {
    key: 'response_format',
    label: 'Response format',
    kind: 'select',
    group: 'structured',
    options: ['text', 'json'],
    help: 'json = prompt nudge + JSON extraction; result in parsed / parse_error.',
  },
  {
    key: 'schema',
    label: 'JSON schema',
    kind: 'json',
    group: 'structured',
    help: 'Optional JSON schema the reply should follow (validated after generation).',
  },
  {
    key: 'json_retries',
    label: 'JSON retries',
    kind: 'int',
    group: 'structured',
    min: 0,
    max: 5,
    step: 1,
    help: 'Re-run with a repair nudge when JSON parsing fails.',
  },
]

export const GROUPS: { id: ParamDef['group']; label: string }[] = [
  { id: 'model', label: 'Model' },
  { id: 'sampling', label: 'Sampling' },
  { id: 'limits', label: 'Limits' },
  { id: 'output', label: 'Thinking / output' },
  { id: 'structured', label: 'Structured output' },
]

export const PARAM_BY_KEY = Object.fromEntries(PARAMS.map((p) => [p.key, p]))
