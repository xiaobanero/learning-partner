import { readFileSync } from 'node:fs'
import { describe, expect, test } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import {
  THEME_QUERY, THEME_STORAGE_KEY, chartColors, contrastRatio, parseThemePreference, resolveTheme,
  useTheme, type ThemeEnvironment,
} from './theme'

interface FakeStorage {
  data: Map<string, string>
  getItem: (key: string) => string | null
  setItem: (key: string, value: string) => void
}

function fakeStorage(initial: Record<string, string> = {}, options: { readOnly?: boolean } = {}): FakeStorage {
  const data = new Map(Object.entries(initial))
  return {
    data,
    getItem(key: string) {
      return data.has(key) ? data.get(key)! : null
    },
    setItem(key: string, value: string) {
      if (options.readOnly) throw new Error('storage is read-only')
      data.set(key, value)
    },
  }
}

function fakeMedia(initialDark: boolean) {
  const listeners = new Set<(event: { matches: boolean }) => void>()
  const mql = {
    matches: initialDark,
    addEventListener(_type: string, listener: (event: { matches: boolean }) => void) {
      listeners.add(listener)
    },
    removeEventListener(_type: string, listener: (event: { matches: boolean }) => void) {
      listeners.delete(listener)
    },
  }
  return {
    mql,
    listeners,
    setDark(value: boolean) {
      mql.matches = value
      for (const listener of listeners) listener({ matches: value })
    },
  }
}

function fakeRoot() {
  return {
    dataset: {} as Record<string, string>,
    style: {} as Record<string, string>,
  }
}

function setup(initial: {
  stored?: string
  systemDark?: boolean
  storage?: FakeStorage
  media?: ReturnType<typeof fakeMedia>
  root?: ReturnType<typeof fakeRoot>
} = {}) {
  const pinia = createPinia()
  setActivePinia(pinia)
  const storage = initial.storage || fakeStorage(initial.stored ? { [THEME_STORAGE_KEY]: initial.stored } : {})
  const media = initial.media || fakeMedia(Boolean(initial.systemDark))
  const root = initial.root || fakeRoot()
  const theme = useTheme()
  const env: ThemeEnvironment = {
    storage,
    root: root as unknown as ThemeEnvironment['root'],
    matchMedia: () => media.mql as unknown as ReturnType<NonNullable<ThemeEnvironment['matchMedia']>>,
  }
  theme.init(env)
  return { theme, storage, media, root }
}

function hexTokens(rawCss: string, selector: string) {
  const css = rawCss.replace(/\s+/g, ' ')
  const start = css.indexOf(selector)
  expect(start).toBeGreaterThanOrEqual(0)
  const open = css.indexOf('{', start)
  let depth = 0
  let end = open
  for (let index = open; index < css.length; index += 1) {
    if (css[index] === '{') depth += 1
    else if (css[index] === '}') {
      depth -= 1
      if (depth === 0) {
        end = index
        break
      }
    }
  }
  const block = css.slice(open + 1, end)
  const tokens = new Map<string, string>()
  for (const match of block.matchAll(/--([a-z0-9-]+)\s*:\s*([^;]+);/g)) {
    tokens.set(match[1], match[2].trim())
  }
  return tokens
}

describe('theme preference resolution', () => {
  test('recognizes the three preferences and falls back to system for invalid input', () => {
    expect(parseThemePreference('system')).toBe('system')
    expect(parseThemePreference('light')).toBe('light')
    expect(parseThemePreference('dark')).toBe('dark')
    expect(parseThemePreference(null)).toBe('system')
    expect(parseThemePreference(undefined)).toBe('system')
    expect(parseThemePreference('')).toBe('system')
    expect(parseThemePreference('purple')).toBe('system')
  })

  test('resolves system from the system flag while manual choices win', () => {
    expect(resolveTheme('system', true)).toBe('dark')
    expect(resolveTheme('system', false)).toBe('light')
    expect(resolveTheme('light', true)).toBe('light')
    expect(resolveTheme('dark', false)).toBe('dark')
  })
})

describe('theme store behavior', () => {
  test('defaults to following the system and applies it on init', () => {
    const { theme, root, media, storage } = setup({ systemDark: true })
    expect(theme.preference).toBe('system')
    expect(theme.resolved).toBe('dark')
    expect(root.dataset.theme).toBe('dark')
    expect(root.style.colorScheme).toBe('dark')
    expect(storage.data.size).toBe(0)

    media.setDark(false)
    expect(theme.resolved).toBe('light')
    expect(root.dataset.theme).toBe('light')
    expect(root.style.colorScheme).toBe('light')
    expect(theme.preference).toBe('system')
  })

  test('manual override persists and wins over later system changes', () => {
    const { theme, storage, media, root } = setup({ systemDark: true })
    theme.setPreference('light')
    expect(theme.preference).toBe('light')
    expect(theme.resolved).toBe('light')
    expect(storage.data.get(THEME_STORAGE_KEY)).toBe('light')
    expect(root.dataset.theme).toBe('light')

    media.setDark(true)
    expect(theme.resolved).toBe('light')
    media.setDark(false)
    expect(theme.resolved).toBe('light')

    theme.setPreference('dark')
    expect(storage.data.get(THEME_STORAGE_KEY)).toBe('dark')
    expect(theme.resolved).toBe('dark')
    media.setDark(false)
    expect(theme.resolved).toBe('dark')
  })

  test('refresh keeps the stored preference including manual overrides of system', () => {
    const storage = fakeStorage({ [THEME_STORAGE_KEY]: 'dark' })
    const first = setup({ storage, systemDark: false })
    expect(first.theme.preference).toBe('dark')
    expect(first.theme.resolved).toBe('dark')

    const second = setup({ storage, systemDark: true })
    expect(second.theme.preference).toBe('dark')
    expect(second.theme.resolved).toBe('dark')
    expect(second.root.dataset.theme).toBe('dark')

    const lightStorage = fakeStorage({ [THEME_STORAGE_KEY]: 'light' })
    const third = setup({ storage: lightStorage, systemDark: true })
    expect(third.theme.preference).toBe('light')
    expect(third.theme.resolved).toBe('light')
  })

  test('corrupted or unreadable storage returns to a usable follow-system default', () => {
    const corrupted = setup({ stored: 'not-a-theme', systemDark: true })
    expect(corrupted.theme.preference).toBe('system')
    expect(corrupted.theme.resolved).toBe('dark')
    expect(corrupted.root.dataset.theme).toBe('dark')

    const throwing = {
      getItem() { throw new Error('blocked') },
      setItem() { throw new Error('blocked') },
      data: new Map<string, string>(),
    }
    const blocked = setup({ storage: throwing, systemDark: false })
    expect(blocked.theme.preference).toBe('system')
    expect(blocked.theme.resolved).toBe('light')
    expect(() => blocked.theme.setPreference('dark')).not.toThrow()
    expect(blocked.theme.preference).toBe('dark')
    expect(blocked.theme.resolved).toBe('dark')
    expect(blocked.root.dataset.theme).toBe('dark')
  })

  test('unwritable storage still switches the current page without throwing', () => {
    const storage = fakeStorage({}, { readOnly: true })
    const { theme, media, root } = setup({ storage, systemDark: false })
    expect(() => theme.setPreference('dark')).not.toThrow()
    expect(theme.preference).toBe('dark')
    expect(theme.resolved).toBe('dark')
    expect(root.dataset.theme).toBe('dark')
    media.setDark(false)
    expect(theme.resolved).toBe('dark')
  })

  test('init is idempotent and cycle visits all three states', () => {
    const storage = fakeStorage()
    const media = fakeMedia(false)
    const root = fakeRoot()
    const pinia = createPinia()
    setActivePinia(pinia)
    const theme = useTheme()
    theme.init({
      storage,
      root: root as unknown as ThemeEnvironment['root'],
      matchMedia: () => media.mql as unknown as ReturnType<NonNullable<ThemeEnvironment['matchMedia']>>,
    })
    theme.init({
      storage,
      root: root as unknown as ThemeEnvironment['root'],
      matchMedia: () => media.mql as unknown as ReturnType<NonNullable<ThemeEnvironment['matchMedia']>>,
    })
    expect(media.listeners.size).toBe(1)
    expect(theme.preference).toBe('system')

    theme.cyclePreference()
    expect(theme.preference).toBe('light')
    expect(media.listeners.size).toBe(1)
    theme.cyclePreference()
    expect(theme.preference).toBe('dark')
    theme.cyclePreference()
    expect(theme.preference).toBe('system')
  })
})

describe('theme palettes and accessibility', () => {
  function tokensFor(selector: string) {
    const css = readFileSync(new URL('../styles/theme.css', import.meta.url), 'utf8')
    return { css, tokens: hexTokens(css, selector) }
  }

  test.each([
    [':root, [data-theme="light"]', 'light'],
    ['[data-theme="dark"]', 'dark'],
  ])('%s palette meets 4.5:1 for body, muted, action and status roles', (selector) => {
    const { tokens } = tokensFor(selector)
    const get = (name: string) => {
      const value = tokens.get(name)
      expect(value, `--${name}`).toMatch(/^#[0-9a-fA-F]{6}$/)
      return value as string
    }
    const pairs: [string, string][] = [
      ['text', 'bg'],
      ['text', 'surface'],
      ['text', 'surface-muted'],
      ['text-muted', 'surface'],
      ['text-muted', 'bg'],
      ['text-muted', 'surface-muted'],
      ['action', 'surface'],
      ['action', 'bg'],
      ['on-action', 'action'],
      ['danger', 'surface'],
      ['danger', 'danger-bg'],
      ['success', 'surface'],
      ['success', 'success-bg'],
      ['warning', 'surface'],
      ['warning', 'warning-bg'],
      ['chip-text', 'chip-bg'],
      ['teal', 'teal-bg'],
      ['purple', 'purple-bg'],
    ]
    for (const [foreground, background] of pairs) {
      expect(
        contrastRatio(get(foreground), get(background)),
        `${foreground} on ${background}`,
      ).toBeGreaterThanOrEqual(4.5)
    }
  })

  test('theme.css maps roles to Element Plus variables and honors motion/media preferences', () => {
    const css = readFileSync(new URL('../styles/theme.css', import.meta.url), 'utf8')
    for (const mapping of [
      '--el-bg-color: var(--surface)',
      '--el-bg-color-page: var(--bg)',
      '--el-text-color-primary: var(--text)',
      '--el-text-color-secondary: var(--text-muted)',
      '--el-border-color: var(--line-strong)',
      '--el-color-primary: var(--action)',
      '--el-color-danger: var(--danger)',
    ]) {
      expect(css).toContain(mapping)
    }
    expect(css).toContain('prefers-reduced-motion')
    expect(THEME_QUERY).toBe('(prefers-color-scheme: dark)')
  })

  test('dark chart palette is a separate set with readable labels and tooltips', () => {
    const light = chartColors('light')
    const dark = chartColors('dark')
    expect(light.palette.length).toBeGreaterThanOrEqual(6)
    expect(dark.palette.length).toBe(light.palette.length)
    expect(dark.palette).not.toEqual(light.palette)
    expect(new Set(dark.palette).size).toBe(dark.palette.length)
    for (const colors of [light, dark]) {
      expect(contrastRatio(colors.text, colors.background)).toBeGreaterThanOrEqual(4.5)
      expect(contrastRatio(colors.mutedText, colors.background)).toBeGreaterThanOrEqual(4.5)
      expect(contrastRatio(colors.tooltipText, colors.tooltipBackground)).toBeGreaterThanOrEqual(4.5)
    }
    expect(dark.background).not.toBe(light.background)
    expect(dark.palette.some(color => contrastRatio(color, dark.background) >= 3)).toBe(true)
  })
})
