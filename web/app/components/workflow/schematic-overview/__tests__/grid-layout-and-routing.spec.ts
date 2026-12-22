import type { CommonNodeType } from '../../types'
import type {
  GridPoint,
  SchematicNode,
  SchematicPositionedNode,
  SchematicScopeGraph,
} from '../types'
import { BlockEnum } from '../../types'
import { computeSchematicLayout, SCHEMATIC_NODE_HEIGHT, SCHEMATIC_NODE_WIDTH } from '../grid-layout'
import { buildRoundedOrthogonalPath } from '../orthogonal-router'
import { computeConnectedPath } from '../path-highlight'

function makeSchematicNode(id: string, type: BlockEnum = BlockEnum.LLM, y = 0): SchematicNode {
  return {
    id,
    title: id,
    type,
    rawData: { type, title: id, desc: '' } as CommonNodeType,
    originalPosition: { x: 0, y },
    isContainer: type === BlockEnum.Iteration || type === BlockEnum.Loop,
    isSelectedOnCanvas: false,
  }
}

function segmentIntersectsBox(a: GridPoint, b: GridPoint, node: SchematicPositionedNode): boolean {
  // Ignore slight touch at node entry/exit boundary by shrinking the interior box
  const left = node.x + 2
  const right = node.x + node.width - 2
  const top = node.y + 2
  const bottom = node.y + node.height - 2

  const isVertical = Math.abs(a.x - b.x) < 0.5
  const isHorizontal = Math.abs(a.y - b.y) < 0.5

  if (isVertical) {
    const minY = Math.min(a.y, b.y)
    const maxY = Math.max(a.y, b.y)
    return a.x > left && a.x < right && maxY > top && minY < bottom
  }
  if (isHorizontal) {
    const minX = Math.min(a.x, b.x)
    const maxX = Math.max(a.x, b.x)
    return a.y > top && a.y < bottom && maxX > left && minX < right
  }
  return false
}

describe('computeSchematicLayout and orthogonal routing', () => {
  it('places every node with uniform size snapped cleanly to integer grid cells', () => {
    const graph: SchematicScopeGraph = {
      scopeId: null,
      scopeTitle: null,
      scopeType: null,
      hiddenNoteCount: 0,
      containerCount: 0,
      nodes: [
        makeSchematicNode('start', BlockEnum.Start, 0),
        makeSchematicNode('if-1', BlockEnum.IfElse, 0),
        makeSchematicNode('branch-if', BlockEnum.LLM, 200),
        makeSchematicNode('branch-elif', BlockEnum.Code, 0),
        makeSchematicNode('branch-else', BlockEnum.Answer, 100),
        makeSchematicNode('end', BlockEnum.End, 50),
      ],
      edges: [
        { id: 'e1', source: 'start', target: 'if-1' },
        {
          id: 'e2',
          source: 'if-1',
          target: 'branch-if',
          branch: {
            badge: 'IF',
            shortLabel: 'x > 1',
            details: ['IF: x > 1'],
            kind: 'condition',
            order: 0,
          },
        },
        {
          id: 'e3',
          source: 'if-1',
          target: 'branch-elif',
          branch: {
            badge: 'ELIF',
            shortLabel: 'x = 1',
            details: ['ELIF: x = 1'],
            kind: 'condition',
            order: 1,
          },
        },
        {
          id: 'e4',
          source: 'if-1',
          target: 'branch-else',
          branch: { badge: 'ELSE', shortLabel: 'ELSE', details: ['ELSE'], kind: 'else', order: 2 },
        },
        { id: 'e5', source: 'branch-if', target: 'end' },
        { id: 'e6', source: 'branch-elif', target: 'end' },
        { id: 'e7', source: 'branch-else', target: 'end' },
      ],
    }

    const result = computeSchematicLayout(graph, 'LR')
    const { metrics } = result

    // Every node shares exact uniform dimensions and snaps to exact grid cell coordinates
    const occupiedCells = new Set<string>()
    for (const node of result.nodes) {
      expect(node.width).toBe(SCHEMATIC_NODE_WIDTH)
      expect(node.height).toBe(SCHEMATIC_NODE_HEIGHT)
      expect(Number.isInteger(node.col)).toBe(true)
      expect(Number.isInteger(node.row)).toBe(true)
      expect(node.x).toBe(metrics.paddingX + node.col * metrics.cellWidth)
      expect(node.y).toBe(metrics.paddingY + node.row * metrics.cellHeight)

      const cellKey = `${node.col}:${node.row}`
      expect(occupiedCells.has(cellKey)).toBe(false)
      occupiedCells.add(cellKey)
    }

    // Branch targets preserve IF -> ELIF -> ELSE top-to-bottom row ordering
    const byId = new Map(result.nodes.map((n) => [n.id, n]))
    expect(byId.get('branch-if')!.row).toBeLessThan(byId.get('branch-elif')!.row)
    expect(byId.get('branch-elif')!.row).toBeLessThan(byId.get('branch-else')!.row)
    expect(byId.get('start')!.col).toBe(0)
    expect(byId.get('if-1')!.col).toBe(1)
    expect(byId.get('end')!.col).toBe(3)
  })

  it('routes skip-column edges through corridors without intersecting intermediate nodes', () => {
    const graph: SchematicScopeGraph = {
      scopeId: null,
      scopeTitle: null,
      scopeType: null,
      hiddenNoteCount: 0,
      containerCount: 0,
      nodes: [
        makeSchematicNode('a', BlockEnum.Start),
        makeSchematicNode('b', BlockEnum.LLM),
        makeSchematicNode('c', BlockEnum.Code),
        makeSchematicNode('d', BlockEnum.End),
      ],
      edges: [
        { id: 'e-ab', source: 'a', target: 'b' },
        { id: 'e-bc', source: 'b', target: 'c' },
        { id: 'e-cd', source: 'c', target: 'd' },
        { id: 'e-skip', source: 'a', target: 'd' },
      ],
    }

    const result = computeSchematicLayout(graph, 'LR')
    const skipEdge = result.edges.find((e) => e.id === 'e-skip')
    expect(skipEdge).toBeDefined()

    // Verify all segments are strictly orthogonal and none cut through intermediate nodes b or c
    const intermediates = result.nodes.filter((n) => n.id === 'b' || n.id === 'c')
    const pts = skipEdge!.points
    expect(pts.length).toBeGreaterThanOrEqual(4)
    for (let i = 0; i < pts.length - 1; i += 1) {
      const p1 = pts[i]!
      const p2 = pts[i + 1]!
      const isOrthogonal = Math.abs(p1.x - p2.x) < 0.5 || Math.abs(p1.y - p2.y) < 0.5
      expect(isOrthogonal).toBe(true)
      for (const obstacle of intermediates) {
        expect(segmentIntersectsBox(p1, p2, obstacle)).toBe(false)
      }
    }
    expect(skipEdge!.svgPath).toContain(' A ')
  })

  it('supports vertical TB orientation, disconnected nodes, and cycles gracefully', () => {
    const graph: SchematicScopeGraph = {
      scopeId: null,
      scopeTitle: null,
      scopeType: null,
      hiddenNoteCount: 0,
      containerCount: 0,
      nodes: [
        makeSchematicNode('n1', BlockEnum.Start),
        makeSchematicNode('n2', BlockEnum.LLM),
        makeSchematicNode('orphan', BlockEnum.Tool),
      ],
      edges: [
        { id: 'e-fwd', source: 'n1', target: 'n2' },
        { id: 'e-back', source: 'n2', target: 'n1' },
      ],
    }

    const tbResult = computeSchematicLayout(graph, 'TB')
    const byId = new Map(tbResult.nodes.map((n) => [n.id, n]))
    expect(byId.get('n1')!.row).toBe(0)
    expect(byId.get('n2')!.row).toBe(1)
    expect(byId.get('orphan')!.isDisconnected).toBe(true)
    expect(tbResult.metrics.disconnectedRowStart).not.toBeNull()
    expect(tbResult.edges.find((e) => e.id === 'e-back')?.isBackEdge).toBe(true)
  })

  it('builds SVG paths with straight segments and rounded circular arc corners', () => {
    const path = buildRoundedOrthogonalPath(
      [
        { x: 0, y: 0 },
        { x: 100, y: 0 },
        { x: 100, y: 80 },
        { x: 200, y: 80 },
      ],
      12,
    )

    expect(path).toBe('M 0 0 L 88 0 A 12 12 0 0 1 100 12 L 100 68 A 12 12 0 0 0 112 80 L 200 80')
  })

  it('routes 1-to-N fan-out branches through one shared orthogonal bus with aligned pills and no port-spread jogs', () => {
    const graph: SchematicScopeGraph = {
      scopeId: null,
      scopeTitle: null,
      scopeType: null,
      hiddenNoteCount: 0,
      containerCount: 0,
      nodes: [
        makeSchematicNode('qc', BlockEnum.QuestionClassifier, 0),
        makeSchematicNode('kr-1', BlockEnum.KnowledgeRetrieval, 0),
        makeSchematicNode('kr-2', BlockEnum.KnowledgeRetrieval, 100),
        makeSchematicNode('ans', BlockEnum.Answer, 200),
      ],
      edges: [
        {
          id: 'e-c1',
          source: 'qc',
          target: 'kr-1',
          branch: {
            badge: 'C1',
            shortLabel: 'Class 1',
            details: ['C1'],
            kind: 'classifier',
            order: 0,
          },
        },
        {
          id: 'e-c2',
          source: 'qc',
          target: 'kr-2',
          branch: {
            badge: 'C2',
            shortLabel: 'Class 2',
            details: ['C2'],
            kind: 'classifier',
            order: 1,
          },
        },
        {
          id: 'e-c3',
          source: 'qc',
          target: 'ans',
          branch: {
            badge: 'C3',
            shortLabel: 'Class 3',
            details: ['C3'],
            kind: 'classifier',
            order: 2,
          },
        },
      ],
    }

    const result = computeSchematicLayout(graph, 'TB')
    const qc = result.nodes.find((n) => n.id === 'qc')!
    const qcCenterX = qc.x + qc.width / 2

    const e1 = result.edges.find((e) => e.id === 'e-c1')!
    const e2 = result.edges.find((e) => e.id === 'e-c2')!
    const e3 = result.edges.find((e) => e.id === 'e-c3')!

    // All branches exit cleanly from the exact center port
    expect(e1.points[0]!.x).toBe(qcCenterX)
    expect(e2.points[0]!.x).toBe(qcCenterX)
    expect(e3.points[0]!.x).toBe(qcCenterX)

    // Same-column branch goes strictly straight with only 2 points (no jog)
    expect(e1.points).toHaveLength(2)

    // Bent branches share the exact same horizontal bus y-coordinate
    expect(e2.points[1]!.y).toBe(e3.points[1]!.y)

    // All three sibling branch pills sit on the exact same horizontal alignment line
    expect(e1.labelPosition.y).toBe(e2.labelPosition.y)
    expect(e2.labelPosition.y).toBe(e3.labelPosition.y)
  })

  it('converges N-to-1 fan-in branches onto one shared target-side merge bus', () => {
    const graph: SchematicScopeGraph = {
      scopeId: null,
      scopeTitle: null,
      scopeType: null,
      hiddenNoteCount: 0,
      containerCount: 0,
      nodes: [
        makeSchematicNode('qc', BlockEnum.QuestionClassifier, 0),
        makeSchematicNode('kr-1', BlockEnum.KnowledgeRetrieval, 0),
        makeSchematicNode('kr-2', BlockEnum.KnowledgeRetrieval, 100),
        makeSchematicNode('ans', BlockEnum.Answer, 200),
        makeSchematicNode('end', BlockEnum.End, 100),
      ],
      edges: [
        {
          id: 'f1',
          source: 'qc',
          target: 'kr-1',
          branch: { shortLabel: 'C1', details: ['C1'], kind: 'classifier', order: 0 },
        },
        {
          id: 'f2',
          source: 'qc',
          target: 'kr-2',
          branch: { shortLabel: 'C2', details: ['C2'], kind: 'classifier', order: 1 },
        },
        {
          id: 'f3',
          source: 'qc',
          target: 'ans',
          branch: { shortLabel: 'C3', details: ['C3'], kind: 'classifier', order: 2 },
        },
        { id: 'm1', source: 'kr-1', target: 'end' },
        { id: 'm2', source: 'kr-2', target: 'end' },
        { id: 'm3', source: 'ans', target: 'end' },
      ],
    }

    const result = computeSchematicLayout(graph, 'TB')
    const endNode = result.nodes.find((n) => n.id === 'end')!
    const endCenterX = endNode.x + endNode.width / 2
    const m1 = result.edges.find((e) => e.id === 'm1')!
    const m2 = result.edges.find((e) => e.id === 'm2')!
    const m3 = result.edges.find((e) => e.id === 'm3')!

    // All incoming merge edges enter End at its exact center port
    expect(m1.points[m1.points.length - 1]!.x).toBe(endCenterX)
    expect(m2.points[m2.points.length - 1]!.x).toBe(endCenterX)
    expect(m3.points[m3.points.length - 1]!.x).toBe(endCenterX)

    // Bent outer branches share the exact same merge bus horizontal line
    expect(m1.points[1]!.y).toBe(m3.points[1]!.y)
  })

  it('computes connected upstream and downstream causal chains for hover highlighting', () => {
    const edges = [
      { id: 'e1', source: 'start', target: 'mid' },
      { id: 'e2', source: 'mid', target: 'end' },
      { id: 'e3', source: 'start', target: 'side' },
    ]

    const highlighted = computeConnectedPath('mid', edges)
    expect(Array.from(highlighted.nodeIds).sort()).toEqual(['end', 'mid', 'start'])
    expect(Array.from(highlighted.edgeIds).sort()).toEqual(['e1', 'e2'])
  })
})
