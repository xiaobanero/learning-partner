export const autosaveDelay = 1500

export type EditorMode = 'edit' | 'split' | 'preview'
export type SaveState = 'idle' | 'saving' | 'saved' | 'failed'

export interface EditorKey {
  key: string
  ctrlKey: boolean
  shiftKey: boolean
  metaKey: boolean
}

export interface EditorActions {
  save: () => void
  togglePreview: () => void
  pastePlain: () => void
}

export function sanitizePreview(html: string) {
  return html
    .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '')
    .replace(/<script\b[^>]*\/?>/gi, '')
    .replace(/<iframe\b[^>]*>[\s\S]*?<\/iframe>/gi, '')
    .replace(/<iframe\b[^>]*\/?>/gi, '')
    .replace(/\s+on[a-z]+\s*=\s*(['"])[\s\S]*?\1/gi, '')
    .replace(/\s+on[a-z]+\s*=\s*[^\s>]+/gi, '')
}

export function togglePreview(mode: EditorMode): EditorMode {
  return mode === 'preview' ? 'edit' : 'preview'
}

export function saveLabel(state: SaveState) {
  if (state === 'saving') return '保存中'
  if (state === 'saved') return '已保存'
  if (state === 'failed') return '失败'
  return ''
}

export function handleEditorKey(event: EditorKey, focused: boolean, actions: EditorActions) {
  if (!focused) return false
  const key = event.key.toLowerCase()
  const command = event.ctrlKey || event.metaKey
  if (!command) return false
  if (event.shiftKey && key === 'v') {
    actions.pastePlain()
    return true
  }
  if (event.shiftKey) return false
  if (key === 's') {
    actions.save()
    return true
  }
  if (key === 'p') {
    actions.togglePreview()
    return true
  }
  return false
}

export async function applySave(text: string, save: (value: string) => Promise<void>) {
  try {
    await save(text)
    return { text, state: 'saved' as const, conflict: false }
  } catch {
    return { text, state: 'failed' as const, conflict: false }
  }
}

export function draftAfterSave(
  typed: string,
  result: { ok: true; markdown: string } | { ok: false; status: number; markdown?: string },
) {
  if (!result.ok) {
    return { text: typed, state: 'failed' as const, conflict: result.status === 409 }
  }
  return { text: result.markdown, state: 'saved' as const, conflict: false }
}

export function createAutosave(save: (text: string) => Promise<void> | void) {
  let timer: ReturnType<typeof setTimeout> | undefined
  return {
    touch(text: string) {
      if (timer) clearTimeout(timer)
      timer = setTimeout(() => { void save(text) }, autosaveDelay)
    },
    cancel() {
      if (timer) clearTimeout(timer)
    },
  }
}
