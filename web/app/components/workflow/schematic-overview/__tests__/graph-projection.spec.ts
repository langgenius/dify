import type { Edge, Node } from '../../types'
import { CUSTOM_NOTE_NODE } from '../../note-node/constants'
import { BlockEnum } from '../../types'
import { getSchematicCopy } from '../copy'
import { buildScopeBreadcrumbs, projectWorkflowScope } from '../graph-projection'

const copy = getSchematicCopy('en-US')
const resolveTitle = (type: BlockEnum) => type.toUpperCase()

function createGraphFixture(): { nodes: Node[]; edges: Edge[] } {
  const nodes: Node[] = [
    {
      id: 'start',
      type: 'custom',
      position: { x: 0, y: 0 },
      data: { type: BlockEnum.Start, title: 'Start', desc: 'Entry description' },
    },
    {
      id: 'iter-1',
      type: 'custom',
      position: { x: 300, y: 0 },
      data: { type: BlockEnum.Iteration, title: 'Batch Process', desc: '' },
    },
    {
      id: 'iter-start',
      type: 'custom-iteration-start',
      parentId: 'iter-1',
      position: { x: 20, y: 40 },
      data: {
        type: BlockEnum.IterationStart,
        title: 'Start',
        desc: '',
        isInIteration: true,
        iteration_id: 'iter-1',
      },
    },
    {
      id: 'iter-llm',
      type: 'custom',
      parentId: 'iter-1',
      position: { x: 180, y: 40 },
      data: {
        type: BlockEnum.LLM,
        title: 'Summarize Chunk',
        desc: '',
        isInIteration: true,
        iteration_id: 'iter-1',
      },
    },
    {
      id: 'end',
      type: 'custom',
      position: { x: 700, y: 0 },
      data: { type: BlockEnum.End, title: 'End', desc: '' },
    },
    {
      id: 'note-1',
      type: CUSTOM_NOTE_NODE,
      position: { x: 100, y: 200 },
      data: { type: BlockEnum.Start, title: 'Sticky Note', desc: '' },
    },
    {
      id: 'temp-1',
      type: 'custom',
      position: { x: 200, y: 200 },
      data: { type: BlockEnum.Code, title: 'Temp', desc: '', _isTempNode: true },
    },
  ] as Node[]

  const edges: Edge[] = [
    {
      id: 'e-1',
      source: 'start',
      target: 'iter-1',
      data: { sourceType: BlockEnum.Start, targetType: BlockEnum.Iteration },
    },
    {
      id: 'e-2',
      source: 'iter-1',
      target: 'end',
      data: { sourceType: BlockEnum.Iteration, targetType: BlockEnum.End },
    },
    {
      id: 'e-inner-1',
      source: 'iter-start',
      target: 'iter-llm',
      data: {
        sourceType: BlockEnum.IterationStart,
        targetType: BlockEnum.LLM,
        isInIteration: true,
        iteration_id: 'iter-1',
      },
    },
  ] as Edge[]

  return { nodes, edges }
}

describe('projectWorkflowScope', () => {
  it('filters notes and transient nodes and separates root nodes from container children', () => {
    const { nodes, edges } = createGraphFixture()
    const rootScope = projectWorkflowScope(nodes, edges, null, copy, resolveTitle)

    expect(rootScope.hiddenNoteCount).toBe(1)
    expect(rootScope.containerCount).toBe(1)
    expect(rootScope.nodes.map((n) => n.id)).toEqual(['start', 'iter-1', 'end'])
    expect(rootScope.edges.map((e) => e.id)).toEqual(['e-1', 'e-2'])

    const container = rootScope.nodes.find((n) => n.id === 'iter-1')
    expect(container?.isContainer).toBe(true)
    expect(container?.containerSummary).toEqual({
      childCount: 1,
      edgeCount: 1,
      previewItems: [{ id: 'iter-llm', title: 'Summarize Chunk', type: BlockEnum.LLM }],
    })
  })

  it('projects a container scope with its internal nodes, edges, and breadcrumbs', () => {
    const { nodes, edges } = createGraphFixture()
    const innerScope = projectWorkflowScope(nodes, edges, 'iter-1', copy, resolveTitle)

    expect(innerScope.scopeId).toBe('iter-1')
    expect(innerScope.scopeTitle).toBe('Batch Process')
    expect(innerScope.nodes.map((n) => n.id)).toEqual(['iter-start', 'iter-llm'])
    expect(innerScope.edges.map((e) => e.id)).toEqual(['e-inner-1'])

    const breadcrumbs = buildScopeBreadcrumbs(nodes, 'iter-1', copy, resolveTitle)
    expect(breadcrumbs).toEqual([
      { id: null, title: 'Main Flow' },
      { id: 'iter-1', title: 'Batch Process', type: BlockEnum.Iteration },
    ])
  })
})
