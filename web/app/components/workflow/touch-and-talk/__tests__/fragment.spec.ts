import type { FragmentOperation, FragmentResult } from '@dify/contracts/api/console/apps/types.gen'
import type { ToolWithProvider } from '../../types'
import { createEdge, createNode, createStartNode } from '../../__tests__/fixtures'
import { WORKFLOW_COMMON_NODES } from '../../constants/node'
import plugin from '../../nodes/trigger-plugin/default'
import schedule from '../../nodes/trigger-schedule/default'
import webhook from '../../nodes/trigger-webhook/default'
import { BlockEnum } from '../../types'
import { getNodeCatalogType } from '../../utils/node'
import { describeNodes, snapshotCanvas, stageFragment } from '../fragment'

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

// spec: workflow-touch-and-talk/stream-edits-before-completion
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

// spec: workflow-touch-and-talk/choose-a-workspace-model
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

// spec: workflow-touch-and-talk/edit-a-large-canvas-locally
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

// spec: workflow-touch-and-talk/edit-a-large-canvas-locally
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

// spec: workflow-touch-and-talk/resolve-nearby-references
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

// spec: workflow-touch-and-talk/resolve-nearby-references
it('ranks a touched child before its container using canvas coordinates', () => {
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

// spec: workflow-touch-and-talk/edit-the-full-node-catalog
it.each(
  catalog
    .map((item) => item.metaData.type)
    .filter((type) => !['loop-start', 'iteration-start', 'loop-end', 'tool'].includes(type)),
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

// spec: workflow-touch-and-talk/edit-the-full-node-catalog
it.each(['loop', 'iteration'])('creates an entry and connected children inside %s', (type) => {
  const graph = stageFragment(
    { nodes: [], edges: [] },
    response(
      { kind: 'node', node_type: type, id: 'group' },
      {
        kind: 'node',
        node_type: type === 'loop' ? 'loop-end' : 'template-transform',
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

// spec: workflow-touch-and-talk/insert-a-guard-on-an-existing-path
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

// spec: workflow-touch-and-talk/edit-the-full-node-catalog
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

// spec: workflow-touch-and-talk/edit-a-touched-node-in-place
it('targets a touched duplicate title and preserves sibling settings, position and wiring', () => {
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

// spec: workflow-touch-and-talk/edit-the-full-node-catalog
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

// spec: workflow-touch-and-talk/map-results-inside-an-iteration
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

// spec: workflow-touch-and-talk/remove-a-branch-and-reconnect-its-surviving-path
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

// spec: workflow-touch-and-talk/remove-a-branch-and-reconnect-its-surviving-path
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

// spec: workflow-touch-and-talk/install-a-missing-integration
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

// spec: workflow-touch-and-talk/configure-an-explicit-processing-chain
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

// spec: workflow-touch-and-talk/bind-the-current-chat-message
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

// spec: workflow-touch-and-talk/add-a-fragment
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

// spec: workflow-touch-and-talk/edit-existing-nodes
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

// spec: workflow-touch-and-talk/reject-invalid-edits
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
