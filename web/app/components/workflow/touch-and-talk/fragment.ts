import type { FragmentOperation, FragmentResult } from '@dify/contracts/api/console/apps/types.gen'
import type { Connection, XYPosition } from 'reactflow'
import type { CodeNodeType } from '../nodes/code/types'
import type { HumanInputNodeType } from '../nodes/human-input/types'
import type { IterationNodeType } from '../nodes/iteration/types'
import type { LoopNodeType } from '../nodes/loop/types'
import type { StartNodeType } from '../nodes/start/types'
import type { Edge, Node, ToolWithProvider } from '../types'
import { isEqual, isPlainObject } from 'es-toolkit/predicate'
import { v4 as uuid } from 'uuid'
import {
  CUSTOM_EDGE,
  CUSTOM_NODE,
  ITERATION_PADDING,
  NESTED_ELEMENT_Z_INDEX,
  NODE_WIDTH,
  NODE_WIDTH_X_OFFSET,
  X_OFFSET,
} from '../constants'
import { getNodeUsedVars, toNodeOutputVars } from '../nodes/_base/components/variable/utils'
import { HUMAN_INPUT_TIMEOUT_HANDLE } from '../nodes/human-input/shared/constants'
import { BlockEnum, InputVarType, PromptRole, VarType } from '../types'
import {
  generateNewNode,
  getNodeCatalogType,
  getNodeCustomTypeByNodeDataType,
  getNodePersistedType,
} from '../utils/node'
import { initialNodes } from '../utils/workflow-init'

type Graph = { nodes: Node[]; edges: Edge[] }
type Context = {
  aliases?: Map<string, string>
  autoPlaced?: Set<string>
  originalNodes?: Node[]
  originalEdges?: Edge[]
  isChatflow?: boolean
  origin: XYPosition
  tools: ToolWithProvider[]
  defaults?: Partial<
    Record<
      BlockEnum,
      { defaultValue: Partial<Node['data']>; metaData?: { isUndeletable?: boolean } }
    >
  >
  available?: BlockEnum[]
  validate: (connection: Connection, graph: Graph) => boolean
}

function outputs(node: Node): string[] {
  if (node.data.type === BlockEnum.Start)
    return (node.data as StartNodeType).variables?.map((v) => v.variable) ?? []
  if (node.data.type === BlockEnum.Tool) return ['text', 'json']
  if (node.data.type === BlockEnum.Code)
    return Object.keys((node.data as CodeNodeType).outputs ?? {})
  if (node.data.type === BlockEnum.LLM)
    return 'structured_output_enabled' in node.data && node.data.structured_output_enabled
      ? ['text', 'structured_output']
      : ['text']
  return (
    toNodeOutputVars([node], false, undefined, [], [], [], {})
      .find((v) => v.nodeId === node.id)
      ?.vars.map((v) => v.variable) ?? []
  )
}

function branches(node: Node) {
  if (node.data.type === BlockEnum.HumanInput)
    return [
      ...((node.data as HumanInputNodeType).user_actions ?? []).map((a) => a.id),
      HUMAN_INPUT_TIMEOUT_HANDLE,
    ]
  return node.data._targetBranches?.map((b) => b.id) ?? []
}

const isCanvasNode = (n: Node) => n.type === CUSTOM_NODE || !!n.parentId

export function describeNodes(nodes: Node[]) {
  return nodes.filter(isCanvasNode).map((n) => ({
    id: n.id,
    title: n.data.title,
    type: getNodeCatalogType(n.data),
    ...(n.parentId && { parent: n.parentId }),
    ...(branches(n).length && { handles: branches(n) }),
    position: { x: n.position.x, y: n.position.y },
    outputs: outputs(n).slice(0, 64),
  }))
}

function rankByTouch(nodes: Node[], origin: XYPosition) {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const ranked = nodes.flatMap((node, index) => {
    const parent = node.parentId ? byId.get(node.parentId) : undefined
    if (
      node.hidden ||
      parent?.hidden ||
      node.type !== CUSTOM_NODE ||
      node.data.type === BlockEnum.StartPlaceholder
    )
      return []
    const x = origin.x - node.position.x - (parent?.position.x ?? 0)
    const y = origin.y - node.position.y - (parent?.position.y ?? 0)
    const width = node.width ?? node.data.width ?? NODE_WIDTH
    const height = node.height ?? node.data.height ?? 48
    const distance = Math.hypot(Math.max(0, -x, x - width), Math.max(0, -y, y - height))
    return [{ node, distance, index }]
  })
  // Prefer the child under the pointer over its enclosing container, then the topmost node.
  ranked.sort(
    (a, b) =>
      a.distance - b.distance ||
      Number(!!b.node.parentId) - Number(!!a.node.parentId) ||
      b.index - a.index,
  )
  const selected = ranked.filter(({ node }) => node.selected || node.data.selected)
  const focus =
    ranked[0]?.distance === 0
      ? ranked[0].node
      : selected.length === 1
        ? selected[0]?.node
        : undefined
  return { focus, ranked }
}

// Never serialize the whole node: HTTP headers, tool credentials and runtime
// results are unrelated to the author's instruction.
function focusedSettings(node: Node) {
  const keys = [
    'desc',
    'prompt_template',
    'instruction',
    'code',
    'code_language',
    'template',
    'answer',
    'cases',
    'classes',
    'query_variable_selector',
    'loop_count',
    'iterator_selector',
    'output_selector',
    'method',
    'retry_config',
    'structured_output',
    'structured_output_enabled',
  ]
  const settings: Record<string, unknown> = Object.fromEntries(
    Object.entries(node.data).filter(([key]) => keys.includes(key)),
  )
  if ('model' in node.data && isPlainObject(node.data.model)) {
    const { name, provider, mode, completion_params } = node.data.model
    settings.model = { name, provider, mode, completion_params }
  }
  if (node.data.type === BlockEnum.Iteration || node.data.type === BlockEnum.Loop) {
    settings.width = node.width ?? node.data.width
    settings.height = node.height ?? node.data.height
  }
  return JSON.stringify(settings).length <= 24000 ? settings : {}
}

// Match FragmentPayload limits. Reserve one third for connections beyond the local cluster.
const MAX_NODES = 150
const MAX_LINKS = 500
const LOCAL_NODES = Math.floor((MAX_NODES * 2) / 3)

function localNodes(ordered: Node[], edges: Edge[], focus?: Node) {
  if (ordered.length <= MAX_NODES) return ordered
  const byId = new Map(ordered.map((n) => [n.id, n]))
  const kept = new Set<string>()
  const include = (id?: string) => {
    const node = id && byId.get(id)
    if (!node || kept.has(node.id) || kept.size >= MAX_NODES) return
    if (node.parentId) {
      if (!byId.has(node.parentId)) return
      kept.add(node.parentId)
    }
    if (kept.size < MAX_NODES) kept.add(node.id)
  }
  include(focus?.id)
  for (const node of ordered) {
    if (kept.size >= LOCAL_NODES) break
    include(node.id)
  }

  const neighbors = new Map<string, Set<string>>()
  for (const id of kept) neighbors.set(id, new Set())
  for (const { source, target } of edges) {
    neighbors.get(source)?.add(target)
    neighbors.get(target)?.add(source)
  }
  for (const [id, connected] of neighbors) {
    const node = byId.get(id)!
    if (node.data.type === BlockEnum.Iteration || node.data.type === BlockEnum.Loop)
      include((node.data as IterationNodeType | LoopNodeType).start_node_id)
    if (node.data.type === BlockEnum.Iteration)
      include((node.data as IterationNodeType).output_selector?.[0])
    for (const selector of getNodeUsedVars(node)) include(selector?.[0])
    for (const neighbor of connected) include(neighbor)
    if (kept.size === MAX_NODES) break
  }
  for (const node of ordered) {
    if (kept.size === MAX_NODES) break
    include(node.id)
  }
  return ordered.filter((n) => kept.has(n.id))
}

export function snapshotCanvas(graph: Graph, origin: XYPosition) {
  const { focus, ranked } = rankByTouch(graph.nodes, origin)
  const distances = new Map(ranked.map(({ node, distance }) => [node.id, distance]))
  const ordered = [
    ...ranked.map(({ node }) => node),
    ...graph.nodes.filter((n) => isCanvasNode(n) && !distances.has(n.id)),
  ]
  const nodes = describeNodes(localNodes(ordered, graph.edges, focus)).map((n) =>
    distances.has(n.id) ? { ...n, distance: distances.get(n.id) } : n,
  )
  const ranks = new Map(nodes.map((n, i) => [n.id, n.id === focus?.id ? -1 : i]))
  const internal = graph.edges.filter((e) => ranks.has(e.source) && ranks.has(e.target))
  if (internal.length > MAX_LINKS) {
    const priority = (e: Edge) => Math.min(ranks.get(e.source)!, ranks.get(e.target)!)
    internal.sort((a, b) => priority(a) - priority(b))
  }
  const links = internal.slice(0, MAX_LINKS).map(({ source, target, sourceHandle }) => ({
    source,
    target,
    handle: sourceHandle || 'source',
  }))
  return {
    nodes,
    links,
    origin,
    ...(focus && { focused_id: focus.id, focused_settings: focusedSettings(focus) }),
  }
}

function mergeSettings(current: unknown, patch: unknown): unknown {
  if (!isPlainObject(current) || !isPlainObject(patch)) return patch
  return {
    ...current,
    ...Object.fromEntries(
      Object.entries(patch).map(([key, value]) => [key, mergeSettings(current[key], value)]),
    ),
  }
}

// Only controlled diagnostics may leave the editor. Never forward arbitrary exceptions or node settings.
export class ApplyError extends Error {}

function check(
  valid: unknown,
  reason = 'Invalid operation settings',
  op?: FragmentOperation,
): asserts valid {
  if (valid) return
  const context =
    op &&
    [
      op.kind,
      op.node_type,
      op.id,
      op.handle && op.handle !== 'source' && `(${op.handle})`,
      op.target && `→ ${op.target}`,
      op.parent && `in ${op.parent}`,
    ]
      .filter(Boolean)
      .join(' ')
  throw new ApplyError((context ? `${context}: ${reason}` : reason).slice(0, 1000))
}

function toolData(
  op: FragmentOperation,
  tools: ToolWithProvider[],
  values: Map<string, string>,
  dependencies: FragmentResult['plan']['dependencies'],
) {
  const matches = tools.filter((p) => p.name === op.provider || p.id === op.provider)
  const provider = matches[0]
  const dependency = dependencies?.find((dep) => dep.provider === op.provider)
  check(matches.length <= 1 && (provider || dependency), 'Missing or ambiguous tool provider', op)
  const tool = provider?.tools.find((t) => t.name === op.tool)
  const declared = dependency?.tools.find((t) => t.name === op.tool)
  check(tool || (!provider && declared), 'Tool not found in provider', op)
  const parameters = tool?.parameters ?? declared?.parameters ?? []
  for (const name of values.keys())
    check(
      parameters.some((p) => p.name === name && p.type === 'string' && p.form === 'llm'),
      'Tool input must be a declared string parameter with form=llm',
      op,
    )
  const settings = (form: string) =>
    Object.fromEntries(
      parameters
        .filter((p) => p.form === form && (values.has(p.name) || p.default != null))
        .map((p) => [
          p.name,
          values.has(p.name)
            ? { type: 'mixed', value: values.get(p.name) }
            : { type: 'constant', value: p.default },
        ]),
    )
  return {
    provider_id: provider?.id ?? dependency?.provider,
    provider_name: provider?.name ?? dependency?.provider,
    provider_type: provider?.type ?? 'builtin',
    plugin_id: provider?.plugin_id ?? dependency?.plugin_id,
    plugin_unique_identifier: provider?.plugin_unique_identifier ?? dependency?.identifier,
    tool_name: op.tool,
    tool_label: tool?.label.en_US || op.tool,
    paramSchemas: tool?.parameters ?? [],
    tool_node_version: '2',
    tool_parameters: settings('llm'),
    tool_configurations: settings('form'),
  }
}

function llmData(op: FragmentOperation, response: FragmentResult, values: Map<string, string>) {
  const fields = op.fields ?? []
  check(
    fields.every((field) => ['string', 'integer', 'number', 'boolean'].includes(field.type)),
    'LLM outputs must be scalar',
    op,
  )
  const required = fields.map((f) => f.name)
  check(
    new Set(required).size === fields.length && !required.includes('__proto__'),
    'Duplicate or reserved output field',
    op,
  )
  const text = [op.prompt, ...Array.from(values, ([name, value]) => `${name}: ${value}`)]
    .filter(Boolean)
    .join('\n')
  const selection = op.config?.model
  check(selection === undefined || isPlainObject(selection), 'Invalid model selection', op)
  return {
    model: {
      provider: selection?.provider ?? response.provider,
      name: selection?.name ?? response.model,
      mode: 'chat',
      completion_params: selection?.completion_params ?? {},
    },
    prompt_template: [{ role: PromptRole.user, text }],
    structured_output_enabled: fields.length > 0,
    ...(fields.length && {
      structured_output: {
        schema: {
          type: 'object',
          required,
          additionalProperties: false,
          properties: Object.fromEntries(fields.map((f) => [f.name, { type: f.type }])),
        },
      },
    }),
  }
}

export function creationType(kind: string, nodeType?: string) {
  switch (kind) {
    case 'node':
      return Object.values(BlockEnum).find((type) => type === nodeType)
    case 'fail':
      return BlockEnum.Code
    case 'llm':
      return BlockEnum.LLM
    case 'tool':
      return BlockEnum.Tool
    case 'code':
      return BlockEnum.Code
    case 'end':
      return BlockEnum.End
    case 'answer':
      return BlockEnum.Answer
    default:
      return undefined
  }
}

function fieldName(name: string) {
  check(
    /^[a-z_]\w{0,63}$/i.test(name) && !['__proto__', 'prototype', 'constructor'].includes(name),
    'Invalid or reserved field name',
  )
  return name
}

function codeOutputs(op: FragmentOperation) {
  const fields = op.fields ?? []
  check(
    op.code?.trim() &&
      fields.length &&
      new Set(fields.map((field) => field.name)).size === fields.length,
    'Code requires a body and unique output fields',
    op,
  )
  return Object.fromEntries(
    fields.map((field) => [
      fieldName(field.name),
      { type: field.type === 'integer' ? 'number' : field.type, children: null },
    ]),
  )
}

function upstream(edges: Edge[], source: string, target: string) {
  const visited = new Set([source])
  for (const id of visited) {
    for (const edge of edges) if (edge.source === id) visited.add(edge.target)
  }
  return source !== target && visited.has(target)
}

// Native settings use Dify selectors and inline references. Resolve only variable
// positions: class ids, labels and other literals may also match node aliases.
function resolveConfig(value: unknown, ids: Map<string, string>, chat: boolean, key = ''): unknown {
  const lookup = (alias: string) => {
    if (alias === 'sys' || (alias === 'conversation' && chat)) return alias
    const id = ids.get(alias)
    check(id, `Unknown selector alias: ${alias.slice(0, 128)}`)
    return id
  }
  if (typeof value === 'string') {
    check(chat || !value.includes('{{#sys.query#}}'), 'sys.query requires Chatflow')
    return value.replace(/\{\{#([^.#]+)\./g, (_, alias: string) => `{{#${lookup(alias)}.`)
  }
  if (Array.isArray(value)) {
    if (
      typeof value[0] === 'string' &&
      value.length >= 2 &&
      (key.endsWith('selector') ||
        ['query', 'variable', 'variables', 'input_variable_selector'].includes(key) ||
        (key === 'value' && ids.has(value[0])))
    ) {
      check(chat || value[0] !== 'sys' || value[1] !== 'query', 'sys.query requires Chatflow')
      return [lookup(value[0]), ...value.slice(1)]
    }
    return value.map((item) => resolveConfig(item, ids, chat, key))
  }
  if (value && typeof value === 'object')
    return Object.fromEntries(
      Object.entries(value).map(([name, item]) => {
        check(
          ![
            '__proto__',
            'constructor',
            'prototype',
            'credential_id',
            'api_key',
            'password',
          ].includes(name),
          'Reserved or credential setting is not allowed',
        )
        return [name, resolveConfig(item, ids, chat, name)]
      }),
    )
  return value
}

export function childPosition(
  op: FragmentOperation,
  origin: XYPosition,
  parent: Node | undefined,
  index: number,
  added: number,
) {
  if (op.dx || op.dy)
    return {
      x: Math.max(ITERATION_PADDING.left, op.dx ?? 120),
      y: Math.max(ITERATION_PADDING.top, op.dy ?? 68),
    }
  if (parent) {
    const x = origin.x - parent.position.x
    const y = origin.y - parent.position.y
    if (
      x >= ITERATION_PADDING.left &&
      y >= ITERATION_PADDING.top &&
      x < (parent.width ?? parent.data.width ?? 0) &&
      y < (parent.height ?? parent.data.height ?? 0)
    )
      return { x: x + added * NODE_WIDTH_X_OFFSET, y }
  }
  return { x: 120 + index * NODE_WIDTH_X_OFFSET, y: 68 }
}

export function containerWidth(id: string, ops: FragmentOperation[]) {
  let count = 0
  let width = 420
  for (const child of ops) {
    if (child.parent !== id || !creationType(child.kind, child.node_type)) continue
    const x = childPosition(child, { x: 0, y: 0 }, undefined, count++, 0).x
    width = Math.max(width, x + NODE_WIDTH + ITERATION_PADDING.right)
  }
  return width
}

function deletionTargets(graph: Graph, operations: FragmentOperation[], context: Context) {
  const removed = new Set(
    operations
      .filter((op) => op.kind === 'delete')
      .map((op) => context.aliases?.get(op.id) ?? op.id),
  )
  if (!removed.size) return removed
  for (const id of removed) {
    const node = graph.nodes.find((n) => n.id === id)
    check(
      node && (node.type === CUSTOM_NODE || node.data.type === BlockEnum.LoopEnd),
      `Unknown deletion target: ${id}`,
    )
    check(
      !['start', 'start-placeholder', 'loop-start', 'iteration-start'].includes(node.data.type),
      `Cannot delete entry node: ${id}`,
    )
    check(
      !context.defaults?.[getNodeCatalogType(node.data)]?.metaData?.isUndeletable,
      `Cannot delete protected node: ${id}`,
    )
  }
  for (const node of graph.nodes)
    if (node.parentId && removed.has(node.parentId)) removed.add(node.id)
  if (context.originalNodes) {
    for (const id of removed) {
      const before = context.originalNodes.find((n) => n.id === id)
      const current = graph.nodes.find((n) => n.id === id)
      check(
        before &&
          current &&
          before.parentId === current.parentId &&
          isEqual(before.data, current.data),
        `Deletion target changed during generation: ${id}`,
      )
    }
  }
  const incident = (edges: Edge[]) =>
    edges
      .filter((e) => removed.has(e.source) || removed.has(e.target))
      .map((e) => [e.id, e.source, e.sourceHandle, e.target, e.targetHandle])
  if (context.originalEdges)
    check(
      isEqual(incident(graph.edges), incident(context.originalEdges)),
      'Connections changed during deletion',
    )
  return removed
}

// Keep the touched row and existing layout stable. Only advance past occupied space.
function placeNode(
  position: XYPosition,
  width: number,
  height: number,
  nodes: Node[],
  parentId?: string,
) {
  let x = position.x
  const row = nodes
    .filter(
      (n) =>
        !n.hidden &&
        n.parentId === parentId &&
        n.position.y < position.y + height + 24 &&
        n.position.y + (n.data.height || n.height || 96) + 24 > position.y,
    )
    .sort((a, b) => a.position.x - b.position.x)
  for (const n of row) {
    const entry = n.data.type === BlockEnum.IterationStart || n.data.type === BlockEnum.LoopStart
    const right = n.position.x + (n.data.width || n.width || (entry ? 40 : NODE_WIDTH))
    if (x < right + 24 && x + width + 24 > n.position.x) x = right + X_OFFSET
  }
  return { x, y: position.y }
}

export function editFocus(
  nodes: Node[],
  operations: FragmentOperation[],
  aliases: Map<string, string>,
) {
  const locate = (key: string) => {
    const node = nodes.find((n) => n.id === (aliases.get(key) ?? key))
    if (!node) return
    const parent = node.parentId ? nodes.find((n) => n.id === node.parentId) : undefined
    return {
      x: node.position.x + (parent?.position.x ?? 0),
      y: node.position.y + (parent?.position.y ?? 0),
      width: node.data.width || node.width || (node.type === CUSTOM_NODE ? NODE_WIDTH : 40),
      height: node.data.height || node.height || 48,
    }
  }
  for (const op of [...operations].reverse()) {
    if (op.kind !== 'link' && !creationType(op.kind, op.node_type)) continue
    const from = locate(op.id)
    if (!from) continue
    if (op.kind !== 'link') return { x: from.x + from.width / 2, y: from.y + from.height / 2 }
    const to = locate(op.target ?? '')
    if (to) return { x: (from.x + from.width + to.x) / 2, y: (from.y + to.y) / 2 + 24 }
  }
}

/** Stage on copies. Resolve aliases locally and never replace the draft with model DSL. */
export function stageFragment(graph: Graph, response: FragmentResult, context: Context): Graph {
  const { operations, clarification } = response.plan
  check(!clarification && operations.length && operations.length <= 48)
  const removed = deletionTargets(graph, operations, context)
  const changed = new Set<string>()
  const nodes = graph.nodes.filter((n) => !removed.has(n.id))
  const edges = graph.edges.filter((e) => {
    if (!removed.has(e.source) && !removed.has(e.target)) return true
    changed.add(e.source)
    changed.add(e.target)
    return false
  })
  for (const node of graph.nodes)
    if (removed.has(node.id) && node.parentId) changed.add(node.parentId)
  const ids = new Map(describeNodes(nodes).map((n) => [n.id, n.id]))
  for (const [alias, id] of context.aliases ?? [])
    if (nodes.some((n) => n.id === id)) ids.set(alias, id)
  const resolve = (key?: string) => {
    const node = nodes.find((n) => n.id === ids.get(key ?? ''))
    check(
      node,
      `Unknown node or alias: ${key?.slice(0, 128) || '(missing)'}`,
      operations.find(
        (op) =>
          op.id === key ||
          op.target === key ||
          op.parent === key ||
          op.inputs?.some((input) => input.source === key),
      ),
    )
    return node
  }
  for (const op of operations.filter((op) => op.kind === 'input')) {
    const start = resolve(op.id)
    const placeholder = start.data.type === BlockEnum.StartPlaceholder
    check(
      start.data.type === BlockEnum.Start ||
        (placeholder && !nodes.some((n) => n.data.type === BlockEnum.Start)),
      'Input requires the existing Start node or placeholder',
      op,
    )
    const variables = placeholder ? [] : [...(start.data as StartNodeType).variables]
    check(op.fields?.length, 'Missing input fields', op)
    for (const field of op.fields) {
      const variable = fieldName(field.name)
      check(
        field.type === 'string' && !variables.some((v) => v.variable === variable),
        'Input fields must be new and string typed',
        op,
      )
      variables.push({
        variable,
        label: variable,
        required: true,
        type: InputVarType.paragraph,
        max_length: 4096,
        options: [],
      })
    }
    const data: StartNodeType = {
      ...start.data,
      ...(placeholder ? context.defaults?.start?.defaultValue : {}),
      type: BlockEnum.Start,
      title: placeholder ? op.title || 'Start' : start.data.title,
      variables,
    }
    nodes[nodes.indexOf(start)] = { ...start, data }
  }
  const creates = operations.filter((op) => creationType(op.kind, op.node_type))
  const innerCounts = new Map<string, number>()
  for (const n of nodes) {
    if (!n.parentId) continue
    if (n.data.type === BlockEnum.IterationStart || n.data.type === BlockEnum.LoopStart)
      ids.set(`${n.parentId}.start`, n.id)
    else innerCounts.set(n.parentId, (innerCounts.get(n.parentId) ?? 0) + 1)
  }
  const addedChildren = new Map<string, number>()
  let nextX = context.origin.x
  for (const op of creates) {
    check(
      !removed.has(op.id) &&
        !['sys', 'env', 'conversation'].includes(op.id) &&
        !ids.has(op.id) &&
        !nodes.some((n) => n.id === op.id),
      'Duplicate or reserved node alias',
      op,
    )
    const type = creationType(op.kind, op.node_type)
    check(
      type &&
        !(type === BlockEnum.End && context.isChatflow) &&
        !(type === BlockEnum.Answer && !context.isChatflow),
      'Node type incompatible with editor mode',
      op,
    )
    check(
      !context.available || context.available.includes(type),
      'Node type unavailable in this editor',
      op,
    )
    check(
      ![
        'iteration-start',
        'loop-start',
        'start-placeholder',
        'datasource',
        'datasource-empty',
        'knowledge-index',
      ].includes(type),
      'Cannot create this internal node directly',
      op,
    )
    if (type === BlockEnum.Start)
      check(!nodes.some((n) => n.data.type === BlockEnum.Start), 'Start already exists', op)
    const parent = op.parent ? resolve(op.parent) : undefined
    const loop = parent?.data.type === BlockEnum.Loop
    if (type === BlockEnum.LoopEnd) check(loop, 'Loop end requires loop parent', op)
    if (parent) {
      check(
        loop || parent.data.type === BlockEnum.Iteration,
        'Parent must be a loop or iteration',
        op,
      )
      check(
        !['loop', 'iteration', 'start', 'end'].includes(type) && !type.startsWith('trigger-'),
        'Node cannot be nested',
        op,
      )
      changed.add(parent.id)
    }
    const defaults = context.defaults?.[type]?.defaultValue
    check(defaults, 'Node defaults unavailable', op)
    const placeholder =
      type === BlockEnum.Start || type.startsWith('trigger-')
        ? nodes.find((n) => n.data.type === BlockEnum.StartPlaceholder)
        : undefined
    const id = placeholder?.id ?? uuid()
    ids.set(op.id, id)
    const index = parent ? (innerCounts.get(parent.id) ?? 0) : 0
    const preferred = parent
      ? childPosition(
          op,
          context.origin,
          graph.nodes.find((n) => n.id === parent.id),
          index,
          addedChildren.get(parent.id) ?? 0,
        )
      : { x: nextX, y: context.origin.y }
    const container = type === BlockEnum.Loop || type === BlockEnum.Iteration
    const width = container ? containerWidth(op.id, creates) : NODE_WIDTH
    const position =
      context.aliases && !placeholder && !(parent && (op.dx || op.dy))
        ? placeNode(preferred, width, container ? 280 : 96, nodes, parent?.id)
        : preferred
    if (parent) {
      innerCounts.set(parent.id, index + 1)
      addedChildren.set(parent.id, (addedChildren.get(parent.id) ?? 0) + 1)
    } else nextX = position.x + width + X_OFFSET
    const nested = parent
      ? loop
        ? { isInLoop: true, loop_id: parent.id }
        : { isInIteration: true, iteration_id: parent.id }
      : {}
    const {
      newNode: node,
      newIterationStartNode,
      newLoopStartNode,
    } = generateNewNode({
      id,
      parentId: parent?.id,
      type: getNodeCustomTypeByNodeDataType(type),
      data: {
        ...defaults,
        ...nested,
        type: getNodePersistedType(type),
        title: op.title || op.tool || defaults.title || type.toUpperCase(),
        desc: '',
      },
      position: placeholder?.position ?? position,
    })
    if (op.kind === 'code') Object.assign(node.data, { outputs: codeOutputs(op) })
    if (op.kind === 'fail')
      Object.assign(node.data, {
        code_language: 'python3',
        variables: [],
        outputs: { result: { type: 'string', children: null } },
        code: `def main():\n    raise ValueError(${JSON.stringify(op.prompt || 'Rejected')})`,
        retry_config: { retry_enabled: false, max_retries: 0, retry_interval: 0 },
      })
    if (placeholder) nodes[nodes.indexOf(placeholder)] = node
    else nodes.push(node)
    changed.add(id)
    const entry = newIterationStartNode ?? newLoopStartNode
    if (entry) {
      check(!ids.has(`${op.id}.start`), 'Container entry alias already exists', op)
      ids.set(`${op.id}.start`, entry.id)
      nodes.push(entry)
      changed.add(entry.id)
    }
  }
  for (const op of operations) {
    if (op.kind === 'unlink') {
      if (removed.has(op.id) || removed.has(op.target ?? '')) continue
      const source = resolve(op.id)
      const target = resolve(op.target)
      const index = edges.findIndex(
        (e) =>
          e.source === source.id &&
          e.target === target.id &&
          (e.sourceHandle || 'source') === (op.handle || 'source'),
      )
      check(index >= 0, 'Cannot unlink a missing connection', op)
      edges.splice(index, 1)
      changed.add(source.id)
      changed.add(target.id)
    }
    if (op.kind !== 'node' && op.kind !== 'update') continue
    const node = resolve(op.id)
    check(getNodeCatalogType(node.data) === op.node_type, 'Target node type mismatch', op)
    if (
      op.kind === 'update' &&
      context.originalNodes &&
      graph.nodes.some((n) => n.id === node.id)
    ) {
      const original = context.originalNodes.find((n) => n.id === node.id)
      check(
        original && isEqual(original.data, graph.nodes.find((n) => n.id === node.id)?.data),
        'Target changed during generation',
        op,
      )
    }
    const config = op.config ?? {}
    check(
      Object.keys(config).every(
        (key) =>
          !key.startsWith('_') &&
          ![
            'id',
            'type',
            'version',
            'start_node_id',
            'parentId',
            'iteration_id',
            'loop_id',
            'isInIteration',
            'isInLoop',
          ].includes(key),
      ),
      'Cannot modify internal graph settings',
      op,
    )
    const data = { ...node.data }
    if (op.title) data.title = op.title
    if (
      op.kind === 'node' &&
      [BlockEnum.LLM, BlockEnum.QuestionClassifier, BlockEnum.ParameterExtractor].some(
        (t) => t === data.type,
      )
    )
      Object.assign(data, {
        model: {
          provider: response.provider,
          name: response.model,
          mode: 'chat',
          completion_params: {},
        },
      })
    const settings = resolveConfig(config, ids, !!context.isChatflow)
    // Code validates every declared output. Never inherit the sample `result`
    // or obsolete fields when the author supplies a new output schema.
    if (data.type === BlockEnum.Code && Object.hasOwn(config, 'outputs'))
      Object.assign(data, { outputs: {} })
    Object.assign(data, mergeSettings(data, settings))
    nodes[nodes.indexOf(node)] = { ...node, data }
    changed.add(node.id)
  }
  const initialized = initialNodes(nodes, edges)
  const configured = new Set(
    operations
      .filter((op) => op.kind === 'node' || op.kind === 'update')
      .map((op) => resolve(op.id).id),
  )
  for (const n of initialized)
    if (
      configured.has(n.id) ||
      (changed.has(n.id) && (innerCounts.has(n.id) || n.data._children)) ||
      (n.parentId && changed.has(n.id))
    ) {
      const handles = branches(n)
      check(
        handles.every(Boolean) && new Set(handles).size === handles.length,
        `Missing or duplicate branch handles: ${n.id}`,
      )
      const index = nodes.findIndex((node) => node.id === n.id)
      check(index >= 0)
      // Initialization normalizes model providers on import. Existing settings
      // must retain their exact values during a partial in-place edit.
      const previous = nodes[index]!
      nodes[index] = graph.nodes.some((original) => original.id === n.id)
        ? {
            ...previous,
            data: {
              ...previous.data,
              ...(n.data._targetBranches && { _targetBranches: n.data._targetBranches }),
              ...(n.data._children && { _children: n.data._children }),
            },
          }
        : n
    }
  const validHandle = (source: Node, handle: string) => {
    const options = branches(source)
    if (handle === 'fail-branch') return source.data.error_strategy === 'fail-branch'
    return options.length
      ? options.includes(handle)
      : handle === 'source' &&
          !['question-classifier', 'if-else', 'end', 'loop-end'].includes(source.data.type)
  }
  for (const edge of edges)
    if (configured.has(edge.source))
      check(
        validHandle(resolve(edge.source), edge.sourceHandle || 'source'),
        `Update invalidates an existing branch: ${edge.source}`,
      )
  // A link often arrives in a later frame. Only its newly generated, unconnected
  // destination may move, and an explicit move always wins.
  const autoPlaced = new Set(context.autoPlaced)
  for (const op of creates) autoPlaced.add(resolve(op.id).id)
  for (const op of operations) {
    if (op.kind === 'delete' || op.kind === 'unlink') continue
    const source = resolve(op.id)
    if (op.kind === 'move') {
      autoPlaced.delete(source.id)
      const parent = source.parentId ? nodes.find((n) => n.id === source.parentId) : undefined
      const target = op.target ? resolve(op.target) : undefined
      if (target)
        check(
          target.parentId === source.parentId || target === parent,
          'Move crosses container boundary',
          op,
        )
      const base = target
        ? target === parent
          ? { x: 0, y: 0 }
          : target.position
        : {
            x: context.origin.x - (parent?.position.x ?? 0),
            y: context.origin.y - (parent?.position.y ?? 0),
          }
      if (parent) addedChildren.set(parent.id, 1)
      nodes[nodes.indexOf(source)] = {
        ...source,
        position: { x: base.x + (op.dx ?? 0), y: base.y + (op.dy ?? 0) },
      }
    } else if (op.kind === 'link') {
      const target = resolve(op.target)
      const handle = op.handle || 'source'
      check(validHandle(source, handle), 'Unknown source branch handle', op)
      check(source.parentId === target.parentId, 'Link crosses container boundary', op)
      check(
        source !== target &&
          !edges.some(
            (e) =>
              e.source === source.id &&
              e.target === target.id &&
              (e.sourceHandle || 'source') === handle,
          ),
        'Duplicate link or self-link',
        op,
      )
      const connection = {
        source: source.id,
        target: target.id,
        sourceHandle: handle,
        targetHandle: 'target',
      }
      check(
        context.validate(connection, { nodes, edges }),
        'Editor rejected connection; check cycles, direction and compatible node types',
        op,
      )
      if (
        context.aliases &&
        !target.parentId &&
        autoPlaced.has(target.id) &&
        (context.aliases.has(op.id) || creates.some((n) => n.id === op.id)) &&
        !edges.some((e) => e.source === target.id || e.target === target.id)
      ) {
        const siblings = new Set(edges.filter((e) => e.source === source.id).map((e) => e.target))
        const preferred = {
          x: source.position.x + (source.data.width || source.width || NODE_WIDTH) + X_OFFSET,
          y: nodes.reduce(
            (y, n) =>
              siblings.has(n.id)
                ? Math.max(y, n.position.y + (n.data.height || n.height || 120) + X_OFFSET)
                : y,
            source.position.y,
          ),
        }
        nodes[nodes.indexOf(target)] = {
          ...target,
          position: placeNode(
            preferred,
            target.data.width || target.width || NODE_WIDTH,
            target.data.height || target.height || 96,
            nodes.filter((n) => n !== target),
          ),
        }
      }
      autoPlaced.delete(target.id)
      autoPlaced.delete(source.id)
      edges.push({
        ...connection,
        zIndex: source.parentId ? NESTED_ELEMENT_Z_INDEX : 0,
        type: CUSTOM_EDGE,
        id: `${source.id}-${handle}-${target.id}-target`,
        data: {
          sourceType: source.data.type,
          targetType: target.data.type,
          ...(source.parentId &&
            (source.data.isInLoop
              ? { isInLoop: true, loop_id: source.parentId }
              : { isInIteration: true, iteration_id: source.parentId })),
        },
      })
      changed.add(source.id)
      changed.add(target.id)
    } else check(['input', 'update'].includes(op.kind) || creationType(op.kind, op.node_type))
  }
  for (const op of creates) {
    if (op.kind === 'node' || op.kind === 'fail') continue
    const node = resolve(op.id)
    const values = new Map<string, string>()
    const variables: { variable: string; value_selector: string[] }[] = []
    check(!op.prompt?.includes('{{'), 'Use inputs instead of inline prompt selectors', op)
    for (const input of op.inputs ?? []) {
      check(
        input.name &&
          !values.has(input.name) &&
          !input.name.includes('{{') &&
          !input.value?.includes('{{'),
        'Input name missing or duplicated, or inline selector used',
        op,
      )
      let value = input.value ?? ''
      if (input.source === 'sys') {
        check(
          context.isChatflow && input.output === 'query' && !value,
          'Only Chatflow supports sys.query without a literal',
          op,
        )
        value = '{{#sys.query#}}'
        variables.push({ variable: input.name, value_selector: ['sys', 'query'] })
      } else if (input.source) {
        const from = resolve(input.source)
        const output = input.output || 'text'
        check(!value && /^[\w-]+$/.test(output), 'Input needs a valid output and no literal', op)
        if (from.data.type === BlockEnum.Iteration && ['item', 'index'].includes(output))
          check(node.parentId === from.id, 'Iteration item/index outside its scope', op)
        else {
          check(outputs(from).includes(output), `Unknown output: ${input.source}.${output}`, op)
          check(
            upstream(edges, from.id, node.id) ||
              (!!node.parentId && upstream(edges, from.id, node.parentId)) ||
              (from.data.type === BlockEnum.Loop && node.parentId === from.id),
            `Missing upstream path from ${input.source} to ${op.id}`,
            op,
          )
        }
        value = `{{#${from.id}.${output}#}}`
        variables.push({ variable: input.name, value_selector: [from.id, output] })
      }
      values.set(input.name, value)
    }
    if (op.kind === 'tool')
      Object.assign(node.data, toolData(op, context.tools, values, response.plan.dependencies))
    else if (op.kind === 'llm') Object.assign(node.data, llmData(op, response, values))
    else {
      check(variables.length === values.size, 'Use variable bindings instead of literals', op)
      for (const variable of variables) fieldName(variable.variable)
      if (op.kind === 'code')
        Object.assign(node.data, { code: op.code, code_language: 'python3', variables })
      else {
        check(variables.length, 'Output needs at least one bound variable', op)
        if (op.kind === 'end') Object.assign(node.data, { outputs: variables })
        else Object.assign(node.data, { answer: Array.from(values.values()).join('\n') })
      }
    }
  }
  for (const [index, container] of nodes.entries()) {
    if (addedChildren.has(container.id)) {
      const children = nodes.filter((child) => child.parentId === container.id)
      const width = Math.max(
        container.width ?? 0,
        container.data.width ?? 0,
        420,
        ...children.map(
          (child) => child.position.x + (child.width ?? NODE_WIDTH) + ITERATION_PADDING.right,
        ),
      )
      const height = Math.max(
        container.height ?? 0,
        container.data.height ?? 0,
        280,
        ...children.map(
          (child) => child.position.y + (child.height ?? 160) + ITERATION_PADDING.bottom,
        ),
      )
      nodes[index] = { ...container, data: { ...container.data, width, height } }
    }
    if (container.data.type !== BlockEnum.Iteration || !configured.has(container.id)) continue
    const data = nodes[index]!.data as IterationNodeType
    const [sourceId, field] = data.iterator_selector ?? []
    const [childId, output] = data.output_selector ?? []
    const source = nodes.find((n) => n.id === sourceId)
    const child = nodes.find((n) => n.id === childId)
    if (source && field && source.data.type === BlockEnum.Code) {
      const inputType = (source.data as CodeNodeType).outputs?.[field]?.type
      if (inputType) {
        check(inputType.startsWith('array'), 'Iteration input must be an array')
        data.iterator_input_type = inputType
      }
    }
    if (childId) {
      check(
        child &&
          child.parentId === container.id &&
          output &&
          upstream(edges, data.start_node_id, child.id),
        'Iteration output must reference a reachable child',
      )
      const type =
        child.data.type === BlockEnum.Code
          ? (child.data as CodeNodeType).outputs?.[output]?.type
          : toNodeOutputVars([child], false, undefined, [], [], [], {})
              .find((v) => v.nodeId === child.id)
              ?.vars.find((v) => v.variable === output)?.type
      if (type)
        data.output_type =
          Object.values(VarType).find(
            (t) => t === (type.startsWith('array') ? type : `array[${type}]`),
          ) ?? VarType.arrayString
    }
  }
  if (removed.size) {
    for (const node of nodes) {
      if (node.type !== CUSTOM_NODE) continue
      for (const selector of getNodeUsedVars(node) ?? []) {
        if (selector?.[0])
          check(
            !removed.has(selector[0]),
            `Node ${node.id} still references deleted node ${selector[0]}`,
          )
      }
      if (node.data.type === BlockEnum.Iteration) {
        const output = (node.data as IterationNodeType).output_selector?.[0]
        if (output)
          check(
            !removed.has(output),
            `Iteration ${node.id} still references deleted output ${output}`,
          )
      }
    }
  }
  for (const op of creates.filter((op) => op.kind === 'fail')) {
    const stop = resolve(op.id)
    const incoming = edges.filter((e) => e.target === stop.id)
    check(
      incoming.length && !edges.some((e) => e.source === stop.id),
      'Failure node must be connected and terminal',
      op,
    )
    for (const edge of incoming) {
      const decision = nodes.find((n) => n.id === edge.source)
      if (!decision || !branches(decision).length) continue
      const routes = edges.filter((e) => e.source === decision.id)
      check(
        routes.some((e) => e.sourceHandle !== edge.sourceHandle && e.target !== stop.id),
        'Decision requires a separate success branch',
        op,
      )
      check(
        !routes.some((e) => e.sourceHandle === edge.sourceHandle && e.target !== stop.id),
        'Failure branch cannot also route to success',
        op,
      )
      for (const input of edges.filter((e) => e.target === decision.id))
        check(
          !routes.some((route) =>
            edges.some((e) => e.source === input.source && e.target === route.target),
          ),
          'Connection bypasses the decision node',
          op,
        )
    }
  }
  context.autoPlaced?.clear()
  for (const id of autoPlaced) context.autoPlaced?.add(id)
  for (const op of creates) {
    context.aliases?.set(op.id, ids.get(op.id)!)
    const entry = ids.get(`${op.id}.start`)
    if (entry) context.aliases?.set(`${op.id}.start`, entry)
  }
  return {
    nodes: nodes.map((n) =>
      changed.has(n.id)
        ? {
            ...n,
            data: {
              ...n.data,
              _connectedSourceHandleIds: edges
                .filter((e) => e.source === n.id)
                .map((e) => e.sourceHandle || 'source'),
              _connectedTargetHandleIds: edges
                .filter((e) => e.target === n.id)
                .map((e) => e.targetHandle || 'target'),
            },
          }
        : n,
    ),
    edges,
  }
}
