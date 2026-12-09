<script setup lang="ts">
defineProps<{ value: number | null; error?: boolean }>()
</script>

<template>
  <div
    class="progress"
    :class="{ indeterminate: value == null, error }"
    role="progressbar"
    :aria-valuenow="value == null ? undefined : Math.round(value * 100)"
  >
    <div :style="{ width: `${Math.max(2, (value ?? 0) * 100)}%` }" />
  </div>
</template>
