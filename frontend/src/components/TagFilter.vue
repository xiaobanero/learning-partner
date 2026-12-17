<script setup lang="ts">
const selected = defineModel<string[]>('selected', { default: () => [] })
defineProps<{ suggestions: string[] }>()

function toggle(tag: string) {
  const current = selected.value || []
  selected.value = current.includes(tag) ? current.filter(item => item !== tag) : [...current, tag]
}
</script>

<template>
  <fieldset class="tag-filter">
    <legend>标签</legend>
    <p v-if="!suggestions.length">还没有标签</p>
    <label v-for="tag in suggestions" :key="tag">
      <input type="checkbox" :checked="selected.includes(tag)" @change="toggle(tag)" />
      <span>{{ tag }}</span>
    </label>
  </fieldset>
</template>

<style scoped>
.tag-filter { border: 1px solid var(--line); border-radius: 8px; display: grid; gap: 6px; min-width: 0; padding: 8px; }
.tag-filter label { display: flex; gap: 6px; align-items: flex-start; min-width: 0; overflow-wrap: anywhere; }
.tag-filter span { overflow-wrap: anywhere; }
</style>
