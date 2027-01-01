import { api } from './index'
import type { Bounds, Point } from '../types/cad'

/** 标定必须能追溯到同一原件中的一条直线。 */
export interface Calibration {
  entity_id: string
  length_mm: number
}

/** 单房间分析使用源图选区，换算比例由服务端核实。 */
export interface RoomScope {
  sha256: string
  selection: Bounds
  seed?: Point | null
  excluded_sources?: string[]
  unit: string | null
  calibration: Calibration | null
}

/** 洞口起止位置为所在有向边上的比例。 */
export interface Opening {
  kind: 'door' | 'window'
  edge: number
  start: number
  end: number
}

/** 允许人工修改的房间数据。 */
export interface RoomShape {
  name: string
  boundary: Point[]
  openings: Opening[]
}

/** 只读复核项，坐标与实例路径均来自当前主图。 */
export interface BoundaryIssue {
  /** 原图定位和试算复用的复核原因。 */
  code: 'COLUMN_OVERLAP' | 'SHAFT' | 'WALL_BAND' | 'SMALL_SPACE'
    | 'GAP' | 'ENDPOINT' | 'INNER_RING' | 'PARTITION' | 'LABELS' | 'SWING' | 'JUNCTION' | 'CONFLICT' | 'COLUMN' | 'FRAME' | 'REVEAL' | 'GLAZING' | 'SEAM'
  bounds: Bounds
  sources: string[]
  label?: string | null
  width_mm: number | null
}

/** 一条原图墙段，多段线展开后共享同一实例路径。 */
export interface RoomWall {
  start: Point
  end: Point
  source: string
}

/** 单个内环的可定位原图证据，不表示应当排除。 */
export interface ReviewTarget {
  source: string
  code: 'INNER_RING'
  bounds: Bounds
  size_mm: [number, number]
}

/** 单间和批量按原始输入重新校验，不上传画布或客户端指定的裁剪范围。 */
export type ReviewScope = RoomScope | (Pick<RoomScope, 'sha256' | 'unit' | 'calibration' | 'excluded_sources'> & { point: Point })

/** 只读几何对照。识别冲突时仍能参考外轮廓，但没有可用的净面积。 */
export interface TrialProfile {
  corners: number
  area_mm2: number | null
  doors_mm: number[]
  windows_mm: number[]
}

/** 每个点位与框选范围独立计算，不写入已保存房间。 */
export interface ExclusionTrial {
  status: 'candidate' | 'structure' | 'limit' | 'conflict' | 'changed' | 'unavailable'
  before: TrialProfile | null
  after: TrialProfile | null
  boundary_changed: boolean | null
  openings_changed: boolean | null
  blocking_source: string | null
  issues: BoundaryIssue[]
  notices: string[]
}

/** 模型只提供线索，不返回修改草稿或排除图元的指令。 */
export interface VisionReview {
  trial: ExclusionTrial | null
  status: 'ready' | 'unknown' | 'disabled' | 'unavailable' | 'crop_failed' | 'busy'
  cache: 'hit' | 'merged' | 'miss' | 'refresh' | null
  finding: {
    category: 'coffee_table' | 'other_furniture' | 'column' | 'wall' | 'shaft' | 'room' | 'other' | 'unknown'
    evidence: string
    uncertainty: string
  } | null
}

/** 服务器计算的几何与来源，不能用校正表单覆盖。 */
export interface RoomResult {
  scope: RoomScope
  shape: RoomShape
  area_mm2: number | null
  to_mm: [number, number, number] | null
  walls: RoomWall[]
  excluded_walls?: RoomWall[]
  notices: string[]
  issues?: BoundaryIssue[]
  review_targets?: ReviewTarget[]
  edge_sources: string[][]
  opening_sources: string[][]
  name_source: string | null
}

/** 同一主图内可组合复用的楼层、区域和方案名称。 */
export interface GroupInput {
  floor: string
  zone: string
  scheme: string
}

/** 有房间后建立分组基准，组内比例必须一致。 */
export interface DrawingGroup extends GroupInput {
  id: string
  version: number
  basis: {
    unit: string
    calibration: Calibration | null
    to_mm: [number, number, number]
    to_source: [number, number, number]
  } | null
}

/** 摘要供叠图和批量统计使用，不含详细墙线。 */
export interface RoomSummary {
  id: string
  version: number
  group_id: string
  shape: RoomShape
  area_mm2: number
}

/** 房间管理目录，历史版本只读。 */
export interface RoomCatalog {
  current: boolean
  groups: DrawingGroup[]
  rooms: RoomSummary[]
}

/** 完整校正稿只能依据房间编号读取。 */
export interface RoomDetail {
  id: string
  group_id: string
  version: number
  result: RoomResult
}

/** 必须再次确认对应版本的重叠对象后才能保存。 */
interface Change {
  saved: RoomDetail | null
  overlaps: { id: string; version: number; name: string; area_mm2: number }[]
}

/** 分区只描述主图位置，不绑定分组或创建房间。 */
export interface PlanRegion {
  key: string
  title_issue: 'MISSING' | 'AMBIGUOUS' | 'DUPLICATE' | null
  sources: { text: string; position: Point; source: string }[]
  version: number
  confirmed_title: string | null
  bounds: Bounds
  title: string | null
  label_count: number
  examples: string[]
}

/** 自动分区的只读结果，受限时可以改用框选。 */
export interface PlanResult {
  regions: PlanRegion[]
  limited: boolean
}

/** 不允许把单间排除清单带入整图扫描。 */
export type BatchRequest = Pick<RoomScope, 'sha256' | 'unit' | 'calibration'> & {
  group_id?: string
  selection?: Bounds
}

/** 单间证据在进入校正时加载，预览只传递定位与展示信息。 */
export interface BatchItem {
  seed: Point
  bounds: Bounds
  name: string
  shape: RoomShape | null
  area_mm2: number | null
  reason: string | null
  label_hints: string[]
  checks: BoundaryIssue['code'][]
  review_sources?: string[]
}

/** 只读扫描结果，包含未能完整处理的提示。 */
export interface BatchResult {
  selection: Bounds
  items: BatchItem[]
  /** 每组引用本轮 items 的零基下标，旧版响应按单点展示。 */
  review_groups?: number[][]
  review_targets?: Record<string, ReviewTarget>
  existing_count: number
  truncated: boolean
}

/** 房间与分组接口均限定在单个项目、主图版本中。 */
export function roomApi(projectId: string, fileId: string, signal: AbortSignal) {
  const base = '/projects/' + projectId + '/files/' + fileId
  const rooms = base + '/rooms'
  const groups = base + '/room-scopes'
  return {
    /** 加载全部轮廓，用同一份数据支持过滤与统计。 */
    async catalog() {
      return (await api.get<RoomCatalog>(rooms, { signal })).data
    },
    /** 点击编辑后再请求房间的完整来源。 */
    async read(id: string) {
      return (await api.get<RoomDetail>(rooms + '/' + id, { signal })).data
    },
    /** 重新分析只生成新候选。 */
    async recognize(scope: RoomScope) {
      return (await api.post<RoomResult>(rooms + '/recognize', scope, { signal })).data
    },
    /** 点选恢复原始定位点，框选保留选区和已排除实例，独立等待模型返回。 */
    async reviewVision(input: ReviewScope, source: string, group: DrawingGroup | undefined, refresh: boolean) {
      const { sha256, unit, calibration, excluded_sources } = input
      const scope = 'seed' in input && input.seed ? { sha256, unit, calibration, excluded_sources, point: input.seed } : input
      return (await api.post<VisionReview>(rooms + '/review-vision', {
        scope, source, group_id: group?.id, group_version: group?.version, refresh,
      }, { signal, timeout: 210000 })).data
    },
    /** 整图分区独立于所选楼层与方案，切换标定时取消旧请求。 */
    async detectPlans(request: Pick<RoomScope, 'sha256' | 'unit' | 'calibration'>, signalOverride: AbortSignal) {
      return (await api.post<PlanResult>(rooms + '/detect-plans', request, { signal: signalOverride, timeout: 90000 })).data
    },
    /** 只提交图名和版本，服务端重新提取图纸证据。 */
    async reviewPlan(basis: Pick<RoomScope, 'sha256' | 'unit' | 'calibration'>, region: PlanRegion, title: string | null) {
      return (await api.put<PlanRegion>(rooms + '/plan-review', {
        ...basis, key: region.key, expected_version: region.version, title,
      }, { signal })).data
    },
    /** 单次整图扫描可能包含多轮点选核验，单独设置等待时间。 */
    async recognizeBatch(request: BatchRequest) {
      return (await api.post<BatchResult>(rooms + '/recognize-batch', request, { signal, timeout: 90000 })).data
    },
    /** 发送源图点击点和比例依据，搜索范围与候选均由服务端确定。 */
    async recognizePoint(request: Omit<RoomScope, 'selection' | 'seed'> & { point: Point }) {
      return (await api.post<RoomResult>(rooms + '/recognize-point', request, { signal })).data
    },
    /** 新增不传房间编号，更新必须指定目标和读取时的版本。 */
    async confirm(scope: RoomScope, shape: RoomShape, room: RoomDetail | undefined, group: DrawingGroup | undefined,
      acknowledged: Record<string, number> = {}) {
      const body = { scope, shape, expected_version: room?.version ?? 0, group_id: group?.id, group_version: group?.version, acknowledged }
      return (room ? await api.put<Change>(rooms + '/' + room.id, body, { signal }) : await api.post<Change>(rooms, body, { signal })).data
    },
    /** 只有当前版本可被删除。 */
    async remove(room: RoomSummary) {
      await api.delete(rooms + '/' + room.id, { signal, params: { expected_version: room.version } })
    },
    /** 创建分组或更新已有分组名称。 */
    async saveGroup(input: GroupInput, previous?: DrawingGroup) {
      return (previous
        ? await api.put<DrawingGroup>(groups + '/' + previous.id, { ...input, expected_version: previous.version }, { signal })
        : await api.post<DrawingGroup>(groups, input, { signal })).data
    },
    /** 只允许删除空分组。 */
    async removeGroup(group: DrawingGroup) {
      await api.delete(groups + '/' + group.id, { signal, params: { expected_version: group.version } })
    },
  }
}
