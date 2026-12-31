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

/** 服务器计算的几何与来源，不能用校正表单覆盖。 */
export interface RoomResult {
  scope: RoomScope
  shape: RoomShape
  area_mm2: number | null
  to_mm: [number, number, number] | null
  walls: { start: Point; end: Point; source: string }[]
  notices: string[]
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
