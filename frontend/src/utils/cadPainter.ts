import { fontFamilies, type CadEntity, type Drawing, type EntityStyle, type FontFamily, type Point } from '../types/cad'
import { columns, offset, pathStyle, screenDashes, strokeWidth, visibleMarks } from './cadStyle'

type Context = CanvasRenderingContext2D
type Font = NonNullable<EntityStyle['font']>

/** 普通点用重合的两个端点表示，部分浏览器不会给零长度路径画圆头。 */
function isDot(e: CadEntity) {
  const { min, max } = e.bounds
  return e.kind === 'POINT' && min[0] === max[0] && min[1] === max[1]
}

/** 仅包含本次绘制所需的视口和显示设置，分帧期间保持不变。 */
export interface CadFrame {
  box: number[]
  ratio: number
  original: boolean
  dense: boolean
  weights: boolean
  linetypes: boolean
  font: FontFamily | ''
  paper: string
}

/** 缓存同一快照的矢量路径，按源图顺序绘制并按相反顺序拾取。 */
export class CadPainter {
  private paths = new Map<CadEntity, Path2D>()
  private glyphs: Path2D[]
  private textBoxes = new Map<CadEntity, Path2D>()

  /** 每次替换图纸或字形快照时新建实例，路径不跨版本共用。 */
  constructor(private drawing: Drawing) {
    this.glyphs = drawing.glyphs.map(g => new Path2D(g.path))
  }

  /** 空图案只显示轮廓，与 SVG 底图使用同一路径。 */
  private path(e: CadEntity) {
    let path = this.paths.get(e)
    if (!path) {
      path = new Path2D(this.drawing.patterns[e.id] || e.path)
      this.paths.set(e, path)
    }
    return path
  }

  /** 在源坐标中绘制共享字形或浏览器回退文字，同时记录实际排版范围供点选。 */
  private text(ctx: Context, frame: CadFrame, id: string, text: string, font: Font, height: number,
    x: number, y: number, angle: number, entity?: CadEntity) {
    const run = !frame.font && this.drawing.runs[id]
    const matrix = new DOMMatrix().translate(x, y).rotate(angle).scale(height * font.width, -height)
    ctx.save()
    ctx.transform(matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f)
    ctx.setLineDash([])
    // 用统一字号测量字宽，再缩放到图纸单位，避免极大或极小字号触发浏览器限制。
    ctx.font = `${font.italic ? 'italic ' : ''}${font.bold ? 'bold ' : ''}100px ${fontFamilies[frame.font || font.family]}`
    const bounds = new Path2D()
    if (run) {
      ctx.scale(1, -1)
      ctx.lineWidth = 0.045
      ctx.lineCap = 'round'
      for (const [index, u, v] of run) {
        ctx.save()
        ctx.translate(u, v)
        if (this.drawing.glyphs[index].filled) ctx.fill(this.glyphs[index])
        else ctx.stroke(this.glyphs[index])
        ctx.restore()
        bounds.rect(u, -v - 1, 1, 1.2)
      }
    } else {
      ctx.scale(0.01, 0.01)
      if (font.vertical && entity) {
        ctx.textAlign = 'center'
        ctx.textBaseline = 'middle'
        for (const column of columns(entity, font)) {
          Array.from(column.line).forEach((char, i) => ctx.fillText(char, column.x * 100, (column.y + i + 0.5) * 100))
          bounds.rect(column.x - 0.5, column.y, 1, Array.from(column.line).length)
        }
      } else {
        ctx.textAlign = font.anchor === 'middle' ? 'center' : font.anchor
        ctx.textBaseline = ({ central: 'middle', alphabetic: 'alphabetic', 'text-before-edge': 'top', 'text-after-edge': 'bottom' } as const)[font.baseline]
        const start = entity ? offset(entity, font.baseline) : 0
        text.split('\n').forEach((line, i) => {
          const top = start + i * 1.25
          ctx.fillText(line, 0, top * 100)
          const size = ctx.measureText(line)
          bounds.rect(-size.actualBoundingBoxLeft / 100, top - size.actualBoundingBoxAscent / 100,
            (size.actualBoundingBoxLeft + size.actualBoundingBoxRight) / 100, (size.actualBoundingBoxAscent + size.actualBoundingBoxDescent) / 100)
        })
      }
    }
    if (entity) {
      const shape = new Path2D()
      shape.addPath(bounds, matrix)
      this.textBoxes.set(entity, shape)
    }
    ctx.restore()
  }

  /** 预先换算画笔，按视口裁剪路径。文字包围盒只有插入点，不能据此裁掉整段文字。 */
  renderer(ctx: Context, frame: CadFrame, highlight = '') {
    const { box, ratio, original, weights, dense, linetypes, paper } = frame
    const [left, top, w, h] = box
    const pens = this.drawing.styles.map(p => ({
      width: (weights ? strokeWidth(p.weight_mm) : dense ? 0.8 : 1.65) / ratio,
      dash: linetypes ? screenDashes(p.dashes, p.labels.length, ratio).map(n => n / ratio) : [],
      round: p.dashes.includes(0),
    }))
    const pad = 5 / ratio
    return (e: CadEntity) => {
      const { min, max } = e.bounds
      const marks = this.drawing.line_marks[e.id]
      if (e.path && !marks && (min[0] > left + w + pad || max[0] < left - pad || -max[1] > top + h + pad || -min[1] < top - pad)) return
      const style = this.drawing.styles[e.style_id]
      const pen = pens[e.style_id]
      const type = pathStyle(this.drawing, e)
      const ink = highlight || (original ? style.color : type === 'curve' ? '#096857' : type === 'point definition-point' ? '#a34626' : '#353631')
      ctx.strokeStyle = ctx.fillStyle = ink
      if (!e.path && style.font) {
        this.text(ctx, frame, e.id, e.text ?? '', style.font, e.height ?? 1, min[0], min[1], e.angle, e)
      } else if (isDot(e)) {
        ctx.beginPath()
        ctx.arc(min[0], min[1], (highlight ? 1.75 : 1.25) / ratio, 0, Math.PI * 2)
        ctx.fill()
      } else if (type === 'solid' || type === 'wipeout') {
        const gradient = this.drawing.gradients[e.id]
        if (type === 'wipeout') ctx.fillStyle = paper
        else if (gradient && !highlight) {
          const fill = ctx.createLinearGradient(...gradient.start, ...gradient.end)
          fill.addColorStop(0, gradient.first)
          fill.addColorStop(1, gradient.last)
          ctx.fillStyle = fill
        }
        ctx.fill(this.path(e), 'evenodd')
        if (highlight) {
          ctx.lineWidth = 3.5 / ratio
          ctx.setLineDash([])
          ctx.stroke(this.path(e))
        }
      } else {
        const point = e.kind === 'POINT'
        const pattern = type === 'pattern'
        ctx.lineCap = point || pattern || pen.round ? 'round' : 'butt'
        ctx.lineWidth = highlight ? 3.5 / ratio : point ? 2.5 / ratio : pattern ? (dense ? 0.8 : 1) / ratio : pen.width
        ctx.setLineDash(point || pattern ? [] : pen.dash)
        ctx.stroke(this.path(e))
      }
      if (marks && linetypes) {
        for (const [index, x, y, angle] of visibleMarks(style, marks, box, ratio)) {
          const label = style.labels[index]
          this.text(ctx, frame, 'label-' + e.style_id + '-' + index, label.text, label.font, label.height, x, y, angle)
        }
      }
    }
  }

  /** 从最上层开始拾取可见图元，先按包围盒排除，再检查路径和填充孔洞。 */
  hit(ctx: Context, entities: CadEntity[], [x, y]: Point, ratio: number) {
    ctx.resetTransform()
    ctx.lineWidth = 4 / ratio
    ctx.lineCap = 'round'
    const pad = ctx.lineWidth / 2
    for (let i = entities.length - 1; i >= 0; i--) {
      const e = entities[i]
      if (!e.path) {
        const text = this.textBoxes.get(e)
        if (text && ctx.isPointInPath(text, x, y)) return e
        continue
      }
      const { min, max } = e.bounds
      if (x < min[0] - pad || x > max[0] + pad || y < min[1] - pad || y > max[1] + pad) continue
      if (isDot(e) && Math.hypot(x - min[0], y - min[1]) <= pad) return e
      const type = pathStyle(this.drawing, e)
      if (type === 'solid' || type === 'wipeout') {
        if (ctx.isPointInPath(this.path(e), x, y, 'evenodd')) return e
      } else if (ctx.isPointInStroke(this.path(e), x, y)) return e
    }
  }
}
