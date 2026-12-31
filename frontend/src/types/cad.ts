/** 二维源图坐标，Y 轴向上。 */
export type Point = [number, number]

/** 使用源图单位的矩形范围。 */
export interface Bounds {
  min: Point
  max: Point
}

/** 后端只传白名单标识，浏览器不加载图纸中指定的外部字体。 */
export const fontFamilies = {
  sans: '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
  hei: 'SimHei, "Microsoft YaHei", "Noto Sans CJK SC", sans-serif',
  song: 'SimSun, "Songti SC", "Noto Serif CJK SC", serif',
  fang: 'FangSong, STFangsong, SimSun, "Noto Serif CJK SC", serif',
  kai: 'KaiTi, STKaiti, SimSun, "Noto Serif CJK SC", serif',
  arial: 'Arial, "Microsoft YaHei", "Noto Sans CJK SC", sans-serif',
}
export const fontLabels = { sans: '微软雅黑', hei: '黑体', song: '宋体', fang: '仿宋', kai: '楷体', arial: 'Arial' }
export type FontFamily = keyof typeof fontFamilies

/** 已解析为绝对值的图层画笔。 */
interface Pen {
  color: string
  linetype: string
  weight_mm: number
}

/** 源图层名称和初始状态。 */
export interface CadLayer extends Pen {
  name: string
  off: boolean
  frozen: boolean
  locked: boolean
}

/** 每个周期共享同一段文字及对应的字形定义。 */
export interface LineLabel {
  text: string
  height: number
  font: NonNullable<EntityStyle['font']>
}

/** 图元共享的线型标记位置和单位字高的文字排版数据。 */
export type LineMark = [index: number, x: number, y: number, angle: number]
export type GlyphRun = [index: number, x: number, y: number][]

/** 多个图元可以共用一组显示属性和块可见性依赖。 */
export interface EntityStyle extends Pen {
  layers: string[]
  dashes: number[]
  labels: LineLabel[]
  font: null | {
    source: string
    family: FontFamily
    substitute: boolean
    anchor: 'start' | 'middle' | 'end'
    baseline: 'alphabetic' | 'central' | 'text-before-edge' | 'text-after-edge'
    width: number
    italic: boolean
    vertical?: boolean
    bold: boolean
  }
}

/** 由服务端生成的安全 SVG 路径或纯文本锚点。 */
export interface CadEntity {
  id: string
  handle: string
  layer: string
  style_id: number
  kind: string
  bounds: Bounds
  path: string
  text: string | null
  height: number | null
  angle: number
}

/** 逐项列出源图实际引用的主字体与大字体，替代数量按相关文字段统计。 */
export interface FontDependency {
  scope_type: 'USER' | 'SYSTEM' | 'PROJECT' | null
  name: string
  status: 'available' | 'missing' | 'disabled' | 'invalid' | 'partial' | 'limit'
  references: number
  missing_samples?: string[]
  substitutes: string[]
  browser_count: number
}

/** 面板和报告导出共用同一套字体匹配状态。 */
export const fontStatusLabels = {
  available: '已匹配', missing: '未入库', disabled: '已停用', invalid: '文件异常',
  partial: '部分缺字', limit: '超出预算',
}

/** 同一快照内按完整实例路径定位，范围定位不代表已恢复源图元。 */
export interface DiagnosticObject {
  category: 'failed' | 'approximate'
  reason: string
  path: string
  handle: string
  kind: string
  layers: string[]
  location: 'entity' | 'bounds' | 'source'
  bounds: Bounds | null
}

/** 预检结果和模型空间几何，共享同一源文件版本。 */
export interface Drawing {
  report: {
    source_id: string
    source_sha256: string | null
    objects: DiagnosticObject[]
    omitted_counts: Record<string, number>
    dwg_version: string | null
    source_unit: string | null
    bounds_source: Bounds | null
    layers: string[]
    layouts: string[]
    dependencies: string[]
    unsupported_objects: string[]
    entity_counts: Record<string, number>
    rendered_counts: Record<string, number>
    ignored_counts: Record<string, number>
    failed_counts: Record<string, number>
    approximate_counts: Record<string, number>
    issues: { code: string; message: string; blocks: string[] }[]
  }
  entities: CadEntity[]
  layers: CadLayer[]
  styles: EntityStyle[]
  patterns: Record<string, string>
  line_marks: Record<string, LineMark[]>
  glyphs: { path: string; filled: boolean }[]
  font_revision?: string
  font_dependencies: FontDependency[]
  runs: Record<string, GlyphRun>
  font_usage: Record<string, [number, number, number]>
  substitutions: Record<string, string>
  gradients: Record<string, { start: Point; end: Point; first: string; last: string }>
}

/** 定义点用于辅助定位，其他图层的普通点始终按源图显示。 */
export function isDefinitionPoint(entity: CadEntity) {
  return entity.kind === 'POINT' && entity.layer.toLowerCase() === 'defpoints'
}
