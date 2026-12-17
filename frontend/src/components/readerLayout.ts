export const TEXT_SHARE = 55
export const SIDE_SHARE = 45

export function readerColumns(width: number) {
  return width < 1024 ? 'tabs' : 'split'
}

export function moveSplit(current: number, key: string) {
  const step = key === 'ArrowRight' ? 5 : key === 'ArrowLeft' ? -5 : 0
  return Math.min(80, Math.max(20, current + step))
}
