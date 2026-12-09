<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { GROUPS, PARAMS, type ParamDef } from '../params'

const props = defineProps<{ modelValue: Record<string, any>; hideModel?: boolean; profiles?: string[] }>()
const emit = defineEmits<{ 'update:modelValue': [value: Record<string, any>] }>()

const KNOWN = new Set(PARAMS.map((p) => p.key))
const advanced = ref(false)
const schemaText = ref('')
const schemaError = ref('')

const ADVANCED_GROUPS = new Set(['structured'])
const ADVANCED_KEYS = new Set(['min_p', 'repetition_penalty', 'seed', 'timeout_s'])

watch(
  () => props.modelValue.schema,
  (s) => {
    const text = s == null ? '' : typeof s === 'string' ? s : JSON.stringify(s, null, 2)
    if (text !== schemaText.value) schemaText.value = text
  },
  { immediate: true },
)

const groups = computed(() =>
  GROUPS.map((g) => ({
    ...g,
    params: PARAMS.filter(
      (p) =>
        p.group === g.id &&
        !(props.hideModel && (p.key === 'model' || p.key === 'profile')) &&
        (advanced.value || !(ADVANCED_GROUPS.has(p.group) || ADVANCED_KEYS.has(p.key)) || props.modelValue[p.key] != null),
    ),
  })).filter((g) => g.params.length),
)

const unknownKeys = computed(() => Object.keys(props.modelValue).filter((k) => !KNOWN.has(k)))

function set(key: string, value: unknown) {
  const next = { ...props.modelValue }
  if (value === undefined || value === null || value === '' || (Array.isArray(value) && !value.length)) delete next[key]
  else next[key] = value
  emit('update:modelValue', next)
}

function numInput(p: ParamDef, raw: string) {
  if (raw.trim() === '') return set(p.key, undefined)
  const n = p.kind === 'int' ? parseInt(raw, 10) : parseFloat(raw)
  set(p.key, isNaN(n) ? undefined : n)
}

function boolValue(key: string): string {
  const v = props.modelValue[key]
  return v === true ? 'true' : v === false ? 'false' : ''
}

function stopText(): string {
  const v = props.modelValue.stop
  const arr = v == null ? [] : Array.isArray(v) ? v : [v]
  return arr.map((s: string) => s.replace(/\\/g, '\\\\').replace(/\n/g, '\\n').replace(/\t/g, '\\t')).join('\n')
}

function setStop(text: string) {
  const arr = text
    .split('\n')
    .filter((l) => l.length)
    .map((l) => l.replace(/\\n/g, '\n').replace(/\\t/g, '\t').replace(/\\\\/g, '\\'))
  set('stop', arr)
}

function commitSchema() {
  const t = schemaText.value.trim()
  if (!t) {
    schemaError.value = ''
    return set('schema', undefined)
  }
  try {
    set('schema', JSON.parse(t))
    schemaError.value = ''
  } catch (e) {
    schemaError.value = (e as Error).message
  }
}
</script>

<template>
  <div class="col" style="gap: 18px">
    <div v-for="g in groups" :key="g.id">
      <div class="row" style="margin-bottom: 8px">
        <h3>{{ g.label }}</h3>
      </div>
      <div class="grid" :class="g.id === 'model' ? '' : 'grid-3'">
        <label v-for="p in g.params" :key="p.key" class="field" :style="p.kind === 'text' || p.kind === 'json' ? 'grid-column: 1 / -1' : ''">
          <span class="field-label">
            {{ p.label }} <code class="faint" style="font-size: 10.5px">{{ p.key }}</code>
          </span>

          <template v-if="p.kind === 'string' && p.key === 'profile' && profiles?.length">
            <select :value="modelValue.profile ?? ''" @change="set('profile', ($event.target as HTMLSelectElement).value)">
              <option value="">(none)</option>
              <option v-for="pr in profiles" :key="pr" :value="pr">{{ pr }}</option>
            </select>
          </template>
          <input
            v-else-if="p.kind === 'string'"
            :value="modelValue[p.key] ?? ''"
            :placeholder="p.placeholder"
            :list="p.key === 'model' ? 'local-models' : undefined"
            class="mono"
            @change="set(p.key, ($event.target as HTMLInputElement).value.trim())"
          />
          <textarea
            v-else-if="p.kind === 'text'"
            :value="modelValue[p.key] ?? ''"
            rows="3"
            @change="set(p.key, ($event.target as HTMLTextAreaElement).value)"
          />
          <div v-else-if="p.kind === 'float' || p.kind === 'int'" class="row" style="flex-wrap: nowrap">
            <input
              v-if="p.kind === 'float' && p.max != null && p.max <= 2"
              type="range"
              :min="p.min"
              :max="p.max"
              :step="p.step"
              :value="modelValue[p.key] ?? p.min ?? 0"
              style="flex: 1; padding: 0"
              @input="numInput(p, ($event.target as HTMLInputElement).value)"
            />
            <input
              type="number"
              :min="p.min"
              :max="p.max"
              :step="p.step"
              :value="modelValue[p.key] ?? ''"
              placeholder="default"
              :style="p.kind === 'float' && p.max != null && p.max <= 2 ? 'width: 90px; flex: none' : ''"
              @change="numInput(p, ($event.target as HTMLInputElement).value)"
            />
          </div>
          <select
            v-else-if="p.kind === 'bool'"
            :value="boolValue(p.key)"
            @change="
              set(
                p.key,
                ($event.target as HTMLSelectElement).value === '' ? undefined : ($event.target as HTMLSelectElement).value === 'true',
              )
            "
          >
            <option value="">(default)</option>
            <option value="true">true</option>
            <option value="false">false</option>
          </select>
          <select
            v-else-if="p.kind === 'select'"
            :value="modelValue[p.key] ?? ''"
            @change="set(p.key, ($event.target as HTMLSelectElement).value)"
          >
            <option value="">(default)</option>
            <option v-for="o in p.options" :key="o" :value="o">{{ o }}</option>
          </select>
          <textarea
            v-else-if="p.kind === 'stop'"
            class="code"
            rows="2"
            :value="stopText()"
            placeholder="(none)"
            @change="setStop(($event.target as HTMLTextAreaElement).value)"
          />
          <template v-else-if="p.kind === 'json'">
            <textarea v-model="schemaText" class="code" rows="6" placeholder='{"type": "object", "properties": {...}}' @blur="commitSchema" />
            <span v-if="schemaError" class="field-help" style="color: var(--red)">{{ schemaError }}</span>
          </template>
          <span class="field-help">{{ p.help }}</span>
        </label>
      </div>
    </div>

    <div class="row">
      <label class="check small muted">
        <input v-model="advanced" type="checkbox" /> Show advanced fields (structured output, min_p, seed, timeout…)
      </label>
    </div>
    <div v-if="unknownKeys.length" class="callout warn small">
      Unknown keys kept as-is (ignored by Ozek): <code v-for="k in unknownKeys" :key="k">{{ k }}</code>
    </div>
  </div>
</template>
