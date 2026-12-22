import type {
  GridPoint,
  SchematicEdge,
  SchematicGridMetrics,
  SchematicPositionedNode,
  SchematicRoutedEdge,
} from './types'

const CORNER_RADIUS = 12
const BUS_TRACK_STEP = 14
const CORRIDOR_TRACK_STEP = 10
const PARALLEL_EDGE_OFFSET = 14

type AxisPoint = {
  /** Coordinate along the primary flow axis (x for LR, y for TB). */
  m: number
  /** Coordinate along the perpendicular lane axis (y for LR, x for TB). */
  c: number
}

function simplifyOrthogonalPoints(points: GridPoint[]): GridPoint[] {
  if (points.length <= 2) return points

  // Remove consecutive duplicate points
  const deduped: GridPoint[] = [points[0]!]
  for (let i = 1; i < points.length; i += 1) {
    const prev = deduped[deduped.length - 1]!
    const curr = points[i]!
    if (Math.hypot(curr.x - prev.x, curr.y - prev.y) > 0.5) deduped.push(curr)
  }

  if (deduped.length <= 2) return deduped

  // Collapse collinear intermediate points
  const collapsed: GridPoint[] = [deduped[0]!]
  for (let i = 1; i < deduped.length - 1; i += 1) {
    const prev = collapsed[collapsed.length - 1]!
    const curr = deduped[i]!
    const next = deduped[i + 1]!
    const sameX = Math.abs(prev.x - curr.x) < 0.5 && Math.abs(curr.x - next.x) < 0.5
    const sameY = Math.abs(prev.y - curr.y) < 0.5 && Math.abs(curr.y - next.y) < 0.5
    if (!sameX && !sameY) collapsed.push(curr)
  }
  collapsed.push(deduped[deduped.length - 1]!)

  return collapsed
}

/**
 * Converts an orthogonal polyline into an SVG path with straight segments
 * and smooth circular-arc rounded bends at every corner.
 */
export function buildRoundedOrthogonalPath(rawPoints: GridPoint[], radius = CORNER_RADIUS): string {
  const points = simplifyOrthogonalPoints(rawPoints)
  if (points.length === 0) return ''
  if (points.length === 1) return `M ${points[0]!.x} ${points[0]!.y}`

  const segments: string[] = [`M ${roundCoord(points[0]!.x)} ${roundCoord(points[0]!.y)}`]

  for (let i = 1; i < points.length - 1; i += 1) {
    const prev = points[i - 1]!
    const curr = points[i]!
    const next = points[i + 1]!

    const v1x = curr.x - prev.x
    const v1y = curr.y - prev.y
    const v2x = next.x - curr.x
    const v2y = next.y - curr.y

    const len1 = Math.hypot(v1x, v1y)
    const len2 = Math.hypot(v2x, v2y)

    if (len1 < 0.5 || len2 < 0.5) continue

    const ux1 = v1x / len1
    const uy1 = v1y / len1
    const ux2 = v2x / len2
    const uy2 = v2y / len2

    // If segments are collinear, draw a straight line to curr
    const cross = ux1 * uy2 - uy1 * ux2
    if (Math.abs(cross) < 0.01) {
      segments.push(`L ${roundCoord(curr.x)} ${roundCoord(curr.y)}`)
      continue
    }

    const r = Math.min(radius, len1 / 2, len2 / 2)
    const beforeX = curr.x - ux1 * r
    const beforeY = curr.y - uy1 * r
    const afterX = curr.x + ux2 * r
    const afterY = curr.y + uy2 * r
    const sweep = cross > 0 ? 1 : 0

    segments.push(`L ${roundCoord(beforeX)} ${roundCoord(beforeY)}`)
    segments.push(
      `A ${roundCoord(r)} ${roundCoord(r)} 0 0 ${sweep} ${roundCoord(afterX)} ${roundCoord(afterY)}`,
    )
  }

  const last = points[points.length - 1]!
  segments.push(`L ${roundCoord(last.x)} ${roundCoord(last.y)}`)
  return segments.join(' ')
}

function roundCoord(value: number): string {
  return Number(value.toFixed(2)).toString()
}

type IntervalSlot = {
  start: number
  end: number
}

/**
 * Greedy interval track allocator ensuring buses or corridor segments
 * with overlapping cross-axis spans receive distinct parallel tracks.
 */
function allocateTrackIndex(
  buckets: Map<number, IntervalSlot[][]>,
  bucketKey: number,
  a: number,
  b: number,
): number {
  const start = Math.min(a, b)
  const end = Math.max(a, b)
  const tracks = buckets.get(bucketKey) ?? []

  for (let i = 0; i < tracks.length; i += 1) {
    const overlaps = tracks[i]!.some((slot) => slot.start <= end + 2 && slot.end >= start - 2)
    if (!overlaps) {
      tracks[i]!.push({ start, end })
      return i
    }
  }

  tracks.push([{ start, end }])
  buckets.set(bucketKey, tracks)
  return tracks.length - 1
}

function computeParallelPairOffset(index: number, total: number, maxSpan: number): number {
  if (total <= 1) return 0
  const step = Math.min(PARALLEL_EDGE_OFFSET, maxSpan / (total - 1))
  return (index - (total - 1) / 2) * step
}

/**
 * Routes edges using Shared-Trunk Orthogonal Bus Routing:
 * - Outgoing edges from the same source exit from one unified center port and share
 *   a single orthogonal bus stem, eliminating port-spread jogs and crossings.
 * - Pure N-to-1 fan-in merges converge on one symmetric target-side merge bus.
 * - Distinct sources whose fan-out spans overlap receive separate gutter tracks.
 * - Multi-stage skip edges and back-edges route through inter-lane corridors with zero node hits.
 */
export function routeSchematicEdges(
  nodes: SchematicPositionedNode[],
  edges: SchematicEdge[],
  metrics: SchematicGridMetrics,
): SchematicRoutedEdge[] {
  if (edges.length === 0) return []

  const isLR = metrics.direction === 'LR'
  const nodeById = new Map(nodes.map((node) => [node.id, node]))

  const occupiedStageLane = new Set<string>()
  const getStage = (n: SchematicPositionedNode) => (isLR ? n.col : n.row)
  const getLane = (n: SchematicPositionedNode) => (isLR ? n.row : n.col)
  const getMainStart = (n: SchematicPositionedNode) => (isLR ? n.x : n.y)
  const getCrossStart = (n: SchematicPositionedNode) => (isLR ? n.y : n.x)

  const nodeMainSize = isLR ? metrics.nodeWidth : metrics.nodeHeight
  const nodeCrossSize = isLR ? metrics.nodeHeight : metrics.nodeWidth
  const stageGap = isLR ? metrics.colGap : metrics.rowGap
  const laneGap = isLR ? metrics.rowGap : metrics.colGap
  const cellCrossSize = nodeCrossSize + laneGap
  const paddingCross = isLR ? metrics.paddingY : metrics.paddingX
  const totalLanes = isLR ? metrics.rows : metrics.cols

  for (const node of nodes) {
    occupiedStageLane.add(`${getStage(node)}:${getLane(node)}`)
  }

  const hasObstacleBetweenStages = (fromStage: number, toStage: number, lane: number): boolean => {
    const low = Math.min(fromStage, toStage)
    const high = Math.max(fromStage, toStage)
    for (let s = low + 1; s < high; s += 1) {
      if (occupiedStageLane.has(`${s}:${lane}`)) return true
    }
    return false
  }

  const validEdges = edges.filter((edge) => nodeById.has(edge.source) && nodeById.has(edge.target))

  // Only spread ports for rare parallel multi-edges connecting the exact same (source, target) pair
  const pairGroups = new Map<string, SchematicEdge[]>()
  for (const edge of validEdges) {
    const key = `${edge.source}->${edge.target}`
    const list = pairGroups.get(key) ?? []
    list.push(edge)
    pairGroups.set(key, list)
  }
  for (const list of pairGroups.values()) {
    list.sort((a, b) => (a.branch?.order ?? 0) - (b.branch?.order ?? 0) || a.id.localeCompare(b.id))
  }

  const getEdgePortC = (
    edge: SchematicEdge,
  ): { srcC: number; tgtC: number; isParallel: boolean } => {
    const src = nodeById.get(edge.source)!
    const tgt = nodeById.get(edge.target)!
    const srcCenterC = getCrossStart(src) + nodeCrossSize / 2
    const tgtCenterC = getCrossStart(tgt) + nodeCrossSize / 2
    const siblings = pairGroups.get(`${edge.source}->${edge.target}`) ?? [edge]
    if (siblings.length <= 1) return { srcC: srcCenterC, tgtC: tgtCenterC, isParallel: false }

    const idx = siblings.findIndex((e) => e.id === edge.id)
    const offset = computeParallelPairOffset(idx, siblings.length, Math.max(0, nodeCrossSize - 24))
    return { srcC: srcCenterC + offset, tgtC: tgtCenterC + offset, isParallel: true }
  }

  // Pre-classify adjacent-stage edges (tgtStage === srcStage + 1) into Source Fan-out Buses
  // vs pure Target Merge Buses so every 1-to-N split and N-to-1 convergence shares one clean bus.
  const adjacentEdges = validEdges.filter((edge) => {
    const src = nodeById.get(edge.source)!
    const tgt = nodeById.get(edge.target)!
    return getStage(tgt) === getStage(src) + 1
  })

  const adjOutBySource = new Map<string, SchematicEdge[]>()
  const adjInByTarget = new Map<string, SchematicEdge[]>()
  for (const edge of adjacentEdges) {
    const outList = adjOutBySource.get(edge.source) ?? []
    outList.push(edge)
    adjOutBySource.set(edge.source, outList)

    const inList = adjInByTarget.get(edge.target) ?? []
    inList.push(edge)
    adjInByTarget.set(edge.target, inList)
  }

  const sourceFanOutBusM = new Map<string, number>()
  const targetMergeBusM = new Map<string, number>()
  const isPureMergeEdge = new Set<string>()

  const fanOutGutterTracks = new Map<number, IntervalSlot[][]>()
  const mergeGutterTracks = new Map<number, IntervalSlot[][]>()
  const laneCorridorTracks = new Map<number, IntervalSlot[][]>()

  const baseFanOutOffset = isLR ? 30 : 26
  const maxFanOutOffset = Math.max(baseFanOutOffset, Math.floor(stageGap * 0.42))
  const baseMergeOffset = isLR ? 30 : 26
  const maxMergeOffset = Math.max(baseMergeOffset, Math.floor(stageGap * 0.42))

  // Identify pure fan-in merge edges (source has single adjacent output, target has >= 2 adjacent inputs)
  const mergeGroupsByTarget = new Map<string, SchematicEdge[]>()
  for (const edge of adjacentEdges) {
    const outCount = adjOutBySource.get(edge.source)?.length ?? 0
    const inCount = adjInByTarget.get(edge.target)?.length ?? 0
    if (outCount === 1 && inCount >= 2) {
      isPureMergeEdge.add(edge.id)
      const list = mergeGroupsByTarget.get(edge.target) ?? []
      list.push(edge)
      mergeGroupsByTarget.set(edge.target, list)
    }
  }

  // Allocate one bus track per fanning source (sorted by lane for deterministic ordering)
  const fanOutSourceIds = Array.from(adjOutBySource.keys()).sort((a, b) => {
    const na = nodeById.get(a)!
    const nb = nodeById.get(b)!
    return getStage(na) - getStage(nb) || getLane(na) - getLane(nb)
  })

  for (const sourceId of fanOutSourceIds) {
    const src = nodeById.get(sourceId)!
    const srcStage = getStage(src)
    const srcExitM = getMainStart(src) + nodeMainSize
    const nonMergeEdges = (adjOutBySource.get(sourceId) ?? []).filter(
      (e) => !isPureMergeEdge.has(e.id),
    )
    const bendingEdges = nonMergeEdges.filter((e) => {
      const { srcC, tgtC } = getEdgePortC(e)
      return Math.abs(srcC - tgtC) >= 1
    })
    if (bendingEdges.length === 0) continue

    const crossValues: number[] = []
    for (const edge of bendingEdges) {
      const { srcC, tgtC } = getEdgePortC(edge)
      crossValues.push(srcC, tgtC)
    }
    const minC = Math.min(...crossValues)
    const maxC = Math.max(...crossValues)
    const trackIdx = allocateTrackIndex(fanOutGutterTracks, srcStage, minC, maxC)
    const busM = Math.min(
      srcExitM + maxFanOutOffset,
      srcExitM + baseFanOutOffset + trackIdx * BUS_TRACK_STEP,
    )
    sourceFanOutBusM.set(sourceId, busM)
  }

  // Allocate one symmetric target-side merge bus per pure fan-in target
  const mergeTargetIds = Array.from(mergeGroupsByTarget.keys()).sort((a, b) => {
    const na = nodeById.get(a)!
    const nb = nodeById.get(b)!
    return getStage(na) - getStage(nb) || getLane(na) - getLane(nb)
  })

  for (const targetId of mergeTargetIds) {
    const tgt = nodeById.get(targetId)!
    const gutterStage = getStage(tgt) - 1
    const tgtEnterM = getMainStart(tgt)
    const mergeEdges = mergeGroupsByTarget.get(targetId) ?? []
    const bendingEdges = mergeEdges.filter((e) => {
      const { srcC, tgtC } = getEdgePortC(e)
      return Math.abs(srcC - tgtC) >= 1
    })
    if (bendingEdges.length === 0) continue

    const crossValues: number[] = []
    for (const edge of bendingEdges) {
      const { srcC, tgtC } = getEdgePortC(edge)
      crossValues.push(srcC, tgtC)
    }
    const minC = Math.min(...crossValues)
    const maxC = Math.max(...crossValues)
    const trackIdx = allocateTrackIndex(mergeGutterTracks, gutterStage, minC, maxC)
    const busM = Math.max(
      tgtEnterM - maxMergeOffset,
      tgtEnterM - baseMergeOffset - trackIdx * BUS_TRACK_STEP,
    )
    targetMergeBusM.set(targetId, busM)
  }

  const toGridPoint = (pt: AxisPoint): GridPoint =>
    isLR ? { x: pt.m, y: pt.c } : { x: pt.c, y: pt.m }

  const corridorCenterC = (corridorIndex: number): number => {
    if (corridorIndex < 0) return paddingCross - laneGap * 0.5
    return paddingCross + (corridorIndex + 1) * cellCrossSize - laneGap * 0.5
  }

  const orderedEdges = [...validEdges].sort((a, b) => {
    const spanA = Math.abs(getStage(nodeById.get(a.target)!) - getStage(nodeById.get(a.source)!))
    const spanB = Math.abs(getStage(nodeById.get(b.target)!) - getStage(nodeById.get(b.source)!))
    if (spanA !== spanB) return spanA - spanB
    return (a.branch?.order ?? 0) - (b.branch?.order ?? 0) || a.id.localeCompare(b.id)
  })

  const routed: SchematicRoutedEdge[] = []

  for (const edge of orderedEdges) {
    const src = nodeById.get(edge.source)!
    const tgt = nodeById.get(edge.target)!

    const srcStage = getStage(src)
    const tgtStage = getStage(tgt)
    const srcLane = getLane(src)
    const tgtLane = getLane(tgt)

    const { srcC: srcPortC, tgtC: tgtPortC } = getEdgePortC(edge)
    const srcExitM = getMainStart(src) + nodeMainSize
    const tgtEnterM = getMainStart(tgt)

    let axisPoints: AxisPoint[]
    let labelAxisPoint: AxisPoint

    const isAdjacentForward = tgtStage === srcStage + 1
    const isForwardSkip = tgtStage > srcStage + 1

    if (isAdjacentForward) {
      const fanOutBus = sourceFanOutBusM.get(edge.source)
      const mergeBus = isPureMergeEdge.has(edge.id) ? targetMergeBusM.get(edge.target) : undefined
      const isStraight = Math.abs(srcPortC - tgtPortC) < 1

      if (isStraight) {
        axisPoints = [
          { m: srcExitM, c: srcPortC },
          { m: tgtEnterM, c: tgtPortC },
        ]
        // Align straight sibling branch pill with its bent sibling pills on the shared bus
        if (fanOutBus !== undefined) {
          labelAxisPoint = { m: (fanOutBus + tgtEnterM) / 2, c: tgtPortC }
        } else if (mergeBus !== undefined) {
          labelAxisPoint = { m: (srcExitM + mergeBus) / 2, c: srcPortC }
        } else {
          labelAxisPoint = { m: (srcExitM + tgtEnterM) / 2, c: srcPortC }
        }
      } else if (mergeBus !== undefined) {
        axisPoints = [
          { m: srcExitM, c: srcPortC },
          { m: mergeBus, c: srcPortC },
          { m: mergeBus, c: tgtPortC },
          { m: tgtEnterM, c: tgtPortC },
        ]
        labelAxisPoint = {
          m: (srcExitM + mergeBus) / 2,
          c: srcPortC,
        }
      } else {
        const bendM = fanOutBus ?? srcExitM + baseFanOutOffset
        axisPoints = [
          { m: srcExitM, c: srcPortC },
          { m: bendM, c: srcPortC },
          { m: bendM, c: tgtPortC },
          { m: tgtEnterM, c: tgtPortC },
        ]
        labelAxisPoint = {
          m: (bendM + tgtEnterM) / 2,
          c: tgtPortC,
        }
      }
    } else if (
      isForwardSkip &&
      srcLane === tgtLane &&
      !hasObstacleBetweenStages(srcStage, tgtStage, srcLane)
    ) {
      if (Math.abs(srcPortC - tgtPortC) < 1) {
        axisPoints = [
          { m: srcExitM, c: srcPortC },
          { m: tgtEnterM, c: tgtPortC },
        ]
      } else {
        const bendM = sourceFanOutBusM.get(edge.source) ?? srcExitM + baseFanOutOffset
        axisPoints = [
          { m: srcExitM, c: srcPortC },
          { m: bendM, c: srcPortC },
          { m: bendM, c: tgtPortC },
          { m: tgtEnterM, c: tgtPortC },
        ]
      }
      const refM = sourceFanOutBusM.get(edge.source) ?? srcExitM + baseFanOutOffset
      labelAxisPoint = {
        m: (refM + srcExitM + stageGap) / 2,
        c: tgtPortC,
      }
    } else if (isForwardSkip) {
      const preferredCorridor =
        tgtLane > srcLane
          ? Math.min(srcLane, totalLanes - 1)
          : tgtLane < srcLane
            ? Math.max(0, srcLane - 1)
            : srcLane === 0
              ? -1
              : srcLane - 1

      const corridorTrack = allocateTrackIndex(
        laneCorridorTracks,
        preferredCorridor,
        srcExitM,
        tgtEnterM,
      )
      const centeredTrack =
        corridorTrack === 0 ? 0 : (corridorTrack % 2 === 1 ? 1 : -1) * Math.ceil(corridorTrack / 2)
      const maxCorridorShift = Math.max(0, laneGap * 0.34)
      const laneC =
        corridorCenterC(preferredCorridor) +
        Math.max(-maxCorridorShift, Math.min(maxCorridorShift, centeredTrack * CORRIDOR_TRACK_STEP))

      const sharedFanOut = sourceFanOutBusM.get(edge.source)
      const exitBendM =
        sharedFanOut ??
        Math.min(
          srcExitM + maxFanOutOffset,
          srcExitM +
            baseFanOutOffset +
            allocateTrackIndex(fanOutGutterTracks, srcStage, srcPortC, laneC) * BUS_TRACK_STEP,
        )
      const enterTrack = allocateTrackIndex(mergeGutterTracks, tgtStage - 1, laneC, tgtPortC)
      const enterBendM = Math.max(
        tgtEnterM - maxMergeOffset,
        tgtEnterM - baseMergeOffset - enterTrack * BUS_TRACK_STEP,
      )

      axisPoints = [
        { m: srcExitM, c: srcPortC },
        { m: exitBendM, c: srcPortC },
        { m: exitBendM, c: laneC },
        { m: enterBendM, c: laneC },
        { m: enterBendM, c: tgtPortC },
        { m: tgtEnterM, c: tgtPortC },
      ]

      labelAxisPoint = {
        m: exitBendM + Math.min(110, (enterBendM - exitBendM) * 0.45),
        c: laneC,
      }
    } else {
      // Back-edge or same-stage edge (rare cycle): route safely via outer corridor
      const outerCorridor = srcLane <= tgtLane ? -1 : totalLanes - 1
      const corridorTrack = allocateTrackIndex(
        laneCorridorTracks,
        outerCorridor,
        Math.min(tgtEnterM, srcExitM) - 32,
        Math.max(tgtEnterM, srcExitM) + 32,
      )
      const laneC =
        corridorCenterC(outerCorridor) +
        (outerCorridor < 0
          ? -corridorTrack * CORRIDOR_TRACK_STEP
          : corridorTrack * CORRIDOR_TRACK_STEP)

      const exitM = srcExitM + 24 + corridorTrack * 8
      const enterM = tgtEnterM - 24 - corridorTrack * 8

      axisPoints = [
        { m: srcExitM, c: srcPortC },
        { m: exitM, c: srcPortC },
        { m: exitM, c: laneC },
        { m: enterM, c: laneC },
        { m: enterM, c: tgtPortC },
        { m: tgtEnterM, c: tgtPortC },
      ]
      labelAxisPoint = {
        m: (exitM + enterM) / 2,
        c: laneC,
      }
    }

    const points = simplifyOrthogonalPoints(axisPoints.map(toGridPoint))
    const svgPath = buildRoundedOrthogonalPath(points)

    routed.push({
      ...edge,
      points,
      svgPath,
      labelPosition: toGridPoint(labelAxisPoint),
      endDirection: isLR ? 'right' : 'down',
    })
  }

  // Gentle anti-overlap pass for edge branch pills in case two labels land very close
  const placedLabels: GridPoint[] = []
  for (const edge of routed) {
    if (!edge.branch) continue
    let candidate = { ...edge.labelPosition }
    for (let attempt = 0; attempt < 4; attempt += 1) {
      const collides = placedLabels.some(
        (other) => Math.abs(other.x - candidate.x) < 108 && Math.abs(other.y - candidate.y) < 24,
      )
      if (!collides) break
      candidate = isLR
        ? { x: candidate.x, y: candidate.y + (attempt % 2 === 0 ? 22 : -22) }
        : { x: candidate.x + (attempt % 2 === 0 ? 54 : -54), y: candidate.y }
    }
    edge.labelPosition = candidate
    placedLabels.push(candidate)
  }

  return routed
}
