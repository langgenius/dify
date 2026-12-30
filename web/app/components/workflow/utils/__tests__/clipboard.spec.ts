// @vitest-environment node

import type { AvailableNodesMetaData } from '../../hooks-store/store'
import { createEdge, createNode } from '../../__tests__/fixtures'
import { CUSTOM_ITERATION_START_NODE } from '../../nodes/iteration-start/constants'
import { CUSTOM_NOTE_NODE } from '../../note-node/constants'
import { BlockEnum } from '../../types'
import {
  buildPastedWorkflowGraph,
  collectWorkflowClipboardData,
  parseWorkflowClipboardText,
  readWorkflowClipboard,
  stringifyWorkflowClipboardData,
  writeWorkflowClipboard,
} from '../clipboard'

const makeMetaDataMap = (): NonNullable<AvailableNodesMetaData['nodesMap']> =>
  ({
    [BlockEnum.Code]: {
      metaData: { type: BlockEnum.Code, isSingleton: false },
      defaultValue: {
        type: BlockEnum.Code,
        title: 'Code',
        desc: '',
        variables: [],
        code_language: 'python3',
        code: '',
        outputs: {},
      },
    },
    [BlockEnum.Iteration]: {
      metaData: { type: BlockEnum.Iteration, isSingleton: false },
      defaultValue: {
        type: BlockEnum.Iteration,
        title: 'Iteration',
        desc: '',
        iterator_selector: [],
        output_selector: [],
      },
    },
    [BlockEnum.Answer]: {
      metaData: { type: BlockEnum.Answer, isSingleton: true },
      defaultValue: {
        type: BlockEnum.Answer,
        title: 'Answer',
        desc: '',
        answer: '',
      },
    },
  }) as unknown as NonNullable<AvailableNodesMetaData['nodesMap']>

describe('workflow clipboard storage', () => {
  const currentVersion = '0.6.0'
  const readTextMock = vi.fn<() => Promise<string>>()
  const writeTextMock = vi.fn<(text: string) => Promise<void>>()

  const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
  beforeEach(() => {
    readTextMock.mockReset()
    writeTextMock.mockReset()
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        readText: readTextMock,
        writeText: writeTextMock,
      },
    })
  })

  afterEach(() => {
    if (originalClipboard) Object.defineProperty(navigator, 'clipboard', originalClipboard)
    else Reflect.deleteProperty(navigator, 'clipboard')
  })

  it('should return empty clipboard data when clipboard text is empty', async () => {
    readTextMock.mockResolvedValue('')

    await expect(readWorkflowClipboard(currentVersion)).resolves.toEqual({
      nodes: [],
      edges: [],
      isVersionMismatch: false,
    })
  })

  it('should write and read clipboard data', async () => {
    const nodes = [createNode({ id: 'node-1' })]
    const edges = [createEdge({ id: 'edge-1', source: 'node-1', target: 'node-2' })]

    await writeWorkflowClipboard({ nodes, edges }, currentVersion)
    expect(writeTextMock).toHaveBeenCalledTimes(1)
    const serialized = writeTextMock.mock.calls[0]![0]
    expect(serialized).toBe(stringifyWorkflowClipboardData({ nodes, edges }, currentVersion))
    expect(JSON.parse(serialized)).toEqual({
      kind: 'dify-workflow-clipboard',
      version: currentVersion,
      nodes,
      edges,
    })
    readTextMock.mockResolvedValue(serialized)
    await expect(readWorkflowClipboard(currentVersion)).resolves.toEqual({
      nodes,
      edges,
      sourceVersion: currentVersion,
      isVersionMismatch: false,
    })
  })

  it('should allow reading clipboard data with different version', async () => {
    const nodes = [createNode({ id: 'node-1' })]
    const edges = [createEdge({ id: 'edge-1', source: 'node-1', target: 'node-2' })]
    readTextMock.mockResolvedValue(
      JSON.stringify({
        kind: 'dify-workflow-clipboard',
        version: '0.5.0',
        nodes,
        edges,
      }),
    )

    await expect(readWorkflowClipboard(currentVersion)).resolves.toEqual({
      nodes,
      edges,
      sourceVersion: '0.5.0',
      isVersionMismatch: true,
    })
  })

  it('should return empty clipboard data for invalid JSON', () => {
    expect(parseWorkflowClipboardText('{invalid-json', currentVersion)).toEqual({
      nodes: [],
      edges: [],
      isVersionMismatch: false,
    })
  })

  it('should return empty clipboard data for invalid structure', () => {
    expect(
      parseWorkflowClipboardText(
        JSON.stringify({
          kind: 'unknown',
          version: 1,
          nodes: [],
          edges: [],
        }),
        currentVersion,
      ),
    ).toEqual({
      nodes: [],
      edges: [],
      isVersionMismatch: false,
    })
  })

  it('should return empty clipboard data when clipboard read fails', async () => {
    readTextMock.mockRejectedValue(new Error('clipboard denied'))

    await expect(readWorkflowClipboard(currentVersion)).resolves.toEqual({
      nodes: [],
      edges: [],
      isVersionMismatch: false,
    })
  })
})

describe('workflow clipboard pure data layer', () => {
  it('collects bundled nodes, nested container descendants, and internal edges while skipping non-copyable nodes', () => {
    const nodesMetaDataMap = makeMetaDataMap()
    const iteration = createNode({
      id: 'iter-1',
      data: { type: BlockEnum.Iteration, title: 'Iter', _isBundled: true },
    })
    const iterStart = createNode({
      id: 'iter-start',
      type: CUSTOM_ITERATION_START_NODE,
      parentId: 'iter-1',
      data: { type: BlockEnum.IterationStart, title: '' },
    })
    const iterChild = createNode({
      id: 'iter-child',
      parentId: 'iter-1',
      data: { type: BlockEnum.Code, title: 'Child', isInIteration: true, _isBundled: true },
    })
    const note = createNode({
      id: 'note-1',
      type: CUSTOM_NOTE_NODE,
      data: { type: BlockEnum.Code, title: 'Note', _isBundled: true },
    })
    const singleton = createNode({
      id: 'singleton-1',
      data: { type: BlockEnum.Answer, title: 'Answer', _isBundled: true },
    })
    const start = createNode({
      id: 'start-1',
      data: { type: BlockEnum.Start, title: 'Start', _isBundled: true },
    })
    const outside = createNode({
      id: 'outside',
      data: { type: BlockEnum.Code, title: 'Outside', selected: true },
    })
    const edges = [
      createEdge({ id: 'internal', source: 'iter-start', target: 'iter-child' }),
      createEdge({ id: 'external', source: 'iter-1', target: 'outside' }),
    ]

    const collected = collectWorkflowClipboardData({
      nodes: [iteration, iterStart, iterChild, note, singleton, start, outside],
      edges,
      nodesMetaDataMap,
    })

    expect(collected.nodes.map((node) => node.id)).toEqual([
      'iter-1',
      'note-1',
      'iter-start',
      'iter-child',
    ])
    expect(collected.edges.map((edge) => edge.id)).toEqual(['internal'])
  })

  it('builds pasted graph with deduplicated titles, offset positions, and rewired internal edges', () => {
    const nodesMetaDataMap = makeMetaDataMap()
    const sourceA = createNode({
      id: 'a',
      position: { x: 100, y: 200 },
      data: { type: BlockEnum.Code, title: 'Step', desc: '', variables: [], code: '' },
    })
    const sourceB = createNode({
      id: 'b',
      position: { x: 260, y: 240 },
      data: { type: BlockEnum.Code, title: 'Step', desc: '', variables: [], code: '' },
    })
    const sourceEdge = createEdge({ id: 'a-b', source: 'a', target: 'b' })

    const result = buildPastedWorkflowGraph({
      clipboardData: { nodes: [sourceA, sourceB], edges: [sourceEdge], isVersionMismatch: false },
      nodes: [sourceA],
      edges: [],
      targetPosition: { x: 400, y: 500 },
      nodesMetaDataMap,
      resourceKind: 'app',
      isChatflow: false,
    })

    expect(result.status).toBe('ready')
    if (result.status !== 'ready') return
    expect(result.hasCompatibilityWarning).toBe(false)
    expect(result.pastedNodes).toHaveLength(2)
    expect(result.pastedNodes.map((node) => node.data.title)).toEqual(['Step (1)', 'Step (2)'])
    expect(result.pastedNodes.map((node) => node.position)).toEqual([
      { x: 400, y: 500 },
      { x: 560, y: 540 },
    ])
    expect(result.pastedEdges).toEqual([
      expect.objectContaining({
        source: result.pastedNodes[0]!.id,
        target: result.pastedNodes[1]!.id,
      }),
    ])
  })

  it('prunes descendants of incompatible ancestors and flags compatibility warnings on version mismatch', () => {
    const nodesMetaDataMap = makeMetaDataMap()
    const incompatibleParent = createNode({
      id: 'bad-iter',
      data: {
        type: BlockEnum.Iteration,
        title: 'Bad Iter',
        // iterator_selector expects an array per defaultValue
        iterator_selector: 'not-an-array',
      },
    })
    const childOfBadParent = createNode({
      id: 'child-of-bad',
      parentId: 'bad-iter',
      data: { type: BlockEnum.Code, title: 'Orphaned child', variables: [] },
    })
    const validSibling = createNode({
      id: 'valid-code',
      data: { type: BlockEnum.Code, title: 'Valid code', variables: [] },
    })

    const result = buildPastedWorkflowGraph({
      clipboardData: {
        nodes: [incompatibleParent, childOfBadParent, validSibling],
        edges: [createEdge({ id: 'e1', source: 'bad-iter', target: 'valid-code' })],
        isVersionMismatch: true,
      },
      nodes: [],
      edges: [],
      targetPosition: { x: 0, y: 0 },
      nodesMetaDataMap,
      resourceKind: 'app',
      isChatflow: false,
    })

    expect(result.status).toBe('ready')
    if (result.status !== 'ready') return
    expect(result.hasCompatibilityWarning).toBe(true)
    expect(result.pastedNodes.map((node) => node.data.title)).toEqual(['Valid code'])
    expect(result.pastedEdges).toEqual([])
  })
})
