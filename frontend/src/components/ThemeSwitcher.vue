<script setup lang="ts">
import { computed } from 'vue'
import { Monitor, Moon, Sun } from 'lucide-vue-next'
import {
  THEME_LABELS, THEME_PREFERENCES, useTheme, type ThemePreference,
} from '../stores/theme'

defineProps<{ compact?: boolean }>()

const theme = useTheme()
const icons = { system: Monitor, light: Sun, dark: Moon }
const resolvedLabel = computed(() => theme.resolved === 'dark' ? '暗色' : '亮色')
const currentLabel = computed(() => THEME_LABELS[theme.preference])
const nextPreference = computed<ThemePreference>(() => {
  const index = THEME_PREFERENCES.indexOf(theme.preference)
  return THEME_PREFERENCES[(index + 1) % THEME_PREFERENCES.length]
})
const cycleTitle = computed(() => (
  `主题：${currentLabel.value}（当前${resolvedLabel.value}，点击切换为${THEME_LABELS[nextPreference.value]}）`
))
const descriptions: Record<ThemePreference, string> = {
  system: '随系统外观自动切换',
  light: '白色内容面与浅灰背景',
  dark: '深色内容面与独立图表色板',
}

function cycle() {
  theme.cyclePreference()
}
function select(option: ThemePreference) {
  theme.setPreference(option)
}
</script>

<template>
  <button
    v-if="compact"
    type="button"
    class="theme-cycle"
    :aria-label="cycleTitle"
    :title="cycleTitle"
    @click="cycle"
  >
    <component :is="icons[theme.preference]" aria-hidden="true" />
    <span class="theme-cycle-label">{{ currentLabel }}</span>
  </button>
  <fieldset v-else class="theme-options" aria-label="主题">
    <legend class="visually-hidden">主题</legend>
    <label
      v-for="option in THEME_PREFERENCES"
      :key="option"
      class="theme-option"
      :class="{ checked: theme.preference === option }"
    >
      <input
        type="radio"
        name="study-buddy-theme"
        :value="option"
        :checked="theme.preference === option"
        :aria-label="THEME_LABELS[option]"
        @change="select(option)"
      />
      <component :is="icons[option]" aria-hidden="true" />
      <span class="theme-option-text">
        <strong>{{ THEME_LABELS[option] }}</strong>
        <small>
          {{ option === 'system' ? `${descriptions.system}（当前${resolvedLabel}）` : descriptions[option] }}
        </small>
      </span>
    </label>
  </fieldset>
</template>

<style scoped>
.visually-hidden {
  position: absolute; width: 1px; height: 1px; overflow: hidden;
  clip: rect(0, 0, 0, 0); white-space: nowrap;
}
.theme-cycle {
  gap: 6px; padding: 7px 10px; border: 1px solid var(--line);
  background: var(--surface); color: var(--text); white-space: nowrap;
}
button.theme-cycle:not(:disabled):hover {
  background: var(--action-soft); color: var(--action); border-color: var(--line-strong);
}
.theme-cycle svg { width: 17px; height: 17px; }
.theme-cycle-label { font-size: 13px; }
.theme-options {
  border: 0; margin: 0; padding: 0; min-width: 0;
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px;
}
.theme-option {
  display: flex; align-items: center; gap: 9px; min-width: 0;
  padding: 10px 12px; border: 1px solid var(--line); border-radius: 10px;
  background: var(--surface); color: var(--text); cursor: pointer;
}
.theme-option:hover { border-color: var(--line-strong); background: var(--surface-muted); }
.theme-option.checked { border-color: var(--action); background: var(--action-soft); }
.theme-option input { width: 16px; height: 16px; margin: 0; flex: none; accent-color: var(--action); }
.theme-option svg { width: 18px; height: 18px; flex: none; color: var(--action); }
.theme-option-text { display: grid; gap: 2px; min-width: 0; }
.theme-option-text strong { font-size: 14px; }
.theme-option-text small { font-size: 12px; line-height: 1.45; color: var(--text-muted); }
@media (max-width: 959px) {
  .theme-cycle-label { display: none; }
}
@media (max-width: 730px) {
  .theme-options { grid-template-columns: minmax(0, 1fr); }
}
</style>
