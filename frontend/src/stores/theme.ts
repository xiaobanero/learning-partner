import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

export type ThemePreference = 'system' | 'light' | 'dark'
export type ResolvedTheme = 'light' | 'dark'

export const THEME_STORAGE_KEY = 'study-buddy.theme'
export const THEME_QUERY = '(prefers-color-scheme: dark)'
export const THEME_PREFERENCES: ThemePreference[] = ['system', 'light', 'dark']
export const THEME_LABELS: Record<ThemePreference, string> = {
  system: '跟随系统',
  light: '亮色',
  dark: '暗色',
}

export interface ThemeStorage {
  getItem: (key: string) => string | null
  setItem: (key: string, value: string) => void
}

export interface ThemeRoot {
  dataset?: Record<string, string>
  style?: { colorScheme?: string }
  setAttribute?: (name: string, value: string) => void
}

export interface ThemeMediaQuery {
  matches: boolean
  addEventListener?: (type: string, listener: (event: { matches: boolean }) => void) => void
  removeEventListener?: (type: string, listener: (event: { matches: boolean }) => void) => void
  addListener?: (listener: (event: { matches: boolean }) => void) => void
  removeListener?: (listener: (event: { matches: boolean }) => void) => void
}

export interface ThemeEnvironment {
  storage?: ThemeStorage | null
  root?: ThemeRoot | null
  matchMedia?: ((query: string) => ThemeMediaQuery | null | undefined) | null
}

export function parseThemePreference(value: unknown): ThemePreference {
  return value === 'light' || value === 'dark' || value === 'system' ? value : 'system'
}

export function resolveTheme(preference: ThemePreference, systemDark: boolean): ResolvedTheme {
  if (preference === 'light') return 'light'
  if (preference === 'dark') return 'dark'
  return systemDark ? 'dark' : 'light'
}

function browserStorage(): ThemeStorage | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

function browserRoot(): ThemeRoot | null {
  try {
    return typeof document === 'undefined' ? null : document.documentElement as unknown as ThemeRoot
  } catch {
    return null
  }
}

function browserMatchMedia(): ((query: string) => ThemeMediaQuery | null) | null {
  try {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return null
    return query => window.matchMedia(query) as unknown as ThemeMediaQuery
  } catch {
    return null
  }
}

export function readStoredPreference(storage?: ThemeStorage | null): ThemePreference {
  try {
    return parseThemePreference(storage?.getItem(THEME_STORAGE_KEY))
  } catch {
    return 'system'
  }
}

export function storePreference(preference: ThemePreference, storage?: ThemeStorage | null): boolean {
  try {
    if (!storage) return false
    storage.setItem(THEME_STORAGE_KEY, preference)
    return true
  } catch {
    return false
  }
}

export function applyResolvedTheme(theme: ResolvedTheme, root?: ThemeRoot | null) {
  try {
    if (!root) return
    if (root.dataset) root.dataset.theme = theme
    else root.setAttribute?.('data-theme', theme)
    if (root.style) root.style.colorScheme = theme
  } catch {
    /* DOM 不可用或只读时保留内存中的主题状态。 */
  }
}

export function prefersReducedMotion(): boolean {
  try {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

function rgb(hex: string): [number, number, number] {
  const value = hex.trim().replace(/^#/, '')
  const full = value.length === 3
    ? value.split('').map(char => char + char).join('')
    : value
  if (!/^[0-9a-fA-F]{6}$/.test(full)) throw new Error(`无效颜色：${hex}`)
  return [
    parseInt(full.slice(0, 2), 16),
    parseInt(full.slice(2, 4), 16),
    parseInt(full.slice(4, 6), 16),
  ]
}

function luminance(hex: string) {
  const [red, green, blue] = rgb(hex).map(channel => {
    const value = channel / 255
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue
}

export function contrastRatio(first: string, second: string) {
  const a = luminance(first)
  const b = luminance(second)
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
}

export interface ChartColors {
  palette: string[]
  background: string
  text: string
  mutedText: string
  edge: string
  nodeBorder: string
  selectedBorder: string
  tooltipBackground: string
  tooltipBorder: string
  tooltipText: string
}

const CHART_PALETTES: Record<ResolvedTheme, Omit<ChartColors, 'palette'>> = {
  light: {
    background: '#ffffff',
    text: '#162745',
    mutedText: '#566782',
    edge: '#8a9bb4',
    nodeBorder: '#ffffff',
    selectedBorder: '#162745',
    tooltipBackground: '#ffffff',
    tooltipBorder: '#cbd6e6',
    tooltipText: '#162745',
  },
  dark: {
    background: '#172033',
    text: '#e8eef8',
    mutedText: '#a9b7cd',
    edge: '#7d91b0',
    nodeBorder: '#0f1726',
    selectedBorder: '#ffffff',
    tooltipBackground: '#22314c',
    tooltipBorder: '#465a7a',
    tooltipText: '#e8eef8',
  },
}

const CHART_SERIES: Record<ResolvedTheme, string[]> = {
  light: ['#3468cf', '#16a394', '#d4842f', '#8e5dd4', '#ca5370', '#528a42', '#ba6640', '#557b9f'],
  dark: ['#7aa7ff', '#4fd1c0', '#f0b35e', '#b79cff', '#ff8fa6', '#86c46b', '#e79a6f', '#8fb3d6'],
}

export function chartColors(theme: ResolvedTheme): ChartColors {
  return {
    ...CHART_PALETTES[theme],
    palette: [...CHART_SERIES[theme]],
  }
}

export const useTheme = defineStore('theme', () => {
  const preference = ref<ThemePreference>('system')
  const systemDark = ref(false)
  const initialized = ref(false)
  const resolved = computed<ResolvedTheme>(() => resolveTheme(preference.value, systemDark.value))

  let activeStorage: ThemeStorage | null | undefined
  let activeRoot: ThemeRoot | null | undefined
  let media: ThemeMediaQuery | null | undefined
  let mediaListener: ((event: { matches: boolean }) => void) | undefined

  function rootTarget() {
    if (activeRoot !== undefined) return activeRoot
    return browserRoot()
  }

  function storageTarget() {
    if (activeStorage !== undefined) return activeStorage
    return browserStorage()
  }

  function apply() {
    applyResolvedTheme(resolved.value, rootTarget())
  }

  function detachMedia() {
    if (!media || !mediaListener) return
    try {
      if (media.removeEventListener) media.removeEventListener('change', mediaListener)
      else media.removeListener?.(mediaListener)
    } catch {
      /* 无法移除监听时仍保持幂等，避免重复注册新的监听。 */
    }
    mediaListener = undefined
  }

  function attachMedia() {
    if (!media) return
    if (mediaListener) return
    mediaListener = event => {
      systemDark.value = Boolean(event.matches)
      if (preference.value === 'system') apply()
    }
    try {
      if (media.addEventListener) media.addEventListener('change', mediaListener)
      else media.addListener?.(mediaListener)
    } catch {
      mediaListener = undefined
    }
  }

  function init(env?: ThemeEnvironment) {
    if (initialized.value) return resolved.value
    if (env && 'storage' in env) activeStorage = env.storage ?? null
    if (env && 'root' in env) activeRoot = env.root ?? null
    const matchMedia = env && env.matchMedia !== undefined
      ? env.matchMedia
      : browserMatchMedia()
    preference.value = readStoredPreference(storageTarget())
    try {
      media = matchMedia ? matchMedia(THEME_QUERY) : null
    } catch {
      media = null
    }
    systemDark.value = Boolean(media?.matches)
    attachMedia()
    apply()
    initialized.value = true
    return resolved.value
  }

  function setPreference(value: ThemePreference) {
    const next = parseThemePreference(value)
    preference.value = next
    storePreference(next, storageTarget())
    apply()
    return resolved.value
  }

  function cyclePreference() {
    const index = THEME_PREFERENCES.indexOf(preference.value)
    const next = THEME_PREFERENCES[(index + 1) % THEME_PREFERENCES.length]
    setPreference(next)
    return next
  }

  function stop() {
    detachMedia()
    initialized.value = false
  }

  return {
    preference,
    systemDark,
    resolved,
    initialized,
    init,
    setPreference,
    cyclePreference,
    stop,
  }
})
