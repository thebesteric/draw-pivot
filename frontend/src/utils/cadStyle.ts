import { isDefinitionPoint, type CadEntity, type Drawing, type EntityStyle, type LineMark } from '../types/cad'

/** 按 96 dpi 将毫米线宽换成 CSS 像素，保证细线可见。 */
export function strokeWidth(mm: number) {
  return Math.max(0.55, mm * 96 / 25.4)
}

/** 带文字的虚线保持原始周期，简单线型设置最小可见间隔并保留零长点划段。 */
export function screenDashes(dashes: number[], labels: number, ratio: number) {
  if (labels) return dashes.reduce((a, b) => a + b, 0) * ratio < 5 ? [] : dashes.map(n => n * ratio)
  return dashes.map((n, i) => n === 0 && i % 2 === 0 ? 0 : Math.max(i % 2 ? 2 : 3, n * ratio))
}

/** 按实际缩放和视口筛选可辨认的线型标记。 */
export function visibleMarks(pen: EntityStyle, marks: LineMark[], box: number[], ratio: number) {
  if (pen.dashes.reduce((a, b) => a + b, 0) * ratio < 5) return []
  if (!pen.labels.some(label => label.height * ratio >= 2)) return []
  const [left, top, width, height] = box
  return marks.filter(([index, x, y]) => {
    const label = pen.labels[index]
    const pad = label.height * (1 + label.text.length * label.font.width)
    return label.height * ratio >= 2 && x >= left - pad && x <= left + width + pad
      && -y >= top - pad && -y <= top + height + pad
  })
}

/** 竖排回退时按字格中心放置每列，与服务端使用同一附着点和列距。 */
export function columns(entity: CadEntity, style: NonNullable<EntityStyle['font']>) {
  const lines = entity.text?.split('\n') ?? []
  const width = 1 + (lines.length - 1) * 1.25
  const height = lines.reduce((max, line) => Math.max(max, Array.from(line).length), 0)
  const left = { start: 0, middle: -width / 2, end: -width }[style.anchor]
  const top = { alphabetic: -1, central: -height / 2, 'text-before-edge': 0, 'text-after-edge': -height }[style.baseline]
  return lines.map((line, index) => ({ line, x: left + (lines.length - index - 1) * 1.25 + 0.5, y: top }))
}

/** 多行文字按附着点调整首行位置，其余行按同一行距向下排列。 */
export function offset(entity: CadEntity, baseline?: string) {
  const lines = entity.text?.split('\n').length ?? 1
  const distance = (lines - 1) * 1.25
  return (baseline === 'central' ? -distance / 2 : baseline === 'text-after-edge' ? -distance : 0)
}

/** 图案线已有裁剪结果，空结果只描轮廓。遮罩与实体填充均使用闭合面。 */
export function pathStyle(drawing: Drawing, entity: CadEntity) {
  switch (entity.kind) {
    case 'WIPEOUT': return 'wipeout'
    case 'SOLID':
    case 'TRACE': return 'solid'
    case 'HATCH': return Object.hasOwn(drawing.patterns, entity.id) ? 'pattern' : 'solid'
    case 'POINT': return isDefinitionPoint(entity) ? 'point definition-point' : 'point'
    case 'CIRCLE':
    case 'ARC':
    case 'ELLIPSE': return 'curve'
    default: return ''
  }
}
