import { expect, test } from '@playwright/test'
import MarkdownIt from 'markdown-it'
import type { Drawing } from '../src/types/cad'
import { cadReportMarkdown, createCadReport } from '../src/utils/cadReport'

/** 隔离诊断汇总测试，覆盖样图中不一定出现的失败、降级和特殊字符。 */
function sampleDrawing(): Drawing {
  return {
    report: {
      source_id: 'sample', source_sha256: null, objects: [], omitted_counts: {},
      dwg_version: 'AC1032', source_unit: null, bounds_source: null, layers: [],
      layouts: ['A|B\n![图](https://example.org/a)'], dependencies: [], unsupported_objects: ['INSERT'],
      entity_counts: { INSERT: 2 }, rendered_counts: { LINE: 1234 }, ignored_counts: { EMPTY_ATTRIBUTE: 6 },
      failed_counts: { INSERT: 1 }, approximate_counts: { PATTERN_OUTLINE: 2 },
      issues: ['PREVIEW_ONLY', 'APPROXIMATE_GEOMETRY', 'UNIT_UNCONFIRMED', 'PARTIAL_GEOMETRY', 'NEW_CODE']
        .map(code => ({ code, message: '<script>example</script>', blocks: [] })),
    },
    entities: [], layers: [], styles: [], patterns: {}, gradients: {}, line_marks: {}, glyphs: [],
    font_dependencies: [], runs: {}, font_usage: {}, substitutions: {},
  }
}

test('失败与近似按级别排列，正常省略不计入警告，标定后保留原始单位', () => {
  const report = createCadReport(sampleDrawing(), 'custom', 10, false)
  expect(report.findings.map(item => item.level)).toEqual(['错误', '警告', '警告', '提示'])
  expect(report.findings[0].detail?.rows).toEqual([['块参照 INSERT', '1']])
  expect(report.findings[1].detail?.rows).toEqual([['图案仅显示轮廓', '2']])
  expect(report.tables.at(-1)?.rows).toEqual([['空属性', '6']])
  expect(report.facts).toContainEqual(['原始单位', '未知'])
  expect(report.facts).toContainEqual(['预览单位', '1 图形单位 = 10 mm'])
})

test('导出转义图纸中的标记，保留表格结构及只在一列出现的类型', () => {
  const report = createCadReport(sampleDrawing(), '', undefined, false)
  const markdown = cadReportMarkdown('[链接](https://example.org).dwg', report)
  const html = new MarkdownIt({ html: true }).render(markdown)
  expect(html).not.toMatch(/<(?:img|script|a)\b/)
  expect(html).toContain('<td>A|B ![图](https://example.org/a)</td>')
  expect(markdown).toContain('| 块参照 INSERT | 2 | — |')
  expect(markdown).toContain('| 直线 LINE | — | 1,234 |')
})

test('项目字体与缺字样例同步写入导出报告', () => {
  const drawing = sampleDrawing()
  drawing.font_dependencies = [{
    name: 'demo.shx', scope_type: 'PROJECT', references: 3, status: 'partial',
    browser_count: 1, substitutes: ['simsun.ttc'], missing_samples: ['缺', '字'],
  }]
  const markdown = cadReportMarkdown('project.dwg', createCadReport(drawing, 'mm', 1, false))
  expect(markdown).toContain('项目库优先')
  expect(markdown).toContain('| demo.shx | 部分缺字 | 项目 | 3 | 1 | simsun.ttc | 缺、字 |')
})

test('导出保留诊断版本、实例路径、范围和截断数量', () => {
  const sample = sampleDrawing()
  sample.report.source_sha256 = 'ab'.repeat(32)
  sample.report.objects = [{
    category: 'failed', kind: 'INSERT', handle: 'A', path: 'A/2', layers: ['设备', '图框'],
    reason: 'EMPTY_BLOCK', location: 'source', bounds: null,
  }, {
    category: 'failed', kind: 'LEADER', handle: 'B', path: 'B/1', layers: ['标注'],
    reason: 'UNSUPPORTED_ENTITY', location: 'bounds', bounds: { min: [1, 2], max: [5, 6] },
  }]
  sample.report.failed_counts.LEADER = 4
  sample.report.omitted_counts.failed = 3
  const markdown = cadReportMarkdown('sample.dwg', createCadReport(sample, '', undefined, false))
  expect(markdown).toContain(sample.report.source_sha256)
  expect(markdown).toContain('| A | A/2 | 块参照 INSERT | 设备 → 图框 | 仅来源 |')
  expect(markdown).toContain('范围 1, 2 至 5, 6')
  expect(markdown).toContain('另有 3 条明细未列出')
})
