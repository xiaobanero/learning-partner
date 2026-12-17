export const SELECTION_LIMIT = 12000

export function selectionState(text: string) {
  if (text.length > SELECTION_LIMIT) {
    return { allowed: false, notice: '内容过长，请分章节选择' }
  }
  return { allowed: true, notice: '' }
}
