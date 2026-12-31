import { fontStatusLabels, type DiagnosticObject, type Drawing } from '../types/cad'

/** 表格使用已格式化的单元格，面板和导出文件按相同顺序展示。 */
interface ReportTable {
  title: string
  headers: string[]
  rows: string[][]
  note?: string
  normal?: boolean
}

/** 诊断级别只用于展示，业务阻断范围仍由服务端决定。 */
interface Finding {
  level: '错误' | '警告' | '提示'
  title: string
  advice: string
  detail?: ReportTable
  groups?: Map<string, DiagnosticObject[]>
  omitted?: number
}

const guidance = new Map<string, Finding>([
  ['EMPTY_MODEL', {
    level: '错误', title: '模型空间没有可显示的图元',
    advice: '**影响** 无法在当前预览中定位或测量。  \n**建议** 核对原图的模型空间，确认二维图元没有只放在布局中。',
  }],
  ['PARTIAL_GEOMETRY', {
    level: '错误', title: '部分图元未显示',
    advice: '**影响** 预览中可能缺少构件或标注。  \n**建议** 按下表对照原图，核实缺失内容后再使用相关尺寸。',
  }],
  ['XREF_UNRESOLVED', {
    level: '警告', title: '外部参照未加载',
    advice: '**影响** 预览缺少外部图纸中的内容。  \n**建议** 在 CAD 中绑定所需参照，另存副本后重新上传。',
  }],
  ['UNIT_UNCONFIRMED', {
    level: '警告', title: '源图单位待确认',
    advice: '**影响** 无法准确换算实际尺寸。  \n**建议** 在底部选择源图单位，或点选已知长度的直线进行标定。',
  }],
  ['APPROXIMATE_GEOMETRY', {
    level: '警告', title: '部分图元近似显示',
    advice: '**影响** 图元样式可能与原图不同。  \n**建议** 按下表核对原件，尤其注意填充范围和线型含义。',
  }],
  ['PREVIEW_ONLY', {
    level: '提示', title: '仅预览模型空间',
    advice: '曲线和文字为近似显示。字体匹配不保证字形一致，图片和转换中丢失的对象未核验。**交付前请核对原图。**',
  }],
])

const entities = new Map(Object.entries({
  INSERT: '块参照', LINE: '直线', LWPOLYLINE: '轻量多段线', POLYLINE: '多段线', TEXT: '单行文字',
  MTEXT: '多行文字', POINT: '点', DIMENSION: '标注', HATCH: '填充', CIRCLE: '圆', ARC: '圆弧',
  ELLIPSE: '椭圆', SPLINE: '样条曲线', ATTRIB: '属性', SOLID: '实体填充', WIPEOUT: '遮罩',
}))
const reasons = new Map(Object.entries({
  UNSUPPORTED_ENTITY: '未支持的图元', INVALID_GEOMETRY: '几何坐标无效', PARSE_FAILED: '对象解析失败',
  BLOCK_TRANSFORM_FAILED: '块内对象变换失败', EMPTY_BLOCK: '图块无可展开内容', MISSING_BLOCK: '缺少图块定义',
  EMPTY_DIMENSION: '标注缺少几何', INVALID_TEXT: '文字参数无效',
  EMPTY_ATTRIBUTE: '空属性', INVISIBLE_ATTRIBUTE: '不可见属性', EMPTY_TEXT: '空文字', HIDDEN_POINT: '隐藏点',
  GRADIENT_AS_SOLID: '渐变以实色显示', PATTERN_OUTLINE: '图案仅显示轮廓', RELATIVE_POINT_SIZE: '相对点大小估算',
  LINETYPE_AS_SOLID: '未识别的线型按实线显示', COMPLEX_LINETYPE: '复杂线型省略内嵌文字或形状',
  VERTICAL_TEXT: '竖排文字按字格近似显示，请复核列距、标点和组合字',
  DEGENERATE_HATCH: '填充边界宽度或高度为零，仅显示原轮廓，请核对源图',
  LINE_LABEL_LIMIT: '线型过密，仅显示线段和间隔',
}))
const number = new Intl.NumberFormat('zh-CN')

/** 保留源类型以便对照 CAD，未知类型原样展示。 */
export function entityLabel(kind: string) {
  return entities.has(kind) ? entities.get(kind) + ' ' + kind : kind
}

/** 汇总原因与次数，避免把省略项计入失败。 */
function counts(title: string, values: Record<string, number>): ReportTable {
  return {
    title, headers: ['原因', '次数'],
    rows: Object.entries(values).map(([kind, count]) => [reasons.get(kind) ?? kind, number.format(count)]),
  }
}

/** 只读取预检汇总，不遍历几何。单位确认仅作用于当前浏览器，保留原始单位。 */
export function createCadReport(drawing: Drawing, unit: string, scale: number | undefined, systemOnly: boolean) {
  const { report, font_dependencies: fonts } = drawing
  const facts = [
    ['DWG 版本', report.dwg_version ?? '未知'],
    ['原始单位', report.source_unit ?? '未知'],
    ['预览单位', unit === 'custom' ? '1 图形单位 = ' + scale + ' mm' : unit || '待确认'],
    ['布局', report.layouts.join('、') || '未发现'],
    ['图层', number.format(drawing.layers.length) + ' 个'],
    ['外部参照', report.dependencies.join('、') || '未发现'],
  ]
  if (fonts.length) facts.push(['字体来源', systemOnly ? '仅系统库' : '项目库优先，其次个人库、系统库'])
  if (report.source_sha256) facts.push(['原件 SHA-256', report.source_sha256])
  const findings: Finding[] = []
  for (const issue of report.issues) {
    if (issue.code === 'UNIT_UNCONFIRMED' && unit) continue
    // 新增的服务端问题按纯文本展示，禁止把外部消息作为 Markdown 解析。
    const template = guidance.get(issue.code)
    const finding: Finding = template ? { ...template } : {
      level: '警告', title: issue.message, advice: '请对照原图核实相关内容。',
    }
    if (issue.code === 'PARTIAL_GEOMETRY') {
      finding.detail = {
        title: '未显示', headers: ['图元类型', '失败次数'],
        rows: Object.entries(report.failed_counts).map(([kind, count]) => [entityLabel(kind), number.format(count)]),
      }
    }
    if (issue.code === 'APPROXIMATE_GEOMETRY') finding.detail = counts('近似显示', report.approximate_counts)
    if (finding.detail) {
      const category = issue.code === 'PARTIAL_GEOMETRY' ? 'failed' : 'approximate'
      finding.groups = new Map()
      for (const item of report.objects) {
        if (item.category !== category) continue
        const label = reasons.get(item.reason) ?? item.reason
        const group = finding.groups.get(label) ?? []
        group.push(item)
        finding.groups.set(label, group)
      }
      finding.omitted = report.omitted_counts[category]
    }
    findings.push(finding)
  }
  const warnings = fonts.filter(font => font.status !== 'available').length
  if (warnings) findings.push({
    level: '警告', title: warnings + ' 项字体待处理',
    advice: '**影响** 替代字体可能改变字形和字距。  \n**建议** 在字体依赖中检查匹配状态，缺失时可上传已获授权的同名字体。',
  })
  const priority = { 错误: 0, 警告: 1, 提示: 2 }
  findings.sort((a, b) => priority[a.level] - priority[b.level])

  // 块参照展开前后的类型不一定一一对应，缺项使用破折号，避免误读为解析失败。
  const original = report.entity_counts
  const rendered = report.rendered_counts
  const kinds = new Set([...Object.keys(original), ...Object.keys(rendered)])
  const tables: ReportTable[] = [{
    title: '图元统计', headers: ['图元类型', '原始', '展开后'],
    note: '原始数量按模型空间顶层对象统计，展开后按提取的图元统计，包含定义点。两列的差值不代表丢失数量。',
    rows: Array.from(kinds, kind => [
      entityLabel(kind),
      Object.hasOwn(original, kind) ? number.format(original[kind]) : '—',
      Object.hasOwn(rendered, kind) ? number.format(rendered[kind]) : '—',
    ]),
  }]
  if (rendered.HATCH) tables.push({
    title: '填充与样式', headers: ['类型', '数量'],
    rows: [
      ['图案', number.format(Object.keys(drawing.patterns).length)],
      ['线性渐变', number.format(Object.keys(drawing.gradients).length)],
    ],
  })
  if (Object.keys(report.ignored_counts).length) tables.push({
    ...counts('正常省略', report.ignored_counts), normal: true,
    note: '这些对象按源图的显示规则省略，未计入解析失败。',
  })
  return { facts, findings, tables, fonts }
}

export const selectionNote = '点选直线可按已知长度标定。选区和单位设置仅保存在当前浏览器，按图元包围盒与选区是否相交筛选。'

/** 保持单元格为单行纯文本，防止图纸名称、布局及字体注入表格、链接或 HTML。 */
function escapeText(text: string) {
  return text.replace(/\s+/g, ' ').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/[\\|*_[\]~#!`]/g, '\\$&')
}

/** 生成独立的 Markdown 表格，不依赖浏览器的折叠或滚动状态。 */
function markdownTable({ headers, rows }: ReportTable) {
  return [headers, headers.map(() => '---'), ...rows]
    .map(row => '| ' + row.map(escapeText).join(' | ') + ' |').join('\n')
}

/** 完整导出当前诊断快照，包含收起的统计和字体详情。 */
export function cadReportMarkdown(filename: string, report: ReturnType<typeof createCadReport>) {
  const lines = ['# 图纸诊断报告', '**图纸** ' + escapeText(filename)]
  for (const item of report.findings) {
    lines.push('## ' + item.level + ' · ' + escapeText(item.title), item.advice)
    if (item.detail) lines.push(markdownTable(item.detail))
    for (const [label, objects] of item.groups ?? []) {
      lines.push('### ' + escapeText(label), markdownTable({
        title: label, headers: ['顶层句柄', '实例路径', '类型', '图层及上级图层', '定位'],
        rows: objects.map(obj => [
          obj.handle, obj.path, entityLabel(obj.kind), obj.layers.join(' → '),
          obj.location === 'entity' ? '图元' : obj.bounds ? '范围 ' + obj.bounds.min.join(', ') + ' 至 ' + obj.bounds.max.join(', ') : '仅来源',
        ]),
      }))
    }
    if (item.omitted) lines.push('另有 ' + item.omitted + ' 条明细未列出，已计入汇总。')
  }
  lines.push('## 基础信息', markdownTable({ title: '基础信息', headers: ['属性', '内容'], rows: report.facts }), selectionNote)
  if (report.fonts.length) lines.push('## 字体依赖', markdownTable({
    title: '字体依赖', headers: ['字体', '状态', '来源', '引用段数', '本机显示段数', '替代字体', '缺字样例'],
    rows: report.fonts.map(font => [
      font.name, fontStatusLabels[font.status], font.scope_type === 'PROJECT' ? '项目' : font.scope_type === 'USER' ? '个人' : font.scope_type === 'SYSTEM' ? '系统' : '—',
      number.format(font.references), number.format(font.browser_count), font.substitutes.join('、') || '—', font.missing_samples?.join('、') || '—',
    ]),
  }))
  for (const table of report.tables) {
    lines.push('## ' + table.title, markdownTable(table))
    if (table.note) lines.push(table.note)
  }
  return lines.join('\n\n') + '\n'
}
