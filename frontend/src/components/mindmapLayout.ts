import type { MindmapNode } from './mindmapTree'

export interface MapBox {
  node: MindmapNode
  parent?: MapBox
  depth: number
  branch: number
  lines: string[]
  font: string
  lineHeight: number
  x: number
  y: number
  width: number
  height: number
  span: number
}

type Measure = (value: string, font: string) => number

export function wrapLines(text: string, max: number, measure: (s: string) => number) {
  const lines: string[] = []
  for (const paragraph of text.split(/\r?\n/)) {
    let line = ''
    // Keep short Latin words intact, but allow long identifiers to wrap.
    for (const part of paragraph.match(/[A-Za-z0-9_-]+|./gu) || []) {
      if (line && measure(line + part) > max && !/^[，。！？；：、）】”]/.test(part)) {
        lines.push(line)
        line = ''
      }
      if (measure(part) <= max) {
        line += part
      } else {
        for (const char of part) {
          if (line && measure(line + char) > max) {
            lines.push(line)
            line = ''
          }
          line += char
        }
      }
    }
    lines.push(line)
  }
  return lines
}

// Lay out independent subtrees by height. The parent sits midway along its
// children's combined span and horizontal distance follows its actual width.
export function layoutTree(tree: MindmapNode, folded: Set<string>, measure: Measure, compact = false) {
  const boxes: MapBox[] = []
  const children = new Map<MapBox, MapBox[]>()
  const gap = (depth: number) => [30, 18, 10][depth] ?? 10
  function build(node: MindmapNode, depth: number, branch: number, parent?: MapBox): MapBox {
    const size = [19, 16, 15, 14][depth] ?? 14
    const weight = depth < 2 ? 700 : node.children.length ? 600 : 400
    const font = weight + ' ' + size + 'px "Microsoft YaHei", "PingFang SC", sans-serif'
    const widthOf = (s: string) => measure(s, font)
    const limit = compact ? (depth < 2 ? 100 : 194) : depth === 0 ? 184 : node.children.length ? 168 : 258
    const lines = wrapLines(node.name, limit, widthOf)
    const lineHeight = size + 8
    const width = Math.ceil(lines.reduce((max, line) => Math.max(max, widthOf(line)), 0)) + [42, 34, 27, 25][depth]
    const height = lines.length * lineHeight + [27, 19, 12, 8][depth]
    const box = { node, depth, branch, parent, lines, font, lineHeight, width, height, x: 0, y: 0, span: height }
    boxes.push(box)
    const group = folded.has(node.id) ? [] : node.children.map((child, i) =>
      build(child, depth + 1, depth === 0 ? i : branch, box))
    children.set(box, group)
    const total = group.reduce((sum, child) => sum + child.span + gap(depth), 0) - gap(depth)
    box.span = Math.max(height, total)
    return box
  }

  const root = build(tree, 0, 0)
  let right = 0
  const margin = compact ? 22 : 36
  function position(box: MapBox, x: number, center: number) {
    box.x = x
    box.y = center - box.height / 2
    right = Math.max(right, x + box.width)
    let top = center - box.span / 2
    const group = children.get(box)!
    for (const child of group) {
      position(child, x + box.width + (compact ? 42 : box.depth === 0 ? 76 : 56),
        group.length === 1 ? center : top + child.span / 2)
      top += child.span + gap(box.depth)
    }
  }
  position(root, margin, margin + root.span / 2)
  return { boxes, width: right + margin, height: root.span + margin * 2 }
}

export type MapLayout = ReturnType<typeof layoutTree>
