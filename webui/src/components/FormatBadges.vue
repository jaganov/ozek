<script setup lang="ts">
import { computed } from 'vue'
import { quantLabel } from '../format'
import type { Fit, Quant } from '../types'

const props = defineProps<{
  format: string
  quant?: Quant | null
  archSupported?: boolean | null
  modelType?: string | null
  thinking?: boolean
  harmony?: boolean
  fit?: Fit | null
  loaded?: boolean
}>()

const fmt = computed(() => {
  switch (props.format) {
    case 'mlx':
      return { cls: 'green', label: 'MLX', title: 'MLX weights — loads in Ozek' }
    case 'hf':
      return { cls: 'amber', label: 'HF', title: 'Hugging Face weights — convert to MLX for quantized, fast loads' }
    case 'gguf':
      return { cls: 'red', label: 'GGUF', title: 'llama.cpp format — not supported by MLX' }
    default:
      return { cls: '', label: '?', title: 'No recognizable weights (incomplete download?)' }
  }
})
</script>

<template>
  <span class="row" style="gap: 5px">
    <span v-if="loaded" class="badge green" title="Currently loaded in the runtime slot">● loaded</span>
    <span class="badge" :class="fmt.cls" :title="fmt.title">{{ fmt.label }}</span>
    <span v-if="quant" class="badge blue">{{ quantLabel(quant) }}</span>
    <span v-if="modelType" class="badge" :class="archSupported === false ? 'red' : ''" :title="archSupported === false ? 'Architecture not supported by installed mlx-lm' : 'model_type'">
      {{ modelType }}{{ archSupported === false ? ' ✕' : '' }}
    </span>
    <span v-if="harmony" class="badge violet" title="Harmony channels (analysis / final)">harmony</span>
    <span v-else-if="thinking" class="badge violet" title="Thinking / reasoning chat template">thinking</span>
    <span v-if="fit && fit.level === 'too_big'" class="badge red" title="Likely does not fit in GPU memory">too big</span>
    <span v-else-if="fit && fit.level === 'tight'" class="badge amber" title="Tight on memory">tight RAM</span>
  </span>
</template>
