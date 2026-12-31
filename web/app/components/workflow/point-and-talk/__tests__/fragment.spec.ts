import type { FragmentOperation, FragmentResult } from '@dify/contracts/api/console/apps/types.gen'
import type { ToolWithProvider } from '../../types'
import { createEdge, createNode, createStartNode } from '../../__tests__/fixtures'
import { WORKFLOW_COMMON_NODES } from '../../constants/node'
import plugin from '../../nodes/trigger-plugin/default'
import schedule from '../../nodes/trigger-schedule/default'
import webhook from '../../nodes/trigger-webhook/default'
import { BlockEnum } from '../../types'
import { getNodeCatalogType } from '../../utils/node'
import { getIterationStartNode, getLoopStartNode } from '../../utils/node-start'
import {
  ApplyError,
  describeNodes,
  prepareAddedVariables,
  privateDraft,
  renderChanges,
  snapshotCanvas,
  stageFragment,
} from '../fragment'

const response = (...operations: FragmentOperation[]): FragmentResult => ({
  model: 'chat',
  provider: 'workspace',
  plan: { operations },
})
const context = {
  origin: { x: -30, y: 100 },
  defaults: {
    llm: { defaultValue: {} },
    tool: { defaultValue: {} },
    code: { defaultValue: {} },
    end: { defaultValue: {} },
    answer: { defaultValue: {} },
  },
  tools: [
    {
      name: 'tavily',
      id: 'plugin/tavily',
      type: 'builtin',
      tools: [
        {
          name: 'search',
          label: { en_US: 'Search' },
          parameters: [{ name: 'query', form: 'llm', type: 'string' }],
        },
      ],
    } as ToolWithProvider,
  ],
  validate: () => true,
}

const catalog = [...WORKFLOW_COMMON_NODES, schedule, webhook, plugin]
const editor = {
  ...context,
  defaults: {
    ...context.defaults,
    ...Object.fromEntries(catalog.map((item) => [item.metaData.type, item])),
  },
}

// spec: workflow-point-and-talk/edit-and-validate-a-private-draft
it('rejects stale server data and preserves unrelated collaborative changes', () => {
  const node = createNode({ id: 'reply', data: { type: BlockEnum.Answer, answer: 'original' } })
  const other = createNode({ id: 'other', data: { type: BlockEnum.Answer, answer: 'old' } })
  const baseline = { nodes: [node, other], edges: [] }
  const concurrent = createNode({
    id: 'other',
    data: { type: BlockEnum.Answer, answer: 'concurrent' },
  })
  const changes = {
    nodes: [{ id: 'reply', data: { type: 'answer', answer: 'generated' } }],
    links: [],
    unlinked: [],
    removed: [],
    placements: [],
  }
  const render = (reply: typeof node) =>
    renderChanges(
      { nodes: [reply, concurrent], edges: [] },
      baseline,
      changes,
      editor.origin,
      editor.defaults,
    )
  expect(render(node).nodes[1]).toBe(concurrent)
  const measured = {
    ...node,
    position: { x: 502, y: 83 },
    data: {
      ...node.data,
      selected: true,
      _dimmed: true,
      width: 425,
      height: 180,
      _connectedSourceHandleIds: [],
    },
  }
  expect(render(measured).nodes[0]).toMatchObject({
    position: measured.position,
    data: { answer: 'generated', selected: true, _dimmed: true, width: 425, height: 180 },
  })
  expect(() =>
    renderChanges(
      { nodes: [measured, other], edges: [] },
      baseline,
      { ...changes, placements: [{ id: 'reply', dx: 20 }] },
      editor.origin,
      editor.defaults,
    ),
  ).toThrow('reply (position)')
  expect(() => render({ ...node, data: { ...node.data, title: 'modified' } })).toThrow(
    'Canvas node changed',
  )
  expect(node.data).toMatchObject({ answer: 'original' })
})

// spec: workflow-point-and-talk/stream-edits-before-completion
it('aligns siblings on separate link frames without moving existing or explicitly placed nodes', () => {
  const state = { ...editor, aliases: new Map<string, string>(), autoPlaced: new Set<string>() }
  const existing = createNode({ id: 'old', position: context.origin, width: 240, height: 80 })
  let graph = stageFragment(
    { nodes: [existing], edges: [] },
    response({ kind: 'llm', id: 'a' }),
    state,
  )
  for (const id of ['b', 'c', 'd']) {
    graph = stageFragment(graph, response({ kind: 'llm', id }), state)
    if (id === 'd')
      graph = stageFragment(graph, response({ kind: 'move', id, dx: 900, dy: 400 }), state)
    graph = stageFragment(graph, response({ kind: 'link', id: 'a', target: id }), state)
  }
  const [old, a, b, c, d] = graph.nodes.map((n) => n.position)
  expect(old).toEqual(context.origin)
  expect(a).toEqual({ x: 270, y: 100 })
  expect(b).toEqual({ x: 570, y: 100 })
  expect(c?.x).toBe(b?.x)
  expect(c?.y).toBeGreaterThan(200)
  expect(d).toEqual({ x: 870, y: 500 })
})

// spec: workflow-point-and-talk/choose-a-workspace-model
it('uses the workspace default unless a resolved model was selected for this node', () => {
  const model = {
    provider: 'vendor/chat/chat',
    name: 'workspace-pro',
    mode: 'chat',
    completion_params: { temperature: 0.3 },
  }
  const graph = stageFragment(
    { nodes: [], edges: [] },
    response(
      { kind: 'llm', id: 'default', prompt: 'Summarize' },
      { kind: 'llm', id: 'specific', config: { model }, prompt: 'Translate' },
      { kind: 'node', node_type: 'llm', id: 'native', config: { model } },
    ),
    editor,
  )
  expect(graph.nodes[0]?.data).toMatchObject({ model: { provider: 'workspace', name: 'chat' } })
  expect(graph.nodes[1]?.data).toMatchObject({ model })
  expect(graph.nodes[2]?.data).toMatchObject({ model })
})

// spec: workflow-point-and-talk/edit-a-large-canvas-locally
it('keeps local nodes, distant dependencies and the iteration entry without trimming the actual draft', () => {
  const parent = createNode({
    id: 'it',
    position: { x: 500, y: 0 },
    width: 600,
    height: 300,
    data: {
      type: BlockEnum.Iteration,
      start_node_id: 'entry',
      iterator_selector: ['rank', 'top'],
      output_selector: ['child', 'text'],
    },
  })
  const entry = createNode({
    id: 'entry',
    type: 'custom-iteration-start',
    parentId: 'it',
    data: { type: BlockEnum.IterationStart },
  })
  const child = createNode({
    id: 'child',
    parentId: 'it',
    position: { x: 110, y: 100 },
    data: { variables: [{ value_selector: ['source', 'text'] }] },
  })
  const distant = ['source', 'rank', 'merge', 'omitted'].map((id, i) =>
    createNode({ id, position: { x: 100000 + i * 300, y: 0 } }),
  )
  const local = Array.from({ length: 170 }, (_, i) =>
    createNode({ id: `n${i}`, position: { x: 1200 + i * 300, y: 0 } }),
  )
  const nodes = [...distant, ...local, parent, entry, child]
  const edges = [
    createEdge({ source: 'rank', target: 'it' }),
    createEdge({ source: 'entry', target: 'child' }),
    createEdge({ source: 'it', target: 'merge' }),
    createEdge({ source: 'merge', target: 'omitted' }),
  ]
  const graph = { nodes, edges }
  const snapshot = snapshotCanvas(graph, { x: 620, y: 110 })
  const ids = snapshot.nodes.map((n) => n.id)
  expect(ids).toHaveLength(150)
  expect(ids.slice(0, 3)).toEqual(['child', 'it', 'n0'])
  expect(ids).toEqual(expect.arrayContaining(['source', 'rank', 'entry', 'merge']))
  expect(ids).not.toContain('omitted')
  expect(snapshot.links).toHaveLength(3)
  expect(snapshot.links.every((e) => ids.includes(e.source) && ids.includes(e.target))).toBe(true)
  const next = stageFragment(
    graph,
    response({ kind: 'update', id: 'child', node_type: 'code', title: 'Extract' }),
    editor,
  )
  expect(next.nodes).toHaveLength(nodes.length)
  expect(next.nodes.find((n) => n.id === 'child')?.data.title).toBe('Extract')
  expect(next.nodes.find((n) => n.id === 'omitted')).toEqual(distant[3])
  expect(next.edges).toEqual(edges)
})

// spec: workflow-point-and-talk/edit-a-large-canvas-locally
it('keeps the selected fallback and its last link ahead of dense unrelated wiring', () => {
  const nodes = Array.from({ length: 180 }, (_, i) =>
    createNode({ id: `n${i}`, position: { x: i * 300, y: 0 }, selected: i === 179 }),
  )
  const edges = Array.from({ length: 510 }, (_, i) =>
    createEdge({ source: `n${i % 30}`, target: `n${30 + Math.floor(i / 30)}` }),
  )
  edges.push(createEdge({ source: 'n178', target: 'n179', sourceHandle: 'branch' }))
  const snapshot = snapshotCanvas({ nodes, edges }, { x: -1, y: 0 })
  expect(snapshot.focused_id).toBe('n179')
  expect(snapshot.nodes[0]?.id).toBe('n0')
  expect(snapshot.links).toHaveLength(500)
  expect(snapshot.links[0]).toEqual({ source: 'n178', target: 'n179', handle: 'branch' })
  expect(edges[0]?.source).toBe('n0')
})

// spec: workflow-point-and-talk/resolve-nearby-references
it('ranks visible bounds by Euclidean distance without focusing a near miss or leaking settings', () => {
  const far = createNode({ id: 'far', position: { x: 106, y: 100 } })
  const near = createNode({
    id: 'near',
    position: { x: -103, y: 46 },
    width: 200,
    height: 50,
    data: { code: 'private' },
  })
  const hidden = createNode({ id: 'hidden', hidden: true, position: { x: 100, y: 100 } })
  const graph = { nodes: [far, hidden, near], edges: [] }
  const snapshot = snapshotCanvas(graph, { x: 100, y: 100 })
  expect(snapshot.nodes).toMatchObject([
    { id: 'near', distance: 5 },
    { id: 'far', distance: 6 },
    { id: 'hidden' },
  ])
  expect(snapshot.nodes[2]).not.toHaveProperty('distance')
  expect(snapshot.focused_id).toBeUndefined()
  expect(JSON.stringify(snapshot)).not.toContain('private')
  expect(graph.nodes[0]).toBe(far)
})

// spec: workflow-point-and-talk/resolve-nearby-references
it('ranks a targeted child before its container using canvas coordinates', () => {
  const parent = createNode({
    id: 'parent',
    position: { x: 500, y: -100 },
    width: 600,
    height: 300,
    data: { type: BlockEnum.Iteration },
  })
  const child = createNode({ id: 'child', parentId: 'parent', position: { x: 110, y: 100 } })
  const snapshot = snapshotCanvas({ nodes: [child, parent], edges: [] }, { x: 620, y: 10 })
  expect(snapshot.nodes).toMatchObject([
    { id: 'child', distance: 0 },
    { id: 'parent', distance: 0 },
  ])
  expect(snapshot.focused_id).toBe('child')
})

// spec: workflow-point-and-talk/edit-the-full-node-catalog
it.each(
  catalog
    .map((item) => item.metaData.type)
    .filter(
      (type) =>
        ![
          'loop-start',
          'iteration-start',
          'agent-loop-start',
          'loop-end',
          'agent-loop-end',
          'tool',
        ].includes(type),
    ),
)('uses editor defaults for %s and updates in place', (type) => {
  const graph = stageFragment(
    { nodes: [], edges: [] },
    response({ kind: 'node', node_type: type, id: 'n' }),
    editor,
  )
  const created = graph.nodes[0]!
  expect(getNodeCatalogType(created.data)).toBe(type)
  const updated = stageFragment(
    graph,
    response({ kind: 'update', node_type: type, id: created.id, title: 'Renamed' }),
    editor,
  )
  expect(updated.nodes[0]).toMatchObject({
    id: created.id,
    data: { ...created.data, title: 'Renamed' },
  })
  expect(created.data.title).not.toBe('Renamed')
})

// spec: workflow-point-and-talk/edit-the-full-node-catalog
it.each(['loop', 'iteration', 'agent-loop'])(
  'creates an entry and connected children inside %s',
  (type) => {
    const graph = stageFragment(
      { nodes: [], edges: [] },
      response(
        { kind: 'node', node_type: type, id: 'group' },
        {
          kind: 'node',
          node_type:
            type === 'loop'
              ? 'loop-end'
              : type === 'agent-loop'
                ? 'agent-loop-end'
                : 'template-transform',
        id: 'child',
        parent: 'group',
      },
      { kind: 'link', id: 'group.start', target: 'child' },
    ),
    editor,
  )
  const [container, entry, child] = graph.nodes
  expect(container?.data).toMatchObject({
    start_node_id: entry?.id,
    _children: [{ nodeId: entry?.id }, { nodeId: child?.id }],
  })
  expect(child?.parentId).toBe(container?.id)
  expect(graph.edges[0]).toMatchObject({ source: entry?.id, target: child?.id })
})

// spec: workflow-point-and-talk/repair-a-container-entry-link
it.each([BlockEnum.Iteration, BlockEnum.Loop])(
  'repairs an existing %s entry link atomically',
  (type) => {
    const id = '9149549a-8147-4abf-ba95-aac89430632e'
    const entry = type === BlockEnum.Loop ? getLoopStartNode(id) : getIterationStartNode(id)
    const parent = createNode({ id, data: { type, start_node_id: entry.id } })
    const target = createNode({
      id: 'd4ad0b12-6397-4452-b12c-96c993e1e4de',
      data: { type: BlockEnum.Code, code: 'def main(): return {}', variables: [] },
    })
    const graph = { nodes: [target, parent, entry], edges: [] }
    const link = { kind: 'link', id: entry.id, target: target.id }
    const state = { ...editor, originalNodes: graph.nodes }
    expect(() => stageFragment(graph, response(link), state)).toThrow(`parent=${id}`)
    const repair = response({ ...link, parent: id })
    const moved = { ...target, position: { x: 500, y: 200 } }
    expect(() =>
      stageFragment({ nodes: [moved, parent, entry], edges: [] }, repair, state),
    ).toThrow('Target changed during generation')
    const result = stageFragment(graph, repair, state)
    expect(result.nodes.map((node) => node.id)).toEqual([id, entry.id, target.id])
    expect(result.nodes[0]?.data._children?.map((child) => child.nodeId)).toEqual([
      entry.id,
      target.id,
    ])
    const nested =
      type === BlockEnum.Loop
        ? { isInLoop: true, loop_id: id }
        : { isInIteration: true, iteration_id: id }
    expect(result.nodes[2]).toMatchObject({
      parentId: id,
      data: { ...nested, code: 'def main(): return {}' },
    })
    expect(result.edges).toMatchObject([{ source: entry.id, target: target.id, data: nested }])
    expect(() => stageFragment(graph, repair, { ...state, validate: () => false })).toThrow(
      'Editor rejected',
    )
    expect(target.parentId).toBeUndefined()
    expect(graph.edges).toEqual([])
  },
)

// spec: workflow-point-and-talk/consult-workflow-guides-and-inspect-the-snapshot
// spec: workflow-point-and-talk/apply-dependent-edits-together
it('rewrites only the specified consumer and validates the new path before moving a step', () => {
  const parent = createNode({
    id: 'loop',
    data: { type: BlockEnum.Loop, start_node_id: 'loopstart' },
  })
  const tool = createNode({ id: 'search', data: { type: BlockEnum.Tool, tool_parameters: {} } })
  const source = createNode({
    id: 'other',
    data: { type: BlockEnum.Code, variables: [], outputs: { answer: { type: 'string' } } },
  })
  const consumer = createNode({
    id: 'reply',
    data: { type: BlockEnum.Answer, answer: 'Private text {{#search.text#}}' },
  })
  const graph = {
    nodes: [parent, getLoopStartNode(parent.id), tool, source, consumer],
    edges: [createEdge({ source: 'search', target: 'reply' })],
  }
  const snapshot = snapshotCanvas(graph, { x: 2000, y: 2000 })
  expect(snapshot.nodes.find((n) => n.id === 'reply')?.references).toEqual([['search', 'text']])
  expect(JSON.stringify(snapshot)).not.toContain('Private text')
  const replace = {
    kind: 'replace_variable_reference',
    id: 'reply',
    config: { old: ['search', 'text'], new: ['other', 'answer'] },
  }
  const move = { kind: 'move_to_container', id: 'search', parent: 'loop' }
  const unlink = { kind: 'unlink', id: 'search', target: 'reply' }
  expect(() => stageFragment(graph, response(move), editor)).toThrow('Cannot nest')
  expect(() => stageFragment(graph, response(unlink, move, replace), editor)).toThrow('unavailable')
  expect(() =>
    stageFragment(
      graph,
      response({ ...replace, config: { ...replace.config, old: ['search', 'json'] } }),
      editor,
    ),
  ).toThrow('missing')
  const result = stageFragment(
    graph,
    response(unlink, move, replace, { kind: 'link', id: 'other', target: 'reply' }),
    editor,
  )
  expect(result.nodes.find((n) => n.id === 'search')?.parentId).toBe('loop')
  expect(result.nodes.find((n) => n.id === 'reply')?.data).toMatchObject({
    answer: 'Private text {{#other.answer#}}',
  })
  expect(consumer.data).toMatchObject({ answer: 'Private text {{#search.text#}}' })
  expect(tool.parentId).toBeUndefined()
  expect(graph.edges[0]?.source).toBe('search')
})

// spec: workflow-point-and-talk/repair-a-branch-inside-a-loop
it('repairs a true branch and its collected output together without changing other prompt text', () => {
  const parentId = '9149549a-8147-4abf-ba95-aac89430632e'
  const entry = getLoopStartNode(parentId)
  const parent = createNode({
    id: parentId,
    data: {
      type: BlockEnum.Loop,
      start_node_id: entry.id,
      loop_variables: [{ label: 'reports', var_type: 'array[string]' }],
    },
  })
  const branch = createNode({
    id: 'c3e7bbb2-43b5-4d7e-91f0-f93973e28297',
    parentId,
    data: {
      type: BlockEnum.IfElse,
      isInLoop: true,
      _targetBranches: [
        { id: 'true', name: 'IF' },
        { id: 'false', name: 'ELSE' },
      ],
    },
  })
  const tool = createNode({
    id: 'd4ad0b12-6397-4452-b12c-96c993e1e4de',
    data: { type: BlockEnum.Tool, tool_parameters: {} },
  })
  const assign = createNode({
    id: 'assign',
    parentId,
    data: {
      type: BlockEnum.Assigner,
      version: '2',
      items: [
        {
          input_type: 'variable',
          operation: 'append',
          value: [tool.id, 'text'],
          variable_selector: [parentId, 'reports'],
        },
      ],
    },
  })
  const text = `Summarize {{#${tool.id}.text#}}.`
  const llm = createNode({
    id: 'summary',
    data: { type: BlockEnum.LLM, model: { mode: 'chat' }, prompt_template: [{ text }] },
  })
  const graph = {
    nodes: [parent, entry, branch, tool, assign, llm],
    edges: [createEdge({ source: parentId, target: llm.id })],
  }
  const link = { kind: 'link', id: branch.id, handle: 'true', target: tool.id, parent: parentId }
  const snapshot = snapshotCanvas(graph, { x: 1500, y: 1500 })
  expect(snapshot.nodes.find((n) => n.id === assign.id)?.references).toEqual([
    [tool.id, 'text'],
    [parentId, 'reports'],
  ])
  const alternative = createNode({
    id: 'alternative',
    parentId,
    data: { type: BlockEnum.Tool, tool_parameters: {} },
  })
  const rewritten = stageFragment(
    {
      ...graph,
      nodes: [...graph.nodes, alternative],
      edges: [...graph.edges, createEdge({ source: alternative.id, target: assign.id })],
    },
    response({
      kind: 'replace_variable_reference',
      id: assign.id,
      config: { old: [tool.id, 'text'], new: [alternative.id, 'text'] },
    }),
    editor,
  )
  expect(rewritten.nodes.find((n) => n.id === assign.id)?.data).toMatchObject({
    items: [
      {
        value: [alternative.id, 'text'],
        variable_selector: [parentId, 'reports'],
        operation: 'append',
      },
    ],
  })
  const inbound = { ...link, config: { collect_via: assign.id } }
  const repair = response(inbound, { kind: 'link', id: tool.id, target: assign.id })
  const state = { ...editor, originalNodes: graph.nodes }
  expect(() => stageFragment(graph, response(link), state)).toThrow('collect_via=assign')
  expect(() => stageFragment(graph, response(inbound), state)).toThrow('Also link')
  expect(() =>
    stageFragment(graph, repair, { ...state, validate: (c) => c.source !== tool.id }),
  ).toThrow('Editor rejected')
  expect(() =>
    stageFragment({ ...graph, nodes: [...graph.nodes, { ...assign, id: 'other' }] }, repair, state),
  ).toThrow('No unique')
  const result = stageFragment(graph, repair, state)
  expect(result.nodes.find((n) => n.id === tool.id)?.parentId).toBe(parentId)
  expect(result.nodes.find((n) => n.id === llm.id)?.data).toMatchObject({
    prompt_template: [{ text: `Summarize {{#${parentId}.reports#}}.` }],
  })
  expect(result.edges.slice(1)).toMatchObject([
    { source: branch.id, sourceHandle: 'true', target: tool.id },
    { source: tool.id, target: assign.id },
  ])
  expect(llm.data).toMatchObject({ prompt_template: [{ text }] })
  expect(tool.parentId).toBeUndefined()
})

// spec: workflow-point-and-talk/repair-a-container-entry-link
it('places a newly streamed step in its entry scope and rejects unsafe placement', () => {
  const state = { ...editor, aliases: new Map<string, string>(), autoPlaced: new Set<string>() }
  const graph = stageFragment(
    { nodes: [], edges: [] },
    response({ kind: 'node', id: 'it', node_type: 'iteration' }, { kind: 'llm', id: 'step' }),
    state,
  )
  const [parent, entry, target] = graph.nodes
  const link = { kind: 'link', id: 'it.start', target: 'step' }
  const repair = response({ ...link, parent: 'it' })
  const outside = createNode({
    id: 'outside',
    data: { type: BlockEnum.End, outputs: [{ value_selector: [target!.id, 'text'] }] },
  })
  expect(() =>
    stageFragment({ ...graph, nodes: [...graph.nodes, outside] }, repair, state),
  ).toThrow('referenced by outside')
  expect(() =>
    stageFragment(
      { ...graph, edges: [createEdge({ source: target!.id, target: parent!.id })] },
      repair,
      state,
    ),
  ).toThrow('Cannot nest')
  expect(() => stageFragment(graph, response({ ...link, target: 'it' }), state)).toThrow(
    'Cannot nest',
  )
  const other = { ...target!, parentId: 'other' }
  expect(() => stageFragment({ ...graph, nodes: [parent!, entry!, other] }, repair, state)).toThrow(
    'Link crosses container boundary',
  )
  const result = stageFragment(graph, response(link), state)
  expect(result.nodes[2]?.parentId).toBe(parent!.id)
  expect(result.edges).toMatchObject([{ source: entry!.id, target: target!.id }])
})

// spec: workflow-point-and-talk/insert-a-guard-on-an-existing-path
it.each(['question-classifier', 'if-else'])(
  'replaces the bypass with a %s guard and preserves the normal chain',
  (node_type) => {
    const start = createStartNode({ id: '123', data: { variables: [{ variable: 'query' }] } })
    const polish = createNode({
      id: '456',
      data: { type: BlockEnum.LLM, prompt_template: [{ text: '{{#123.query#}}' }] },
    })
    const original = {
      nodes: [start, polish],
      edges: [createEdge({ source: '123', target: '456', sourceHandle: 'source' })],
    }
    const classifier = node_type === 'question-classifier'
    const config = classifier
      ? {
          query_variable_selector: ['123', 'query'],
          classes: [
            { id: 'blocked', name: 'malicious' },
            { id: 'allowed', name: 'safe' },
          ],
        }
      : {
          cases: [
            {
              case_id: 'true',
              logical_operator: 'and',
              conditions: [
                {
                  id: 'c',
                  varType: 'string',
                  variable_selector: ['123', 'query'],
                  comparison_operator: 'contains',
                  value: 'blocked',
                },
              ],
            },
          ],
        }
    const ops: FragmentOperation[] = [
      { kind: 'unlink', id: '123', target: '456' },
      { kind: 'node', node_type, id: 'guard', config },
      { kind: 'fail', id: 'stop', prompt: 'Rejected' },
      { kind: 'link', id: '123', target: 'guard' },
      { kind: 'link', id: 'guard', handle: classifier ? 'blocked' : 'true', target: 'stop' },
      { kind: 'link', id: 'guard', handle: classifier ? 'allowed' : 'false', target: '456' },
    ]
    const graph = stageFragment(original, response(...ops), editor)
    const [, normal, guard, stop] = graph.nodes
    expect(graph.edges).toMatchObject([
      { source: '123', target: guard?.id },
      { source: guard?.id, target: stop?.id, sourceHandle: classifier ? 'blocked' : 'true' },
      { source: guard?.id, target: '456', sourceHandle: classifier ? 'allowed' : 'false' },
    ])
    expect(normal?.data).toMatchObject({ prompt_template: [{ text: '{{#123.query#}}' }] })
    expect(stop?.data).toMatchObject({ code: 'def main():\n    raise ValueError("Rejected")' })
    expect(() => stageFragment({ ...original, edges: [] }, response(...ops), editor)).toThrow()
    expect(() => stageFragment(original, response(...ops.slice(1)), editor)).toThrow()
    expect(() =>
      stageFragment(
        original,
        response(...ops, { kind: 'link', id: 'guard', target: '456', handle: 'bad' }),
        editor,
      ),
    ).toThrow()
    expect(original.edges).toHaveLength(1)
  },
)

// spec: workflow-point-and-talk/edit-the-full-node-catalog
it('binds a native selector to an alias and changes only the requested HTTP setting', () => {
  const graph = stageFragment(
    { nodes: [], edges: [] },
    response(
      {
        kind: 'node',
        node_type: 'http-request',
        id: 'fetch',
        config: { method: 'GET', url: 'https://example.org' },
      },
      {
        kind: 'node',
        node_type: 'template-transform',
        id: 'format',
        config: {
          variables: [{ variable: 'body', value_selector: ['fetch', 'body'] }],
          template: '{{ body }}',
        },
      },
      { kind: 'link', id: 'fetch', target: 'format' },
    ),
    editor,
  )
  const id = graph.nodes[0]!.id
  expect(graph.nodes[1]?.data).toMatchObject({
    variables: [{ variable: 'body', value_selector: [id, 'body'] }],
  })
  const updated = stageFragment(
    graph,
    response({ kind: 'update', node_type: 'http-request', id, config: { method: 'POST' } }),
    editor,
  )
  expect(updated.nodes[0]?.data).toMatchObject({ method: 'POST', url: 'https://example.org' })
  expect(graph.nodes[0]?.data).toMatchObject({ method: 'GET' })
  expect(() =>
    stageFragment(graph, response({ kind: 'node', node_type: 'http-request', id: 'disabled' }), {
      ...editor,
      available: [BlockEnum.LLM],
    }),
  ).toThrow()
})

// spec: workflow-point-and-talk/edit-a-targeted-node-in-place
it('targets a targeted duplicate title and preserves sibling settings, position and wiring', () => {
  const other = createNode({
    id: 'other',
    selected: true,
    data: { title: 'LLM', type: BlockEnum.LLM },
  })
  const touched = createNode({
    id: 'target',
    position: { x: 400, y: 100 },
    width: 240,
    height: 120,
    data: {
      title: 'LLM',
      type: BlockEnum.LLM,
      model: {
        name: 'chat',
        provider: 'workspace',
        completion_params: { temperature: 0.8, top_p: 0.9 },
      },
      prompt_template: [{ role: 'system', text: 'Before' }],
      headers: 'secret',
    },
  })
  const graph = {
    nodes: [other, touched],
    edges: [createEdge({ source: 'other', target: 'target' })],
  }
  const snapshot = snapshotCanvas(graph, { x: 435, y: 130 })
  expect(snapshot).toMatchObject({
    focused_id: 'target',
    focused_settings: { prompt_template: [{ text: 'Before' }] },
  })
  expect(JSON.stringify(snapshot)).not.toContain('secret')
  expect(snapshotCanvas(graph, { x: -100, y: 100 }).focused_id).toBe('other')
  const edit = response({
    kind: 'update',
    id: 'target',
    node_type: 'llm',
    config: {
      model: { completion_params: { temperature: 0.2 } },
      prompt_template: [{ role: 'system', text: 'After' }],
    },
  })
  const result = stageFragment(graph, edit, { ...editor, originalNodes: graph.nodes })
  expect(result.nodes).toHaveLength(2)
  expect(result.nodes[1]).toMatchObject({
    id: 'target',
    position: touched.position,
    data: {
      model: {
        name: 'chat',
        provider: 'workspace',
        completion_params: { temperature: 0.2, top_p: 0.9 },
      },
      prompt_template: [{ text: 'After' }],
    },
  })
  expect(result.edges).toEqual(graph.edges)
  expect(() =>
    stageFragment(graph, edit, {
      ...editor,
      originalNodes: [{ ...touched, data: { ...touched.data, title: 'Changed' } }],
    }),
  ).toThrow()
})

// spec: workflow-point-and-talk/edit-the-full-node-catalog
it('replaces sample and stale code outputs only when a schema is supplied', () => {
  const defaults = {
    ...editor.defaults,
    code: { defaultValue: { title: 'Code', outputs: { result: { type: 'string' } } } },
  }
  const outputs = { content: { type: 'string', children: null } }
  const graph = stageFragment(
    { nodes: [], edges: [] },
    response({ kind: 'node', node_type: 'code', id: 'extract', config: { outputs } }),
    { ...editor, defaults },
  )
  expect(graph.nodes[0]?.data).toHaveProperty('outputs', outputs)
  const update = { kind: 'update', node_type: 'code', id: graph.nodes[0]!.id }
  const renamed = stageFragment(graph, response({ ...update, title: 'Extract' }), editor)
  expect(renamed.nodes[0]?.data).toHaveProperty('outputs', outputs)
  const replacement = { text: { type: 'string' } }
  const changed = stageFragment(
    renamed,
    response({ ...update, config: { outputs: replacement } }),
    editor,
  )
  expect(changed.nodes[0]?.data).toHaveProperty('outputs', replacement)
})

// spec: workflow-point-and-talk/map-results-inside-an-iteration
it('maps the current top-three item inside the container and merges the collected strings outside', () => {
  const rank = createNode({
    id: '123',
    data: { type: BlockEnum.Code, outputs: { top3: { type: 'array[object]' } } },
  })
  const end = createNode({ id: '456', data: { type: BlockEnum.End } })
  const graph = {
    nodes: [rank, end],
    edges: [createEdge({ source: '123', target: '456', sourceHandle: 'source' })],
  }
  const ops: FragmentOperation[] = [
    { kind: 'unlink', id: '123', target: '456' },
    {
      kind: 'node',
      node_type: 'iteration',
      id: 'it',
      config: { iterator_selector: ['123', 'top3'], output_selector: ['map', 'content'] },
    },
    {
      kind: 'code',
      id: 'map',
      parent: 'it',
      dx: 210,
      dy: 130,
      inputs: [
        { name: 'item', source: 'it', output: 'item' },
        { name: 'index', source: 'it', output: 'index' },
      ],
      fields: [{ name: 'content', type: 'string' }],
      code: 'def main(item,index):\n    return {"content":item.get("content","")}',
    },
    { kind: 'link', id: 'it.start', target: 'map' },
    { kind: 'link', id: '123', target: 'it' },
    {
      kind: 'code',
      id: 'merge',
      inputs: [{ name: 'contents', source: 'it', output: 'output' }],
      fields: [{ name: 'markdown', type: 'string' }],
      code: 'def main(contents):\n    return {"markdown":"\\\\n\\\\n".join(contents)}',
    },
    { kind: 'link', id: 'it', target: 'merge' },
    { kind: 'link', id: 'merge', target: '456' },
    {
      kind: 'update',
      node_type: 'end',
      id: '456',
      config: { outputs: [{ variable: 'markdown', value_selector: ['merge', 'markdown'] }] },
    },
  ]
  const result = stageFragment(graph, response(...ops), editor)
  const [, out, it, entry, map, merge] = result.nodes
  expect(it?.data).toMatchObject({
    iterator_input_type: 'array[object]',
    output_type: 'array[string]',
    output_selector: [map?.id, 'content'],
  })
  expect(map).toMatchObject({
    parentId: it?.id,
    position: { x: 210, y: 130 },
    data: {
      variables: [{ value_selector: [it?.id, 'item'] }, { value_selector: [it?.id, 'index'] }],
    },
  })
  expect(result.edges[0]).toMatchObject({
    source: entry?.id,
    target: map?.id,
    data: { iteration_id: it?.id },
  })
  expect(merge!.position.x).toBeGreaterThan(it!.position.x + it!.data.width!)
  expect(merge?.data).toMatchObject({ variables: [{ value_selector: [it?.id, 'output'] }] })
  expect(out?.data).toMatchObject({ outputs: [{ value_selector: [merge?.id, 'markdown'] }] })
  const extra = stageFragment(
    result,
    response({ kind: 'node', node_type: 'template-transform', id: 'another', parent: it!.id }),
    { ...editor, origin: { x: it!.position.x + 340, y: it!.position.y + 215 } },
  )
  expect(extra.nodes.at(-1)?.position).toEqual({ x: 340, y: 215 })
  expect(extra.nodes[2]?.data.width).toBeGreaterThan(it!.data.width!)
  expect(() =>
    stageFragment(
      result,
      response({
        kind: 'llm',
        id: 'outside',
        inputs: [{ name: 'item', source: it!.id, output: 'item' }],
      }),
      editor,
    ),
  ).toThrow()
})

// spec: workflow-point-and-talk/remove-a-branch-and-reconnect-its-surviving-path
it('deletes only the review branch and reconnects start, including cleanup of an already disconnected branch', () => {
  const nodes = [
    createStartNode({ id: 'start', data: { variables: [] } }),
    createNode({ id: 'review', data: { type: BlockEnum.QuestionClassifier } }),
    createNode({ id: 'denial', data: { type: BlockEnum.TemplateTransform } }),
    createNode({ id: 'reject', data: { type: BlockEnum.End } }),
    createNode({
      id: 'polish',
      data: {
        type: BlockEnum.LLM,
        model: { mode: 'chat' },
        prompt_template: [{ text: '{{#start.query#}}' }],
      },
    }),
    createNode({ id: 'separate', data: { type: BlockEnum.End, outputs: [] } }),
  ]
  const edges = [
    createEdge({ source: 'start', target: 'review' }),
    createEdge({ source: 'review', target: 'denial', sourceHandle: 'blocked' }),
    createEdge({ source: 'review', target: 'polish', sourceHandle: 'allowed' }),
    createEdge({ source: 'denial', target: 'reject' }),
  ]
  const deletes = ['reject', 'denial', 'review'].map((id) => ({ kind: 'delete', id }))
  const graph = stageFragment(
    { nodes, edges },
    response(...deletes, { kind: 'link', id: 'start', target: 'polish' }),
    editor,
  )
  expect(graph.nodes.map((n) => n.id)).toEqual(['start', 'polish', 'separate'])
  expect(graph.edges).toMatchObject([{ source: 'start', target: 'polish' }])
  expect(graph.nodes[0]?.data._connectedSourceHandleIds).toEqual(['source'])
  expect(
    stageFragment({ nodes, edges: graph.edges }, response(...deletes), editor).nodes.map(
      (n) => n.id,
    ),
  ).toEqual(['start', 'polish', 'separate'])
  expect(() =>
    stageFragment({ nodes, edges }, response(...deletes), { ...editor, originalEdges: [] }),
  ).toThrow()
  expect(() =>
    stageFragment({ nodes, edges }, response({ kind: 'delete', id: 'start' }), editor),
  ).toThrow()
  const dependent = createNode({
    id: 'dependent',
    data: {
      type: BlockEnum.End,
      outputs: [{ variable: 'text', value_selector: ['denial', 'output'] }],
    },
  })
  expect(() =>
    stageFragment({ nodes: [...nodes, dependent], edges }, response(...deletes), editor),
  ).toThrow()
  expect(nodes).toHaveLength(6)
  expect(edges).toHaveLength(4)
})

// spec: workflow-point-and-talk/remove-a-branch-and-reconnect-its-surviving-path
it('deletes container children with their parent and distinguishes disconnecting from deleting', () => {
  const graph = stageFragment(
    { nodes: [], edges: [] },
    response(
      { kind: 'node', node_type: 'iteration', id: 'it' },
      { kind: 'node', node_type: 'template-transform', id: 'map', parent: 'it' },
      { kind: 'link', id: 'it.start', target: 'map' },
    ),
    editor,
  )
  const [it, entry, map] = graph.nodes
  expect(
    stageFragment(graph, response({ kind: 'unlink', id: entry!.id, target: map!.id }), editor)
      .nodes,
  ).toHaveLength(3)
  expect(stageFragment(graph, response({ kind: 'delete', id: it!.id }), editor)).toEqual({
    nodes: [],
    edges: [],
  })
  expect(
    stageFragment(graph, response({ kind: 'delete', id: map!.id }), editor).nodes[0]?.data
      ._children,
  ).toMatchObject([{ nodeId: entry!.id }])
})

// spec: workflow-point-and-talk/install-a-missing-integration
it('creates a missing tool with its declared defaults and bound input before installation', () => {
  const plan = response({
    kind: 'tool',
    id: 't',
    provider: 'vendor/tavily/tavily',
    tool: 'search',
    inputs: [{ name: 'query', value: 'test' }],
  })
  plan.plan.dependencies = [
    {
      provider: 'vendor/tavily/tavily',
      plugin_id: 'vendor/tavily',
      identifier: 'vendor/tavily:1@digest',
      tools: [
        {
          name: 'search',
          parameters: [
            { name: 'query', type: 'string', form: 'llm' },
            { name: 'max_results', type: 'number', form: 'form', default: 5 },
          ],
        },
      ],
    },
  ]
  const result = stageFragment({ nodes: [], edges: [] }, plan, { ...context, tools: [] })
  expect(result.nodes[0]?.data).toMatchObject({
    plugin_unique_identifier: 'vendor/tavily:1@digest',
    provider_id: 'vendor/tavily/tavily',
    tool_name: 'search',
    tool_parameters: { query: { type: 'mixed', value: 'test' } },
    tool_configurations: { max_results: { type: 'constant', value: 5 } },
  })
})

// spec: workflow-point-and-talk/search-with-a-structured-planning-result
it('binds a loop search to a declared planning field regardless of creation order', () => {
  const build = (output: string, connected = true) =>
    stageFragment(
      { nodes: [], edges: [] },
      response(
        { kind: 'node', node_type: 'loop', id: 'research_loop' },
        {
          kind: 'tool',
          id: 'search',
          parent: 'research_loop',
          provider: 'tavily',
          tool: 'search',
          inputs: [{ name: 'query', source: 'plan', output }],
        },
        {
          kind: 'llm',
          id: 'plan',
          parent: 'research_loop',
          fields: [{ name: 'query', type: 'string' }],
        },
        { kind: 'link', id: 'research_loop', handle: 'start', target: 'plan' },
        ...(connected ? [{ kind: 'link', id: 'plan', target: 'search' }] : []),
      ),
      editor,
    )
  const graph = build('structured_output.query')
  const plan = graph.nodes.find((n) => n.data.type === BlockEnum.LLM)!
  expect(graph.nodes.find((n) => n.data.type === BlockEnum.Tool)?.data).toMatchObject({
    tool_parameters: { query: { value: `{{#${plan.id}.structured_output.query#}}` } },
  })
  expect(() => build('structured_output.missing')).toThrow('Unknown structured output')
  expect(() => build('structured_output.query', false)).toThrow('Missing upstream path')
  expect(() => build('structured_output.__proto__')).toThrow('Unknown structured output')
})

// spec: workflow-point-and-talk/configure-an-explicit-processing-chain
it('turns a placeholder into an input and wires refinement, search, ranking and output', () => {
  const placeholder = createNode({ id: 'start', data: { type: BlockEnum.StartPlaceholder } })
  const code = `from collections import Counter
from math import log2
def main(rows):
    def entropy(row):
        text = row.get("content", "")
        return -sum(p * log2(p) for p in (n / len(text) for n in Counter(text).values()))
    return {"top": sorted(rows, key=entropy, reverse=True)[:3]}`
  const result = stageFragment(
    { nodes: [placeholder], edges: [] },
    response(
      { kind: 'input', id: 'start', fields: [{ name: 'query', type: 'string' }] },
      {
        kind: 'llm',
        id: 'rewrite',
        inputs: [{ name: 'message', source: 'start', output: 'query' }],
      },
      {
        kind: 'tool',
        id: 'search',
        provider: 'tavily',
        tool: 'search',
        inputs: [{ name: 'query', source: 'rewrite' }],
      },
      {
        kind: 'code',
        id: 'rank',
        code,
        inputs: [{ name: 'rows', source: 'search', output: 'json' }],
        fields: [{ name: 'top', type: 'array[object]' }],
      },
      { kind: 'end', id: 'out', inputs: [{ name: 'results', source: 'rank', output: 'top' }] },
      { kind: 'link', id: 'start', target: 'rewrite' },
      { kind: 'link', id: 'rewrite', target: 'search' },
      { kind: 'link', id: 'search', target: 'rank' },
      { kind: 'link', id: 'rank', target: 'out' },
    ),
    context,
  )
  const [start, rewrite, search, rank, end] = result.nodes
  expect(placeholder.data.type).toBe(BlockEnum.StartPlaceholder)
  expect(start).toMatchObject({
    id: 'start',
    data: { type: 'start', variables: [{ variable: 'query', required: true }] },
  })
  expect(rewrite?.data).toMatchObject({ prompt_template: [{ text: 'message: {{#start.query#}}' }] })
  expect(search?.data).toMatchObject({
    tool_parameters: { query: { value: `{{#${rewrite?.id}.text#}}` } },
  })
  expect(rank?.data).toMatchObject({
    code,
    code_language: 'python3',
    variables: [{ variable: 'rows', value_selector: [search?.id, 'json'] }],
    outputs: { top: { type: 'array[object]', children: null } },
  })
  expect(end?.data).toMatchObject({
    outputs: [{ variable: 'results', value_selector: [rank?.id, 'top'] }],
  })
  expect(result.edges).toHaveLength(4)
})

// spec: workflow-point-and-talk/resolve-a-missing-link-alias-at-completion
// spec: workflow-point-and-talk/bind-variables-inside-a-prompt
it('completes a pending link with an explicit alias and resolves inline bindings in place', () => {
  const start = createStartNode({ id: 's', data: { variables: [{ variable: 'query' }] } })
  const answer = createNode({ id: '1797676429369', data: { type: BlockEnum.Answer, answer: '' } })
  const graph = { nodes: [start, answer], edges: [] }
  const link = { kind: 'link', id: 'l1', target: answer.id }
  expect(() => stageFragment(graph, response(link), editor)).toThrow('Unknown node or alias: l1')
  const bound = stageFragment(
    graph,
    response(link, { kind: 'bind_alias', id: 'l1', target: 's' }),
    editor,
  )
  expect(bound.edges[0]?.source).toBe('s')
  expect(() =>
    stageFragment(graph, response({ kind: 'bind_alias', id: 's', target: answer.id }), editor),
  ).toThrow('Alias must be fresh')
  const result = stageFragment(
    graph,
    response(
      link,
      {
        kind: 'llm',
        id: 'l1',
        prompt: 'Q: {{#s.query#}} / {{message}}',
        inputs: [{ name: 'message', source: 's', output: 'query' }],
      },
      { kind: 'link', id: 's', target: 'l1' },
    ),
    editor,
  )
  expect(result.nodes[2]?.data).toMatchObject({
    prompt_template: [{ text: 'Q: {{#s.query#}} / {{#s.query#}}' }],
  })
  expect(() =>
    stageFragment(graph, response({ kind: 'llm', id: 'plan', prompt: '{{#s.query#}}' }), editor),
  ).toThrow('Missing upstream path')
})

// spec: workflow-point-and-talk/repair-a-container-entry-link
it.each(['loop', 'iteration'])(
  'resolves %s start handles and protects automatic entries',
  (node_type) => {
    const graph = stageFragment(
      { nodes: [], edges: [] },
      response(
        { kind: 'node', id: 'it', node_type },
        { kind: 'llm', id: 'search', parent: 'it' },
        { kind: 'link', id: 'it', handle: 'start', target: 'search' },
      ),
      editor,
    )
    const [parent, entry, child] = graph.nodes
    expect(graph.edges[0]).toMatchObject({
      source: entry!.id,
      sourceHandle: 'source',
      target: child!.id,
    })
    const remove = { kind: 'delete', id: entry!.id }
    expect(() => stageFragment(graph, response(remove), editor)).toThrow('Cannot delete entry node')
    expect(
      stageFragment(graph, response(remove, { kind: 'delete', id: parent!.id }), editor).nodes,
    ).toEqual([])
  },
)

// spec: workflow-point-and-talk/bind-the-current-chat-message
it('only allows sys.query in Chatflow', () => {
  const plan = response({
    kind: 'llm',
    id: 'a',
    inputs: [{ name: 'message', source: 'sys', output: 'query' }],
  })
  const graph = { nodes: [], edges: [] }
  expect(() => stageFragment(graph, plan, context)).toThrow()
  const result = stageFragment(graph, plan, { ...context, isChatflow: true })
  expect(result.nodes[0]?.data).toMatchObject({
    prompt_template: [{ text: 'message: {{#sys.query#}}' }],
  })
})

// spec: workflow-point-and-talk/add-a-fragment
it('anchors Tavily and binds the actual start and tool IDs into a structured LLM', () => {
  const start = createStartNode({
    id: '1',
    data: { variables: [{ variable: 'question', default: 'private' }] },
  })
  expect(describeNodes([start])).toEqual([
    { id: '1', title: 'Start', type: 'start', position: { x: 0, y: 0 }, outputs: ['question'] },
  ])
  const graph = stageFragment(
    { nodes: [start], edges: [] },
    response(
      {
        kind: 'tool',
        id: 's',
        provider: 'tavily',
        tool: 'search',
        inputs: [{ name: 'query', source: '1', output: 'question' }],
      },
      {
        kind: 'llm',
        id: 'l',
        inputs: [{ name: 'results', source: 's' }],
        fields: [{ name: 'summary', type: 'string' }],
      },
      { kind: 'link', id: '1', target: 's' },
      { kind: 'link', id: 's', target: 'l' },
    ),
    context,
  )
  const [, search, llm] = graph.nodes
  expect(search).toMatchObject({
    position: context.origin,
    data: {
      provider_id: 'plugin/tavily',
      tool_parameters: { query: { type: 'mixed', value: '{{#1.question#}}' } },
    },
  })
  expect(llm?.data).toMatchObject({
    model: { name: 'chat', provider: 'workspace' },
    prompt_template: [{ text: `results: {{#${search?.id}.text#}}` }],
    structured_output_enabled: true,
    structured_output: {
      schema: { required: ['summary'], properties: { summary: { type: 'string' } } },
    },
  })
  expect(graph.edges[1]).toMatchObject({ source: search?.id, target: llm?.id })
  expect(search?.id).not.toBe(llm?.id)
})

// spec: workflow-point-and-talk/edit-existing-nodes
it('moves relative to a node and connects without changing the input graph', () => {
  const nodes = [createNode({ id: 'a' }), createNode({ id: 'b' })]
  const result = stageFragment(
    { nodes, edges: [] },
    response(
      { kind: 'move', id: 'a' },
      { kind: 'move', id: 'b', target: 'a', dx: 400 },
      { kind: 'link', id: 'a', target: 'b' },
    ),
    context,
  )
  expect(result.nodes[1]).toMatchObject({ id: 'b', position: { x: 370, y: 100 } })
  expect(result.edges[0]).toMatchObject({ source: 'a', target: 'b' })
  expect(nodes[0]?.position).toEqual({ x: 0, y: 0 })
})

// spec: workflow-point-and-talk/reject-invalid-edits
it('validates against staged edges and rejects the entire plan on failure', () => {
  const graph = { nodes: [createNode({ id: 'a' }), createNode({ id: 'b' })], edges: [] }
  const move = { kind: 'move', id: 'a' }
  expect(() =>
    stageFragment(
      graph,
      response(
        move,
        { kind: 'link', id: 'a', target: 'b' },
        { kind: 'link', id: 'b', target: 'a' },
      ),
      {
        ...context,
        validate: (_, staged) => staged.edges.length === 0,
      },
    ),
  ).toThrow()
  for (const invalid of [
    { kind: 'link', id: 'a', target: 'missing' },
    { kind: 'tool', id: 'x', provider: 'unknown', tool: 'search' },
    { kind: 'llm', id: 'x', prompt: '{{#env.secret#}}' },
    { kind: 'llm', id: 'x', inputs: [{ name: 'x', source: 'a' }] },
  ])
    expect(() => stageFragment(graph, response(move, invalid), context)).toThrow()
  expect(graph.edges).toEqual([])
  expect(graph.nodes[0]?.position).toEqual({ x: 0, y: 0 })
})

// spec: workflow-point-and-talk/add-loop-conversation-and-environment-variables
it('omits secret values from draft/snapshot metadata and validates added variables', () => {
  const graph = { nodes: [createNode({ id: 'a' })], edges: [] }
  const environmentVariables = [
    {
      id: 'env-1',
      name: 'API_KEY',
      value_type: 'secret' as const,
      value: 'super-secret-value',
      description: '',
    },
    {
      id: 'env-2',
      name: 'HOST',
      value_type: 'string' as const,
      value: 'https://example.com',
      description: '',
    },
  ]
  const conversationVariables = [
    {
      id: 'conv-1',
      name: 'summary',
      value_type: 'string' as const,
      value: 'initial',
      description: '',
    },
  ]

  const draft = privateDraft(graph, context.defaults, {
    environmentVariables,
    conversationVariables,
  })
  const snapshot = snapshotCanvas(
    graph,
    { x: 0, y: 0 },
    {
      environmentVariables,
      conversationVariables,
    },
  )
  expect(JSON.stringify(draft)).not.toContain('super-secret-value')
  expect(JSON.stringify(snapshot)).not.toContain('super-secret-value')
  expect(draft.environment_variables).toEqual([
    { id: 'env-1', name: 'API_KEY', value_type: 'secret' },
    { id: 'env-2', name: 'HOST', value_type: 'string' },
  ])
  expect(snapshot.environment_variables).toEqual([
    { name: 'API_KEY', value_type: 'secret' },
    { name: 'HOST', value_type: 'string' },
  ])
  expect(snapshot.conversation_variables).toEqual([{ name: 'summary', value_type: 'string' }])

  const prepared = prepareAddedVariables(
    {
      environment_variables: [
        {
          id: 'env-3',
          name: 'RETRIES',
          value_type: 'number',
          value: 3,
          description: 'Retry count',
        },
      ],
      conversation_variables: [
        { id: 'conv-2', name: 'tags', value_type: 'array[string]', value: [], description: '' },
      ],
    },
    { environmentVariables, conversationVariables, isChatflow: true },
  )
  expect(prepared.addedEnvironmentVariables).toEqual([
    { id: 'env-3', name: 'RETRIES', value_type: 'number', value: 3, description: 'Retry count' },
  ])
  expect(prepared.addedConversationVariables).toEqual([
    { id: 'conv-2', name: 'tags', value_type: 'array[string]', value: [], description: '' },
  ])

  expect(() =>
    prepareAddedVariables(
      { environment_variables: [{ name: 'NEW_SECRET', value_type: 'secret', value: 'x' }] },
      { environmentVariables, conversationVariables, isChatflow: true },
    ),
  ).toThrow(ApplyError)
  expect(() =>
    prepareAddedVariables(
      { environment_variables: [{ name: 'API_KEY', value_type: 'string', value: 'x' }] },
      { environmentVariables, conversationVariables, isChatflow: true },
    ),
  ).toThrow(ApplyError)
  expect(() =>
    prepareAddedVariables(
      { conversation_variables: [{ name: 'topic', value_type: 'string', value: '' }] },
      { environmentVariables, conversationVariables, isChatflow: false },
    ),
  ).toThrow(ApplyError)
})

// spec: workflow-point-and-talk/edit-and-validate-a-private-draft
it('sends outputs declared by the workspace catalog for existing tool nodes', () => {
  const node = createNode({
    id: 'search',
    data: {
      type: BlockEnum.Tool,
      provider_id: 'plugin/tavily',
      provider_type: 'builtin',
      tool_name: 'search',
    },
  })
  const [provider] = context.tools
  const tools = [
    {
      ...provider!,
      tools: [{ ...provider!.tools[0]!, output_schema: { properties: { answer: {} } } }],
    },
  ]
  const draft = privateDraft({ nodes: [node], edges: [] }, context.defaults, undefined, tools)
  expect(draft.nodes[0]?.outputs).toEqual(['text', 'json', 'answer'])
})

it('renders server-authored agent-loop containers with start, inner llm, intent-executor, and agent-loop-end', () => {
  const start = createStartNode()
  const baseline = { nodes: [start], edges: [] }
  const changes = {
    nodes: [
      {
        id: 'al-1',
        parent: '',
        data: {
          type: 'agent-loop',
          title: 'Research Agent',
          start_node_id: 'al-1start',
          max_steps: 12,
          system_prompt: 'Use sandbox tools.',
          sandbox: { enabled: true, mode: 'ephemeral' },
        },
      },
      {
        id: 'al-1start',
        parent: 'al-1',
        data: { type: 'agent-loop-start', title: '', container_id: 'al-1' },
      },
      {
        id: 'al-llm',
        parent: 'al-1',
        data: {
          type: 'llm',
          title: 'Agent LLM',
          use_loop_context: true,
          use_loop_tools: true,
        },
      },
      {
        id: 'al-exec',
        parent: 'al-1',
        data: { type: 'intent-executor', title: 'Execute Tools', execution_mode: 'execute' },
      },
      {
        id: 'al-end',
        parent: 'al-1',
        data: { type: 'agent-loop-end', title: 'Exit Agent Loop' },
      },
    ],
    links: [
      { source: start.id, target: 'al-1', handle: 'source' },
      { source: 'al-1start', target: 'al-llm', handle: 'source' },
      { source: 'al-llm', target: 'al-exec', handle: 'source' },
      { source: 'al-exec', target: 'al-end', handle: 'source' },
    ],
    unlinked: [],
    removed: [],
    placements: [],
  }

  const next = renderChanges(baseline, baseline, changes, { x: 400, y: 120 }, editor.defaults)
  const container = next.nodes.find((n) => n.id === 'al-1')
  const entry = next.nodes.find((n) => n.id === 'al-1start')
  const llm = next.nodes.find((n) => n.id === 'al-llm')

  expect(container).toBeDefined()
  expect((container!.data as { start_node_id?: string }).start_node_id).toBe('al-1start')
  expect(container!.data._children?.map((c) => c.nodeId)).toEqual([
    'al-1start',
    'al-llm',
    'al-exec',
    'al-end',
  ])
  expect(entry?.parentId).toBe('al-1')
  expect(llm?.data.isInLoop).toBe(true)
  expect(llm?.data.loop_id).toBe('al-1')
  expect((llm?.data as { container_id?: string }).container_id).toBe('al-1')

  const described = describeNodes(next.nodes)
  expect(described.find((n) => n.id === 'al-1')?.outputs).toContain('text')
  expect(described.find((n) => n.id === 'al-llm')?.outputs).toContain('tool_calls_summary')
  expect(described.find((n) => n.id === 'al-exec')?.outputs).toContain('tool_results')
})
