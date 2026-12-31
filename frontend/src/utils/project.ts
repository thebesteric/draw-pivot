const stages: Record<string, string> = {
  awaiting_upload: '待上传主图',
  assessing: '资料评估中',
  waiting_input: '待补充资料',
  designing: '设计中',
  reviewing: '待审阅',
  finalized: '已定稿',
}

/** 主图已存入但评估尚未启动时，仅说明文件已上传，不推进设计阶段。 */
export function stageLabel(stage: string, hasMain?: boolean) {
  if (stage === 'awaiting_upload' && hasMain === undefined) return '上传资料'
  if (stage === 'awaiting_upload' && hasMain) return '主图已上传'
  return Object.hasOwn(stages, stage) ? stages[stage] : stage
}

const formatter = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

/** 兼容接口返回的时区偏移和微秒精度，使用浏览器本地时间显示。 */
export function projectTime(value: string) {
  const date = new Date(value.replace(/(\.\d{3})\d+/, '$1').replace(/([+-]\d\d)(\d\d)$/, '$1:$2'))
  return Number.isNaN(date.getTime()) ? '—' : formatter.format(date).replaceAll('/', '-')
}
