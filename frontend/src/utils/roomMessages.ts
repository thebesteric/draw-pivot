import type { BoundaryIssue } from '../api/room'

/** 单间校正与家具试算共用原始几何提示。 */
export const issueLabels: Record<BoundaryIssue['code'], string> = {
  INNER_RING: '内部闭环，请核实是否为墙体或柱子',
  PARTITION: '内部墙段未闭合，请核对房间分隔',
  LABELS: '存在多个房名，请缩小范围',
  GAP: '疑似墙线缺口，请核对门窗或描边',
  ENDPOINT: '悬空端点，请核对相邻墙线',
  SWING: '按门扇推断门洞，请核对宽度',
  GLAZING: '按同块连续窗框线补全，请核对窗宽',
  SEAM: '已连接共线微缝，请核对两端墙线',
  COLUMN: '按相接柱边闭合，请核对柱位及净面积',
  COLUMN_OVERLAP: '轮廓包含柱体，请核实柱边和房间净界',
  SHAFT: '存在井道标注或轮廓，请核对是否属于房间',
  WALL_BAND: '轮廓含狭长分支，请核对墙带与实际使用范围',
  SMALL_SPACE: '小空间待核对，可框选或手动描边',
  FRAME: '按同一图块的边框与开启弧补全，请核对洞口',
  REVEAL: '按对侧洞口和两条侧壁补全，请核对内侧边界和洞宽',
  JUNCTION: '已对齐微小接缝，请核对墙角',
  CONFLICT: '门窗证据不匹配，请手动核对',
}

export const notices: Record<string, string> = {
  STRUCTURE_CONFLICT: '选区内存在柱体或井道线索，请核对实际边界后手动描边。',
  BOUNDARY_CONFLICT: '选区内有内部闭环或未闭合的隔墙，请定位核对后手动描边。',
  POINT_ON_WALL: '点击位置在墙线或门窗洞口上，请向房间内部移动后再点选。',
  POINT_TOO_SMALL: '该区域过窄或过小，可能是墙带或构件。请换个位置点选，或框选核对。',
  POINT_COLUMN: '柱体进入候选范围，未自动计算净面积。',
  POINT_SHAFT: '发现井道线索，已保留原图位置供复核。',
  POINT_WALL_BAND: '疑似不规则墙带，请核对实际空间边界。',
  POINT_TOO_LARGE: '该轮廓可能是整层外框。请框选单个房间核对。',
  POINT_CONFLICT: '区域内有隔墙、内环或多个房名，无法确定单个房间。请框选核对。',
  POINT_NO_WALLS: '附近没有识别到可用的直墙。请检查墙体图层，或框选后手动描边。',
  POINT_SEARCH_LIMIT: '已向四周搜索 24 米，未找到可靠的闭合边界。请框选房间后检查墙线或手动描边。',
  OPEN_BOUNDARY: '未识别到包围选区中心的闭合房间。请调整选区，或手动描边。',
  UNKNOWN_UNIT: '单位待确认。请在底部选择源图单位，或点选直线标定后重新识别。',
  NO_NAME: '没有识别到房名，请补充。',
  MULTIPLE_NAMES: '有多处房名候选，请核对名称。',
  COMPLEX_BOUNDARY: '轮廓超过 128 个顶点，请缩小选区或手动描边。',
  WALL_GAP_CLOSED: '选区内已连接不超过 1 mm 的共线墙缝，请核对边界。',
  CURVED_WALL: '选区包含曲墙，自动识别仅使用直墙。',
  OPENING_LIMIT: '洞口数量超过上限，请缩小选区。',
}
