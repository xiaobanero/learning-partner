import { graphic, init } from 'echarts'
import type { ChartColors } from '../stores/theme'
import type { MapLayout } from './mindmapLayout'

export { init }

export function drawing(layout: MapLayout, colors: ChartColors, selected?: string, folds?: Set<string>) {
  const scene = new graphic.Group({ silent: true })
  const ink = colors.text
  const paper = colors.background
  const selection = layout.boxes.find(box => box.node.id === selected)
  const accent = (branch: number) => colors.palette[branch % colors.palette.length]
  const path = new Set<string>()
  for (let current = selection; current; current = current.parent) path.add(current.node.id)

  for (const box of layout.boxes) {
    const p = box.parent
    if (!p) continue
    const x1 = p.x + p.width
    const x2 = box.x
    const y1 = p.y + p.height / 2
    const y2 = box.y + box.height / 2
    const bend = (x2 - x1) * 0.54
    const active = path.has(box.node.id)
    scene.add(new graphic.BezierCurve({
      shape: { x1, x2, y1, y2, cpx1: x1 + bend, cpy1: y1, cpx2: x2 - bend, cpy2: y2 },
      style: { stroke: accent(box.branch), lineWidth: (box.depth === 1 ? 3 : 1.7) + (active ? 1 : 0),
        opacity: active ? 1 : box.depth === 1 ? 0.83 : 0.53, fill: 'none' },
    }))
  }

  for (const box of layout.boxes) {
    const { node, x, y, width, height, depth, lines, font, lineHeight } = box
    const root = depth === 0
    const primary = depth === 1
    const color = root ? ink : accent(box.branch)
    const active = selection === box
    const r = root ? 15 : primary ? 11 : 8
    const center = y + height / 2
    const shape = { x, y, width, height, r }
    if (active && !root) {
      scene.add(new graphic.Rect({
        shape: { x: x - 4, y: y - 4, width: width + 8, height: height + 8, r: r + 4 },
        style: { fill: color, opacity: 0.13 },
      }))
    }
    if (root || primary || active) {
      scene.add(new graphic.Rect({ shape, style: { fill: root ? ink : paper } }))
      if (!root) {
        scene.add(new graphic.Rect({ shape, style: { fill: color, opacity: primary ? 0.13 : 0.06 } }))
        scene.add(new graphic.Rect({ shape, style: {
          stroke: color, fill: 'none', opacity: active ? 1 : 0.56, lineWidth: active ? 2 : 1.2,
        } }))
      }
    } else {
      scene.add(new graphic.Circle({ shape: { cx: x + 1, cy: center, r: 3.6 },
        style: { fill: color, stroke: paper, lineWidth: 1 } }))
    }
    const left = x + (root ? 21 : primary ? 17 : 13)
    lines.forEach((text, index) => {
      scene.add(new graphic.Text({ style: {
        text, font, fill: root ? paper : ink, x: left,
        y: center + (index - (lines.length - 1) / 2) * lineHeight, verticalAlign: 'middle',
      } }))
    })
    if (node.children.length && folds) {
      const cx = x + width + 9
      const closed = folds.has(node.id)
      scene.add(new graphic.Circle({ shape: { cx, cy: center, r: 9 },
        style: { stroke: color, fill: closed ? color : paper, lineWidth: 1.4 } }))
      scene.add(new graphic.Text({ style: {
        x: cx, y: center, text: closed ? '+' : '−', align: 'center', verticalAlign: 'middle',
        font: 'bold 14px sans-serif', fill: closed ? paper : color,
      } }))
    }
  }
  return scene
}

// Export the full, expanded diagram at its natural dimensions, independent of
// viewport, selection, and zoom. Keep PNGs below browser canvas limits.
export function renderExport(layout: MapLayout, colors: ChartColors, format: 'svg' | 'png') {
  const { width, height } = layout
  const ratio = format === 'svg' ? 1 : Math.min(2, 16380 / Math.max(width, height),
    Math.sqrt(24000000 / (width * height)))
  const renderer = init(document.createElement('div'), undefined, {
    width: Math.ceil(width * ratio), height: Math.ceil(height * ratio),
    devicePixelRatio: 1, renderer: format === 'svg' ? 'svg' : 'canvas',
  })
  try {
    const scene = drawing(layout, colors)
    scene.attr({ scaleX: ratio, scaleY: ratio })
    renderer.getZr().setBackgroundColor(colors.background)
    renderer.getZr().add(scene)
    renderer.getZr().refreshImmediately()
    if (format === 'svg') return renderer.renderToSVGString()
    const data = renderer.getDataURL({ type: 'png', pixelRatio: 1, backgroundColor: colors.background })
    if (!data.startsWith('data:image/png')) throw new Error('图片尺寸过大，请改用 SVG 导出')
    return data
  } finally {
    renderer.dispose()
  }
}
