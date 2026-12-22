import type { BlockEnum, CommonNodeType, Node, NodeRunningStatus } from '../types'

export type SchematicDirection = 'LR' | 'TB'

export type SchematicBranchKind =
  | 'condition'
  | 'else'
  | 'classifier'
  | 'failure'
  | 'action'
  | 'timeout'
  | 'route'

export type SchematicEdgeBranch = {
  /** Compact text displayed directly inside the edge pill. */
  shortLabel: string
  /** Optional prefix badge (e.g. IF, ELIF, Class 1). */
  badge?: string
  /** Full details rendered inside the hover tooltip. */
  details: string[]
  /** Visual category of the branch. */
  kind: SchematicBranchKind
  /** Deterministic vertical/horizontal branch order on the source node. */
  order: number
}

export type SchematicContainerSummary = {
  /** Total non-note child nodes inside this container. */
  childCount: number
  /** Number of edges connecting nodes inside this container. */
  edgeCount: number
  /** Compact list of child previews (excluding internal start placeholders when others exist). */
  previewItems: {
    id: string
    title: string
    type: BlockEnum
  }[]
}

export type SchematicNode = {
  id: string
  title: string
  type: BlockEnum
  /** Underlying node data kept read-only for BlockIcon and branch/tool metadata. */
  rawData: CommonNodeType
  /** Original canvas coordinates used only as stable tie-breakers. */
  originalPosition: { x: number; y: number }
  runningStatus?: NodeRunningStatus
  isContainer: boolean
  containerSummary?: SchematicContainerSummary
  isSelectedOnCanvas: boolean
  isDisconnected?: boolean
}

export type SchematicEdge = {
  id: string
  source: string
  target: string
  sourceHandle?: string | null
  targetHandle?: string | null
  branch?: SchematicEdgeBranch
  sourceRunningStatus?: NodeRunningStatus
  targetRunningStatus?: NodeRunningStatus
  isBackEdge?: boolean
}

export type SchematicScopeGraph = {
  scopeId: string | null
  scopeTitle: string | null
  scopeType: BlockEnum | null
  nodes: SchematicNode[]
  edges: SchematicEdge[]
  hiddenNoteCount: number
  containerCount: number
}

export type GridPoint = {
  x: number
  y: number
}

export type SchematicPositionedNode = SchematicNode & {
  col: number
  row: number
  x: number
  y: number
  width: number
  height: number
}

export type SchematicRoutedEdge = SchematicEdge & {
  points: GridPoint[]
  svgPath: string
  labelPosition: GridPoint
  /** Tangent direction at target end for clean arrowhead rendering. */
  endDirection: 'right' | 'left' | 'down' | 'up'
}

export type SchematicGridMetrics = {
  direction: SchematicDirection
  nodeWidth: number
  nodeHeight: number
  colGap: number
  rowGap: number
  cellWidth: number
  cellHeight: number
  paddingX: number
  paddingY: number
  cols: number
  rows: number
  canvasWidth: number
  canvasHeight: number
  disconnectedRowStart: number | null
}

export type SchematicLayoutResult = {
  nodes: SchematicPositionedNode[]
  edges: SchematicRoutedEdge[]
  metrics: SchematicGridMetrics
}

export type SchematicBreadcrumbItem = {
  id: string | null
  title: string
  type?: BlockEnum
}

export type SchematicGraphSource = {
  nodes: Node[]
  edges: import('../types').Edge[]
}
