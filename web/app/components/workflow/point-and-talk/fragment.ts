import type {
  DraftGraph,
  DraftVariable,
  FragmentOperation,
  FragmentResult,
  GraphChanges,
} from '@dify/contracts/api/console/apps/types.gen'
import type { Connection, XYPosition } from 'reactflow'
import type { AssignerNodeType } from '../nodes/assigner/types'
import type { CodeNodeType } from '../nodes/code/types'
import type { HumanInputNodeType } from '../nodes/human-input/types'
import type { IterationNodeType } from '../nodes/iteration/types'
import type { LLMNodeType } from '../nodes/llm/types'
import type { LoopNodeType } from '../nodes/loop/types'
import type { StartNodeType } from '../nodes/start/types'
import type { ToolNodeType } from '../nodes/tool/types'
import type { ChatVarType } from '../panel/chat-variable-panel/type'
import type {
  ConversationVariable,
  Edge,
  EnvironmentVariable,
  Node,
  ToolWithProvider,
  ValueSelector,
} from '../types'
import { isEqual, isPlainObject } from 'es-toolkit/predicate'
import { v4 as uuid } from 'uuid'
import { matchesProviderReference } from '@/utils/provider-reference'
import {
  CUSTOM_EDGE,
  CUSTOM_NODE,
  ITERATION_PADDING,
  NESTED_ELEMENT_Z_INDEX,
  NODE_WIDTH,
  NODE_WIDTH_X_OFFSET,
  X_OFFSET,
} from '../constants'
import { getNodeUsedVars, updateNodeVars } from '../nodes/_base/components/variable/node-used-vars'
import { toNodeOutputVars } from '../nodes/_base/components/variable/utils'
import { HUMAN_INPUT_TIMEOUT_HANDLE } from '../nodes/human-input/shared/constants'
import { BlockEnum, InputVarType, PromptRole, VarType } from '../types'
import {
  generateNewNode,
  getNodeCatalogType,
  getNodeCustomTypeByNodeDataType,
  getNodePersistedType,
} from '../utils/node'
import { getAgentLoopStartNode, getIterationStartNode, getLoopStartNode } from '../utils/node-start'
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

function isContainerType(type?: string) {
  return type === BlockEnum.Loop || type === BlockEnum.Iteration || type === BlockEnum.AgentLoop
}

function isContainerEntryType(type?: string) {
  return (
    type === BlockEnum.LoopStart ||
    type === BlockEnum.IterationStart ||
    type === BlockEnum.AgentLoopStart
  )
}

function isLoopLikeContainer(type?: string) {
  return type === BlockEnum.Loop || type === BlockEnum.AgentLoop
}

function expectedEntryTypeFor(containerType?: string) {
  if (containerType === BlockEnum.Loop) return BlockEnum.LoopStart
  if (containerType === BlockEnum.AgentLoop) return BlockEnum.AgentLoopStart
  return BlockEnum.IterationStart
}

function outputs(node: Node): string[] {
  if (node.data.type === BlockEnum.Start)
    return (node.data as StartNodeType).variables?.map((v) => v.variable) ?? []
  if (node.data.type === BlockEnum.Tool) return ['text', 'json']
  if (node.data.type === BlockEnum.Code)
    return Object.keys((node.data as CodeNodeType).outputs ?? {})
  if (node.data.type === BlockEnum.LLM) {
    const llmData = node.data as LLMNodeType
    const base =
      'structured_output_enabled' in llmData && llmData.structured_output_enabled
        ? ['text', 'structured_output']
        : ['text']
    if (llmData.use_loop_context || llmData.use_loop_tools)
      return [
        ...base,
        'tool_calls',
        'tool_calls_summary',
        'has_tool_calls',
        'requires_approval',
        'finish_reason',
      ]
    return base
  }
  if (node.data.type === BlockEnum.AgentLoop)
    return [
      'text',
      'messages',
      'step_index',
      'estimated_tokens',
      'token_utilization',
      'last_assistant_text',
      'pending_tool_calls',
    ]
  if (node.data.type === BlockEnum.IntentExecutor)
    return ['tool_results', 'all_succeeded', 'rejected_count']
  return (
    toNodeOutputVars([node], false, undefined, [], [], [], {})
      .find((v) => v.nodeId === node.id)
      ?.vars.map((v) => v.variable) ?? []
  )
}

// Saved tool nodes may omit their output schema. Read declared names from the workspace catalog.
function draftOutputs(node: Node, tools: ToolWithProvider[]) {
  if (node.data.type !== BlockEnum.Tool) return outputs(node)
  const { provider_id, provider_type, tool_name } = node.data as ToolNodeType
  const schema = tools
    .find((p) => p.type === provider_type && matchesProviderReference(p, provider_id))
    ?.tools.find((tool) => tool.name === tool_name)?.output_schema
  return [...new Set([...outputs(node), ...Object.keys(schema?.properties ?? {})])].slice(0, 256)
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
    'system_prompt',
    'max_steps',
    'tools',
    'sandbox',
    'skills',
    'persist_in_conversation',
    'context_id',
    'cache_control_enabled',
    'use_loop_context',
    'use_loop_tools',
    'execution_mode',
    'error_policy',
    'rejection_reason_template',
    'use_enclosing_toolset',
    'auto_append_context',
  ]
  const settings: Record<string, unknown> = Object.fromEntries(
    Object.entries(node.data).filter(([key]) => keys.includes(key)),
  )
  if ('model' in node.data && isPlainObject(node.data.model)) {
    const { name, provider, mode, completion_params } = node.data.model
    settings.model = { name, provider, mode, completion_params }
  }
  if (isContainerType(node.data.type)) {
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
    if (isContainerType(node.data.type))
      include((node.data as IterationNodeType | LoopNodeType).start_node_id)
    if (node.data.type === BlockEnum.Iteration)
      include((node.data as IterationNodeType).output_selector?.[0])
    for (const selector of readBindings(node)) include(selector?.[0])
    for (const neighbor of connected) include(neighbor)
    if (kept.size === MAX_NODES) break
  }
  for (const node of ordered) {
    if (kept.size === MAX_NODES) break
    include(node.id)
  }
  return ordered.filter((n) => kept.has(n.id))
}

// An assigner's value is a dependency; its destination is a write, not a replaceable input.
function readBindings(node: Node): ValueSelector[] {
  if (node.data.type !== BlockEnum.Assigner) return getNodeUsedVars(node)
  return ((node.data as AssignerNodeType).items ?? []).flatMap((item) =>
    item.input_type === 'variable' && Array.isArray(item.value) ? [item.value] : [],
  )
}

function replaceBinding(node: Node, from: ValueSelector, to: ValueSelector): Node {
  if (node.data.type !== BlockEnum.Assigner) return updateNodeVars(node, from, to)
  const data = node.data as AssignerNodeType
  const items = data.items.map((item) =>
    item.input_type === 'variable' && isEqual(item.value, from) ? { ...item, value: to } : item,
  )
  const updated: AssignerNodeType = { ...data, items }
  return { ...node, data: updated }
}

function snapshotReferences(node: Node, ids: Set<string>) {
  // Incomplete nodes may lack required settings. Never send raw settings as a fallback.
  try {
    const vars = [...readBindings(node)]
    if (node.data.type === BlockEnum.Assigner)
      vars.push(
        ...((node.data as AssignerNodeType).items ?? []).map((item) => item.variable_selector),
      )
    if (node.data.type === BlockEnum.Iteration)
      vars.push((node.data as IterationNodeType).output_selector)
    return vars
      .filter(
        (v) =>
          Array.isArray(v) &&
          v.length >= 2 &&
          v.length <= 8 &&
          ids.has(v[0]!) &&
          v.every((part) => typeof part === 'string' && part.length > 0 && part.length <= 128),
      )
      .slice(0, 32)
  } catch {
    return []
  }
}

// React Flow may measure, select or decorate a node between streamed frames.
// Keep these local fields out of both the server draft and its conflict checks.
function draftSettings(data: Record<string, unknown>) {
  return Object.fromEntries(
    Object.entries(data).filter(
      ([key, value]) =>
        value !== undefined &&
        !key.startsWith('_') &&
        !['selected', 'width', 'height', 'position'].includes(key),
    ),
  )
}

export type DraftVariableContext = {
  environmentVariables?: EnvironmentVariable[]
  conversationVariables?: ConversationVariable[]
}

const ALLOWED_ENV_VARIABLE_TYPES = new Set(['string', 'number'])
const ALLOWED_CONVERSATION_VARIABLE_TYPES = new Set<string>([
  'string',
  'number',
  'boolean',
  'object',
  'array[string]',
  'array[number]',
  'array[boolean]',
  'array[object]',
])

// The editor receives native data separately from the bounded model context.
// Variable metadata excludes values so secret environment variables never enter request payloads.
export function privateDraft(
  graph: Graph,
  defaults: Context['defaults'],
  variables?: DraftVariableContext,
  tools: ToolWithProvider[] = [],
): DraftGraph {
  const nodes = graph.nodes.filter(isCanvasNode).map((node) => ({
    id: node.id,
    parent: node.parentId || '',
    data: draftSettings(node.data),
    protected: !!defaults?.[getNodeCatalogType(node.data)]?.metaData?.isUndeletable,
    outputs: draftOutputs(node, tools),
    handles: branches(node),
  }))
  const ids = new Set(nodes.map((n) => n.id))
  const environment_variables = (variables?.environmentVariables ?? []).map(
    ({ id, name, value_type }) => ({ id, name, value_type }),
  )
  const conversation_variables = (variables?.conversationVariables ?? []).map(
    ({ id, name, value_type }) => ({ id, name, value_type }),
  )
  return {
    nodes,
    links: graph.edges
      .filter((e) => ids.has(e.source) && ids.has(e.target))
      .map((e) => ({
        source: e.source,
        target: e.target,
        handle: e.sourceHandle || 'source',
      })),
    ...(environment_variables.length && { environment_variables }),
    ...(conversation_variables.length && { conversation_variables }),
  }
}

export function snapshotCanvas(graph: Graph, origin: XYPosition, variables?: DraftVariableContext) {
  const { focus, ranked } = rankByTouch(graph.nodes, origin)
  const distances = new Map(ranked.map(({ node, distance }) => [node.id, distance]))
  const ordered = [
    ...ranked.map(({ node }) => node),
    ...graph.nodes.filter((n) => isCanvasNode(n) && !distances.has(n.id)),
  ]
  const local = localNodes(ordered, graph.edges, focus)
  const byId = new Map(local.map((n) => [n.id, n]))
  const ids = new Set(byId.keys())
  const nodes = describeNodes(local).map((n) => {
    const references = snapshotReferences(byId.get(n.id)!, ids)
    return {
      ...n,
      ...(references.length && { references }),
      ...(distances.has(n.id) && { distance: distances.get(n.id) }),
    }
  })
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
  const environment_variables = (variables?.environmentVariables ?? []).map(
    ({ name, value_type }) => ({ name, value_type }),
  )
  const conversation_variables = (variables?.conversationVariables ?? []).map(
    ({ name, value_type }) => ({ name, value_type }),
  )
  return {
    nodes,
    links,
    origin,
    ...(environment_variables.length && { environment_variables }),
    ...(conversation_variables.length && { conversation_variables }),
    ...(focus && { focused_id: focus.id, focused_settings: focusedSettings(focus) }),
  }
}

export function prepareAddedVariables(
  changes: Pick<GraphChanges, 'environment_variables' | 'conversation_variables'>,
  existing: {
    environmentVariables: EnvironmentVariable[]
    conversationVariables: ConversationVariable[]
    isChatflow: boolean
  },
): {
  addedEnvironmentVariables: EnvironmentVariable[]
  addedConversationVariables: ConversationVariable[]
} {
  const incomingEnv: DraftVariable[] = changes.environment_variables ?? []
  const incomingConv: DraftVariable[] = changes.conversation_variables ?? []
  if (incomingConv.length && !existing.isChatflow)
    throw new ApplyError('Conversation variables require Chatflow.')
  const envNames = new Set(existing.environmentVariables.map((v) => v.name))
  const addedEnvironmentVariables: EnvironmentVariable[] = []
  for (const item of incomingEnv) {
    check(
      ALLOWED_ENV_VARIABLE_TYPES.has(item.value_type),
      `Unsupported environment variable type: ${item.value_type}`,
    )
    check(!envNames.has(item.name), `Environment variable already exists: ${item.name}`)
    envNames.add(item.name)
    addedEnvironmentVariables.push({
      id: item.id || uuid(),
      name: item.name,
      value_type: item.value_type as 'string' | 'number',
      value: (item.value ?? (item.value_type === 'number' ? 0 : '')) as string | number,
      description: item.description ?? '',
    })
  }
  const convNames = new Set(existing.conversationVariables.map((v) => v.name))
  const addedConversationVariables: ConversationVariable[] = []
  for (const item of incomingConv) {
    check(
      ALLOWED_CONVERSATION_VARIABLE_TYPES.has(item.value_type),
      `Unsupported conversation variable type: ${item.value_type}`,
    )
    check(!convNames.has(item.name), `Conversation variable already exists: ${item.name}`)
    convNames.add(item.name)
    addedConversationVariables.push({
      id: item.id || uuid(),
      name: item.name,
      value_type: item.value_type as ChatVarType,
      value: item.value ?? '',
      description: item.description ?? '',
    })
  }
  return { addedEnvironmentVariables, addedConversationVariables }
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

export class EditSuggestion extends ApplyError {
  readonly route: string
  readonly operations: FragmentOperation[]

  constructor(message: string, route: string, operations: FragmentOperation[]) {
    super(message)
    this.route = route
    this.operations = operations
  }
}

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

function llmOutputs(op: FragmentOperation) {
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
  return {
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

function llmData(op: FragmentOperation, response: FragmentResult, values: Map<string, string>) {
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
  }
}

function creationType(kind: string, nodeType?: string) {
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

function childPosition(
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

function containerWidth(id: string, ops: FragmentOperation[]) {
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
    if (isContainerEntryType(node?.data.type)) {
      check(
        node.parentId && removed.has(node.parentId),
        `Cannot delete entry node: ${id}. Keep the automatic entry when editing its container.`,
      )
      continue
    }
    check(
      node &&
        (node.type === CUSTOM_NODE ||
          node.data.type === BlockEnum.LoopEnd ||
          node.data.type === BlockEnum.AgentLoopEnd),
      `Unknown deletion target: ${id}`,
    )
    check(
      !['start', 'start-placeholder'].includes(node.data.type),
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
    const entry = isContainerEntryType(n.data.type)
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
    if (op.kind !== 'link' && op.kind !== 'move' && !creationType(op.kind, op.node_type)) continue
    const from = locate(op.id)
    if (!from) continue
    if (op.kind !== 'link') return { x: from.x + from.width / 2, y: from.y + from.height / 2 }
    const to = locate(op.target ?? '')
    if (to) return { x: (from.x + from.width + to.x) / 2, y: (from.y + to.y) / 2 + 24 }
  }
}

function loopCollectors(nodes: Node[], parent: Node, target: Node) {
  if (parent.data.type !== BlockEnum.Loop || target.data.type !== BlockEnum.Tool) return []
  const variables = (parent.data as LoopNodeType).loop_variables ?? []
  return nodes.flatMap((node) => {
    if (node.parentId !== parent.id || node.data.type !== BlockEnum.Assigner) return []
    const items = (node.data as AssignerNodeType).items ?? []
    const item = items[0]
    if (
      items.length !== 1 ||
      item?.operation !== 'append' ||
      item.input_type !== 'variable' ||
      !isEqual(item.value, [target.id, 'text'])
    )
      return []
    return variables
      .filter(
        (v) =>
          v.var_type === VarType.arrayString &&
          isEqual(item.variable_selector, [parent.id, v.label]),
      )
      .map((v) => ({ id: node.id, output: v.label }))
  })
}

// A connected entry is not a substitute for a decision's missing path. Offer a
// concrete alternative only when both the branch and its collector are unique.
function branchRepair(
  graph: Graph,
  parent: Node,
  source: Node,
  target: Node,
  op: FragmentOperation,
) {
  const { nodes, edges } = graph
  const entry = (parent.data as LoopNodeType).start_node_id
  if (!entry || parent.data.type !== BlockEnum.Loop || target.data.type !== BlockEnum.Tool) return
  const collectors = loopCollectors(nodes, parent, target)
  const collector = collectors[0]
  if (collectors.length !== 1 || !collector || edges.some((e) => e.target === collector.id)) return
  const paths = nodes.flatMap((node) => {
    if (
      node.parentId !== parent.id ||
      node.data.type !== BlockEnum.IfElse ||
      !upstream(edges, entry, node.id)
    )
      return []
    const outgoing = edges.filter((e) => e.source === node.id)
    if (!outgoing.length) return []
    return branches(node)
      .filter((handle) => !outgoing.some((e) => e.sourceHandle === handle))
      .map((handle) => ({ node, handle }))
  })
  const path = paths[0]
  if (
    paths.length !== 1 ||
    !path ||
    (source.id !== entry && (source !== path.node || op.handle !== path.handle))
  )
    return
  const consumers = nodes.filter(
    (n) =>
      !n.parentId &&
      n.data.type === BlockEnum.LLM &&
      upstream(edges, parent.id, n.id) &&
      getNodeUsedVars(n).some((v) => isEqual(v, [target.id, 'text'])),
  )
  if (!consumers.length) return
  const route = `${path.node.data.title} (${path.handle}) → ${target.data.title} → ${collector.output}\n${consumers.map((n) => n.data.title).join(', ')}: ${target.data.title}.text → ${parent.data.title}.${collector.output}`
  return new EditSuggestion(
    `Loop entry already connected. Unused branch: ${path.node.id} (${path.handle}) → ${target.id}, parent=${parent.id}, collect_via=${collector.id}; ${target.id} → ${collector.id}. Downstream prompts: ${target.id}.text → ${parent.id}.${collector.output}.`,
    route,
    [
      {
        kind: 'link',
        id: path.node.id,
        handle: path.handle,
        target: target.id,
        parent: parent.id,
        config: { collect_via: collector.id },
      },
      { kind: 'link', id: target.id, target: collector.id },
    ],
  )
}

// An Answer can render a different value, but even a single upstream output
// may change its meaning. Offer the substitution for explicit confirmation.
function replySourceRepair(
  graph: Graph,
  operations: FragmentOperation[],
  consumer: Node,
  selector: ValueSelector,
  diagnostic: string,
) {
  const [deletedId, field] = selector
  if (selector.length !== 2 || !deletedId || !field || consumer.data.type !== BlockEnum.Answer)
    return
  const deleted = graph.nodes.find((n) => n.id === deletedId)
  const incoming = graph.edges.filter((e) => e.target === deletedId)
  const outgoing = graph.edges.filter((e) => e.source === deletedId)
  const parent = graph.nodes.find((n) => n.id === incoming[0]?.source)
  if (
    !deleted ||
    !parent ||
    incoming.length !== 1 ||
    outgoing.length !== 1 ||
    outgoing[0]?.target !== consumer.id ||
    parent.parentId !== consumer.parentId ||
    deleted.parentId !== consumer.parentId ||
    (incoming[0]?.sourceHandle || 'source') !== 'source' ||
    (outgoing[0]?.sourceHandle || 'source') !== 'source' ||
    branches(deleted).length ||
    graph.edges.some((e) => e.target === consumer.id && e.source !== deletedId)
  )
    return
  const choices = outputs(parent)
  const output = choices[0]
  if (choices.length !== 1 || !output || !/^[\w-]+$/.test(output)) return
  const edits: FragmentOperation[] = [
    { kind: 'delete', id: deletedId },
    { kind: 'link', id: parent.id, target: consumer.id },
    {
      kind: 'replace_variable_reference',
      id: consumer.id,
      config: { old: selector, new: [parent.id, output] },
    },
  ]
  if (
    !operations.some((op) => op.kind === 'delete' && op.id === deletedId) ||
    !operations.every(
      (op) =>
        (op.kind === 'delete' && op.id === deletedId) ||
        (op.kind === 'link' &&
          op.id === parent.id &&
          op.target === consumer.id &&
          (op.handle || 'source') === 'source') ||
        (op.kind === 'unlink' && (op.id === deletedId || op.target === deletedId)),
    )
  )
    return
  if (
    graph.nodes.some(
      (n) =>
        n.type === CUSTOM_NODE &&
        n.id !== deletedId &&
        readBindings(n).some(
          (v) => v?.[0] === deletedId && (n.id !== consumer.id || !isEqual(v, selector)),
        ),
    )
  )
    return
  const type =
    parent.data.type === BlockEnum.Loop
      ? (parent.data as LoopNodeType).loop_variables?.find((v) => v.label === output)?.var_type
      : undefined
  const route = `${parent.data.title} → ${consumer.data.title}\n${consumer.data.title}: ${deleted.data.title}.${field} → ${parent.data.title}.${output}${type ? ` (${type})` : ''}`
  return new EditSuggestion(
    `${diagnostic} Candidate upstream output: ${parent.id}.${output}. Confirm intent before changing the reply.`,
    route,
    edits,
  )
}

// Stage the inbound branch, outgoing assignment and exact prompt substitutions together.
function collectLoopText(
  graph: Graph,
  parent: Node,
  target: Node,
  op: FragmentOperation,
  operations: FragmentOperation[],
  context: Context,
) {
  const { nodes, edges } = graph
  const collectors = loopCollectors(nodes, parent, target)
  const collector = collectors[0]
  check(
    collectors.length === 1 &&
      collector &&
      collector.id === op.config?.collect_via &&
      !edges.some((e) => e.target === collector.id),
    'No unique available loop assignment. Clarify the intended output.',
    op,
  )
  check(
    operations.some(
      (next) =>
        next.kind === 'link' &&
        next.id === target.id &&
        next.target === collector.id &&
        (!next.handle || next.handle === 'source'),
    ),
    `Also link ${target.id} to ${collector.id} in the same repair.`,
    op,
  )
  const token = `{{#${target.id}.text#}}`
  const replacement = `{{#${parent.id}.${collector.output}#}}`
  for (const [index, node] of nodes.entries()) {
    if (node.parentId || node.data.type !== BlockEnum.LLM || !upstream(edges, parent.id, node.id))
      continue
    const data = node.data as LLMNodeType
    const prompts = data.prompt_template
    if (!Array.isArray(prompts) || !prompts.some((p) => p.text?.includes(token))) continue
    if (context.originalNodes)
      check(
        isEqual(context.originalNodes.find((n) => n.id === node.id)?.data, data),
        'Consumer changed during generation',
        op,
      )
    const updated: LLMNodeType = {
      ...data,
      prompt_template: prompts.map((p) =>
        p.text?.includes(token) ? { ...p, text: p.text.replaceAll(token, () => replacement) } : p,
      ),
    }
    nodes[index] = { ...node, data: updated }
  }
}

function placeLinkTarget(
  graph: Graph,
  source: Node | undefined,
  target: Node,
  parent: Node,
  op: FragmentOperation,
  autoPlaced: Set<string>,
  context: Context,
) {
  const { nodes, edges } = graph
  const scope = source
    ? `Link crosses container boundary: ${source.data.type} in ${parent.id} → top-level ${target.data.type}.`
    : `Cannot move ${target.id} into ${parent.id}.`
  const type = target.data.type
  check(
    target.type === CUSTOM_NODE &&
      ![
        'loop',
        'iteration',
        'agent-loop',
        'start',
        'start-placeholder',
        'end',
        'datasource',
        'datasource-empty',
        'knowledge-index',
      ].includes(type) &&
      !type.startsWith('trigger-') &&
      !context.defaults?.[getNodeCatalogType(target.data)]?.metaData?.isUndeletable &&
      !edges.some((edge) => edge.source === target.id || edge.target === target.id),
    `${scope} Cannot nest this target. Clarify whether it should stay outside or run on this branch.`,
    op,
  )
  const before = context.originalNodes?.find((node) => node.id === target.id)
  if (before || (context.originalNodes && !autoPlaced.has(target.id)))
    check(
      before &&
        !before.parentId &&
        isEqual(before.data, target.data) &&
        isEqual(before.position, target.position),
      'Target changed during generation',
      op,
    )
  for (const node of nodes) {
    if (node.type !== CUSTOM_NODE || node.parentId === parent.id) continue
    if (
      readBindings(node).some((selector) => selector?.[0] === target.id) ||
      (node.data.type === BlockEnum.Iteration &&
        node.id !== parent.id &&
        (node.data as IterationNodeType).output_selector?.[0] === target.id)
    ) {
      const collectors = loopCollectors(nodes, parent, target)
      const collector = collectors.length === 1 && collectors[0]
      const hint =
        collector &&
        !op.config?.collect_via &&
        node.data.type === BlockEnum.LLM &&
        upstream(edges, parent.id, node.id) &&
        !edges.some((e) => e.target === collector.id)
          ? `Existing append: parent=${parent.id}, collect_via=${collector.id}, output=${parent.id}.${collector.output}.`
          : 'External references must use a container output. Clarify the intended binding.'
      check(false, `${scope} Target is referenced by ${node.id}. ${hint}`, op)
    }
  }
  const entry = isContainerEntryType(source?.data.type)
  check(
    op.parent || (entry && autoPlaced.has(target.id)),
    `${scope} To place inside, preserve the handle and set parent=${parent.id}.`,
    op,
  )
  for (const selector of readBindings(target)) {
    const input = nodes.find((n) => n.id === selector?.[0])
    if (input)
      check(
        input.parentId === parent.id ||
          input.id === parent.id ||
          upstream(edges, input.id, parent.id),
        `${scope} Input ${input.id} is unavailable inside the container.`,
        op,
      )
  }
  const loop = isLoopLikeContainer(parent.data.type)
  const isAgentLoop = parent.data.type === BlockEnum.AgentLoop
  const position = placeNode(
    { x: 120, y: 68 },
    target.width || NODE_WIDTH,
    target.height || 96,
    nodes,
    parent.id,
  )
  // React Flow expects a parent to precede its children.
  nodes.splice(nodes.indexOf(target), 1)
  nodes.push({
    ...target,
    parentId: parent.id,
    zIndex: NESTED_ELEMENT_Z_INDEX,
    position,
    positionAbsolute: { x: parent.position.x + position.x, y: parent.position.y + position.y },
    data: {
      ...target.data,
      isInLoop: loop,
      loop_id: loop ? parent.id : undefined,
      ...(isAgentLoop ? { container_id: parent.id } : {}),
      isInIteration: !loop,
      iteration_id: loop ? undefined : parent.id,
    },
  })
}

/** Project server-authored data without interpreting editing operations. Keep layout and UI state local. */
export function renderChanges(
  graph: Graph,
  baseline: Graph,
  changes: GraphChanges,
  origin: XYPosition,
  defaults: Context['defaults'],
): Graph {
  const removed = new Set(changes.removed)
  const touched = new Set([
    ...removed,
    ...changes.nodes.map((n) => n.id),
    ...changes.placements.map((p) => p.id),
  ])
  for (const e of [...changes.links, ...changes.unlinked]) {
    touched.add(e.source)
    touched.add(e.target)
  }
  for (const n of changes.nodes) if (n.parent) touched.add(n.parent)
  for (const n of baseline.nodes) if (removed.has(n.id) && n.parentId) touched.add(n.parentId)
  const current = new Map(graph.nodes.map((n) => [n.id, n]))
  const before = new Map(baseline.nodes.map((n) => [n.id, n]))
  const placements = new Map(changes.placements.map((p) => [p.id, p]))
  const updates = new Map(changes.nodes.map((n) => [n.id, n]))
  for (const id of touched) {
    const a = before.get(id)
    const b = current.get(id)
    check(
      !!a === !!b && (a?.parentId || '') === (b?.parentId || ''),
      `Canvas node changed during generation: ${id} (identity or parent)`,
    )
    if (a && b) {
      check(
        a.data === b.data || isEqual(draftSettings(a.data), draftSettings(b.data)),
        `Canvas node changed during generation: ${id} (settings)`,
      )
      const update = updates.get(id)
      const reparent = update && (update.parent || '') !== (a.parentId || '')
      if (removed.has(id) || placements.has(id) || reparent)
        check(
          isEqual(a.position, b.position),
          `Canvas node changed during generation: ${id} (position)`,
        )
    }
  }
  const incident = (g: Graph) =>
    g.edges
      .filter((e) => touched.has(e.source) || touched.has(e.target))
      .map((e) => [e.id, e.source, e.target, e.sourceHandle, e.targetHandle])
      .sort(([a], [b]) => (a ?? '').localeCompare(b ?? ''))
  check(isEqual(incident(graph), incident(baseline)), 'Canvas links changed during generation')
  check(
    !graph.nodes.some((n) => n.parentId && removed.has(n.parentId) && !removed.has(n.id)),
    'Container changed during generation',
  )
  for (const id of removed) current.delete(id)
  const ordered = [...changes.nodes].sort((a, b) => Number(!!a.parent) - Number(!!b.parent))
  for (const item of ordered) {
    const prior = current.get(item.id)
    const parent = item.parent ? current.get(item.parent) : undefined
    const type = Object.values(BlockEnum).find((t) => t === item.data.type)
    check(type && (!item.parent || parent), 'Unknown canvas type or parent')
    if (isContainerEntryType(type)) {
      check(parent, 'Missing container')
      const entry =
        type === BlockEnum.LoopStart
          ? getLoopStartNode(parent.id)
          : type === BlockEnum.AgentLoopStart
            ? getAgentLoopStartNode(parent.id)
            : getIterationStartNode(parent.id)
      current.set(item.id, { ...entry, id: item.id })
    } else {
      const loop = isLoopLikeContainer(parent?.data.type)
      const isAgentLoopParent = parent?.data.type === BlockEnum.AgentLoop
      const nested = parent
        ? {
            isInLoop: loop,
            isInIteration: !loop,
            loop_id: loop ? parent.id : undefined,
            ...(isAgentLoopParent ? { container_id: parent.id } : {}),
            iteration_id: loop ? undefined : parent.id,
          }
        : {}
      const data = {
        ...defaults?.[type]?.defaultValue,
        ...prior?.data,
        ...draftSettings(item.data),
        ...nested,
        type: getNodePersistedType(type),
        title: typeof item.data.title === 'string' ? item.data.title : '',
        desc: typeof item.data.desc === 'string' ? item.data.desc : '',
      }
      const placement = placements.get(item.id)
      const anchor = current.get(placement?.target ?? '')?.position ?? origin
      const preferred = parent ? { x: 120, y: 68 } : anchor
      const container = isContainerType(type)
      const containerMinWidth = type === BlockEnum.AgentLoop ? 980 : 460
      const containerMinHeight = type === BlockEnum.AgentLoop ? 420 : 280
      const position =
        prior && prior.parentId === parent?.id
          ? prior.position
          : placeNode(
              { x: preferred.x + (placement?.dx ?? 0), y: preferred.y + (placement?.dy ?? 0) },
              container
                ? Math.max(
                    containerMinWidth,
                    changes.nodes.filter((n) => n.parent === item.id).length * NODE_WIDTH_X_OFFSET,
                  )
                : NODE_WIDTH,
              container ? containerMinHeight : 96,
              [...current.values()],
              parent?.id,
            )
      // Server-authored AgentLoop changes already supply explicit children and `start_node_id`;
      // avoid calling `generateNewNode`'s default scaffold helper which would overwrite `start_node_id`.
      const node: Node = prior
        ? { ...prior, parentId: parent?.id, position, data }
        : type === BlockEnum.AgentLoop
          ? ({
              id: item.id,
              type: getNodeCustomTypeByNodeDataType(type) || CUSTOM_NODE,
              parentId: parent?.id,
              position,
              width: Math.max(
                Number(data.width) || containerMinWidth,
                changes.nodes.filter((n) => n.parent === item.id).length * NODE_WIDTH_X_OFFSET,
              ),
              height: Number(data.height) || containerMinHeight,
              data: {
                ...data,
                width: Math.max(
                  Number(data.width) || containerMinWidth,
                  changes.nodes.filter((n) => n.parent === item.id).length * NODE_WIDTH_X_OFFSET,
                ),
                height: Number(data.height) || containerMinHeight,
              },
            } as Node)
          : generateNewNode({
              id: item.id,
              type: getNodeCustomTypeByNodeDataType(type),
              parentId: parent?.id,
              position,
              data,
            }).newNode
      current.set(item.id, node)
    }
  }
  for (const p of placements.values()) {
    const node = current.get(p.id)
    if (node && before.has(p.id)) {
      const anchor = current.get(p.target ?? '')?.position ?? origin
      current.set(p.id, {
        ...node,
        position: { x: anchor.x + (p.dx ?? 0), y: anchor.y + (p.dy ?? 0) },
      })
    }
  }
  const edges = graph.edges.filter(
    (e) =>
      !removed.has(e.source) &&
      !removed.has(e.target) &&
      !changes.unlinked.some(
        (l) =>
          e.source === l.source &&
          e.target === l.target &&
          (e.sourceHandle || 'source') === (l.handle || 'source'),
      ),
  )
  for (const link of changes.links) {
    const source = current.get(link.source)
    const target = current.get(link.target)
    check(source && target, 'Missing link endpoint')
    const handle = link.handle || 'source'
    edges.push({
      id: `${source.id}-${handle}-${target.id}-target`,
      source: source.id,
      target: target.id,
      sourceHandle: handle,
      targetHandle: 'target',
      type: CUSTOM_EDGE,
      zIndex: source.parentId ? NESTED_ELEMENT_Z_INDEX : 0,
      data: {
        sourceType: source.data.type,
        targetType: target.data.type,
        ...(source.parentId &&
          (source.data.isInLoop
            ? { isInLoop: true, loop_id: source.parentId }
            : { isInIteration: true, iteration_id: source.parentId })),
      },
    })
  }
  const nodes = initialNodes([...current.values()], edges).map((n) => {
    const saved = current.get(n.id)!
    if (!touched.has(n.id)) return saved
    const data = {
      ...saved.data,
      _connectedSourceHandleIds: n.data._connectedSourceHandleIds,
      _connectedTargetHandleIds: n.data._connectedTargetHandleIds,
      _targetBranches: n.data._targetBranches,
    }
    if (isContainerType(n.data.type)) {
      const children = [...current.values()].filter((child) => child.parentId === n.id)
      const minWidth = n.data.type === BlockEnum.AgentLoop ? 980 : 420
      const minHeight = n.data.type === BlockEnum.AgentLoop ? 420 : 280
      const nextWidth = Math.max(
        data.width ?? minWidth,
        ...children.map((c) => c.position.x + NODE_WIDTH + ITERATION_PADDING.right),
      )
      const nextHeight = Math.max(
        data.height ?? minHeight,
        ...children.map((c) => c.position.y + 160 + ITERATION_PADDING.bottom),
      )
      Object.assign(data, {
        _children: n.data._children,
        width: nextWidth,
        height: nextHeight,
      })
      return { ...saved, width: nextWidth, height: nextHeight, zIndex: n.zIndex, data }
    }
    return { ...saved, zIndex: n.zIndex, data }
  })
  return { nodes, edges }
}

/** Legacy operation frames and explicitly confirmed local repair previews. */
export function stageFragment(graph: Graph, response: FragmentResult, context: Context): Graph {
  const { clarification } = response.plan
  let operations = response.plan.operations
  check(!clarification && operations.length && operations.length <= 64)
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
  const bindings = operations.filter((op) => op.kind === 'bind_alias')
  for (const op of bindings) {
    check(
      !ids.has(op.id) &&
        !removed.has(op.id) &&
        !['sys', 'env', 'conversation'].includes(op.id) &&
        op.target &&
        nodes.some((n) => n.id === op.target),
      'Alias must be fresh and point to an existing node',
      op,
    )
    ids.set(op.id, op.target)
  }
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
    if (isContainerEntryType(n.data.type)) ids.set(`${n.parentId}.start`, n.id)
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
        'agent-loop-start',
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
    const loop = isLoopLikeContainer(parent?.data.type)
    if (type === BlockEnum.LoopEnd)
      check(parent?.data.type === BlockEnum.Loop, 'Loop end requires loop parent', op)
    if (type === BlockEnum.AgentLoopEnd)
      check(parent?.data.type === BlockEnum.AgentLoop, 'Agent loop end requires agent-loop parent', op)
    if (parent) {
      check(isContainerType(parent.data.type), 'Parent must be a loop, iteration, or agent-loop', op)
      check(
        !['loop', 'iteration', 'agent-loop', 'start', 'end'].includes(type) &&
          !type.startsWith('trigger-'),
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
    const container = isContainerType(type)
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
        ? {
            isInLoop: true,
            loop_id: parent.id,
            ...(parent.data.type === BlockEnum.AgentLoop ? { container_id: parent.id } : {}),
          }
        : { isInIteration: true, iteration_id: parent.id }
      : {}
    const {
      newNode: node,
      newIterationStartNode,
      newLoopStartNode,
      newChildNodes,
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
    if (op.kind === 'llm') Object.assign(node.data, llmOutputs(op))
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
    const entry =
      newIterationStartNode ??
      newLoopStartNode ??
      (type === BlockEnum.AgentLoop ? getAgentLoopStartNode(id) : undefined)
    if (type === BlockEnum.AgentLoop && entry) {
      ;(node.data as { start_node_id?: string }).start_node_id = entry.id
      ;(node.data as { _children?: unknown[] })._children = [
        { nodeId: entry.id, nodeType: BlockEnum.AgentLoopStart },
      ]
    }
    void newChildNodes
    if (entry) {
      check(!ids.has(`${op.id}.start`), 'Container entry alias already exists', op)
      ids.set(`${op.id}.start`, entry.id)
      ids.set(entry.id, entry.id)
      nodes.push(entry)
      changed.add(entry.id)
    }
  }
  // A container entry is a separate node. Normalize the shorthand only after
  // creation so both real IDs and aliases resolve to the editor-owned entry.
  operations = operations.map((op) => {
    if ((op.kind !== 'link' && op.kind !== 'unlink') || op.handle !== 'start' || removed.has(op.id))
      return op
    const container = resolve(op.id)
    if (!isContainerType(container.data.type)) return op
    const entry = resolve((container.data as IterationNodeType | LoopNodeType).start_node_id)
    check(
      entry.parentId === container.id &&
        entry.data.type === expectedEntryTypeFor(container.data.type),
      'Invalid container entry',
      op,
    )
    return { ...op, id: entry.id, handle: 'source' }
  })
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
  const autoPlaced = new Set(context.autoPlaced)
  for (const op of creates) autoPlaced.add(resolve(op.id).id)
  // Rewrite existing consumers before checking scope. Verify availability against
  // the completed graph so the group can also introduce the new upstream path.
  const replacements = operations.filter((op) => op.kind === 'replace_variable_reference')
  for (const op of replacements) {
    const consumer = resolve(op.id)
    const before = context.originalNodes?.find((n) => n.id === consumer.id)
    if (context.originalNodes)
      check(
        before && isEqual(before.data, graph.nodes.find((n) => n.id === consumer.id)?.data),
        'Consumer changed during generation',
        op,
      )
    const old = op.config?.old
    const next = op.config?.new
    check(
      Array.isArray(old) &&
        Array.isArray(next) &&
        old.length === 2 &&
        next.length === 2 &&
        [...old, ...next].every((part) => typeof part === 'string' && /^[\w-]+$/.test(part)),
      'Expected two node/output selectors',
      op,
    )
    const from = [ids.get(old[0]) ?? old[0], old[1]]
    const to = [resolve(next[0]).id, next[1]]
    check(
      readBindings(consumer).some((v) => isEqual(v, from)),
      'Original variable reference missing',
      op,
    )
    const updated = replaceBinding(consumer, from, to)
    const refs = readBindings(updated)
    check(
      !refs.some((v) => isEqual(v, from)) && refs.some((v) => isEqual(v, to)),
      'Unsupported variable replacement',
      op,
    )
    nodes[nodes.indexOf(consumer)] = updated
    changed.add(consumer.id)
  }
  for (const op of operations.filter((op) => op.kind === 'move_to_container')) {
    const target = resolve(op.id)
    const parent = resolve(op.parent)
    check(
      !target.parentId && !parent.parentId && isContainerType(parent.data.type),
      'Expected a root step and a loop, iteration, or agent-loop',
      op,
    )
    placeLinkTarget({ nodes, edges }, undefined, target, parent, op, autoPlaced, context)
    autoPlaced.delete(target.id)
    addedChildren.set(parent.id, 1)
    changed.add(parent.id)
    changed.add(target.id)
  }
  for (const op of operations) {
    if (op.kind !== 'link') continue
    const source = resolve(op.id)
    const entry = isContainerEntryType(source.data.type)
    const target = resolve(op.target)
    if (target.parentId || !source.parentId) {
      check(
        !op.config?.collect_via,
        'Collection requires an isolated root target and a nested source',
        op,
      )
      continue
    }
    const parent = resolve(source.parentId)
    check(isContainerType(parent.data.type), 'Invalid container', op)
    if (entry)
      check(
        source.data.type === expectedEntryTypeFor(parent.data.type) &&
          (parent.data as IterationNodeType | LoopNodeType).start_node_id === source.id,
        'Invalid container entry',
        op,
      )
    if (op.parent)
      check(
        resolve(op.parent) === parent,
        `Preserve the branch handle and specify parent=${parent.id} to place the target inside.`,
        op,
      )
    if (
      (entry || !op.config?.collect_via) &&
      !edges.some((e) => e.source === target.id || e.target === target.id)
    ) {
      const alternative = branchRepair({ nodes, edges }, parent, source, target, op)
      if (alternative) throw alternative
    }
    if (op.config?.collect_via)
      collectLoopText({ nodes, edges }, parent, target, op, operations, context)
    placeLinkTarget({ nodes, edges }, source, target, parent, op, autoPlaced, context)
    addedChildren.set(parent.id, 1)
    changed.add(parent.id)
    changed.add(target.id)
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
      (changed.has(n.id) &&
        (addedChildren.has(n.id) || innerCounts.has(n.id) || n.data._children)) ||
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
  for (const op of operations) {
    if (op.kind === 'delete' || op.kind === 'unlink' || op.kind === 'bind_alias') continue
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
      check(
        source.parentId === target.parentId,
        `Link crosses container boundary: ${source.data.type} in ${source.parentId || 'root'} → ${target.data.type} in ${target.parentId || 'root'}. Connect external steps through the container, not its children.`,
        op,
      )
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
    } else
      check(
        ['input', 'update', 'move_to_container', 'replace_variable_reference'].includes(op.kind) ||
          creationType(op.kind, op.node_type),
      )
  }
  for (const op of creates) {
    if (op.kind === 'node' || op.kind === 'fail') continue
    const node = resolve(op.id)
    const values = new Map<string, string>()
    const variables: { variable: string; value_selector: string[] }[] = []
    const binding = (source: string, output: string) => {
      if (source === 'sys') {
        check(
          context.isChatflow && output === 'query',
          'Only Chatflow supports sys.query without a literal',
          op,
        )
        return ['sys', 'query']
      }
      check(
        !['env', 'conversation'].includes(source),
        'Expected a node output, not a workspace or conversation variable',
        op,
      )
      const path = output.split('.')
      check(
        path.length <= 7 && path.every((part) => /^[\w-]+$/.test(part)),
        'Expected an output name or structured_output.field path without template delimiters or array indexes',
        op,
      )
      const from = resolve(source)
      if (from.data.type === BlockEnum.Iteration && ['item', 'index'].includes(output))
        check(node.parentId === from.id, 'Iteration item/index outside its scope', op)
      else {
        const [root, ...fields] = path
        check(root && outputs(from).includes(root), `Unknown output: ${source}.${output}`, op)
        if (fields.length) {
          check(
            from.data.type === BlockEnum.LLM && root === 'structured_output',
            'Only structured LLM outputs support nested fields',
            op,
          )
          let properties = (from.data as LLMNodeType).structured_output?.schema?.properties
          for (const field of fields) {
            check(
              properties && Object.hasOwn(properties, field),
              `Unknown structured output: ${source}.${output}`,
              op,
            )
            properties = properties[field]?.properties
          }
        }
        check(
          upstream(edges, from.id, node.id) ||
            (!!node.parentId && upstream(edges, from.id, node.parentId)) ||
            (isLoopLikeContainer(from.data.type) && node.parentId === from.id),
          `Missing upstream path from ${source} to ${op.id}`,
          op,
        )
      }
      return [from.id, ...path]
    }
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
      if (input.source) {
        check(!value, 'Input needs a valid output and no literal', op)
        const selector = binding(input.source, input.output || 'text')
        value = `{{#${selector.join('.')}#}}`
        variables.push({ variable: input.name, value_selector: selector })
      }
      values.set(input.name, value)
    }
    if (op.kind === 'tool')
      Object.assign(node.data, toolData(op, context.tools, values, response.plan.dependencies))
    else if (op.kind === 'llm') {
      const remaining = new Map(values)
      const prompt = op.prompt?.replace(
        /\{\{#([\w-]+)\.([\w.-]+)#\}\}|\{\{\s*([\w-]+)\s*\}\}|\{\{/g,
        (_, source: string | undefined, output: string | undefined, name: string | undefined) => {
          if (source && output) {
            const token = `{{#${binding(source, output).join('.')}#}}`
            for (const [key, value] of values) if (value === token) remaining.delete(key)
            return token
          }
          check(
            name && values.has(name),
            'Use a declared input name or {{#node.output#}} in the prompt',
            op,
          )
          remaining.delete(name)
          return values.get(name)!
        },
      )
      Object.assign(node.data, llmData({ ...op, prompt }, response, remaining))
    } else {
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
  for (const op of replacements) {
    const consumer = resolve(op.id)
    const next = op.config?.new
    check(Array.isArray(next), 'Expected a replacement selector', op)
    const producer = resolve(next[0])
    const local = consumer.parentId === producer.id
    const available =
      local && producer.data.type === BlockEnum.Iteration
        ? ['item', 'index'].includes(next[1])
        : outputs(producer).includes(next[1]) &&
          ((local && producer.data.type === BlockEnum.Loop) ||
            (producer.parentId === consumer.parentId &&
              upstream(edges, producer.id, consumer.id)) ||
            (!producer.parentId &&
              !!consumer.parentId &&
              upstream(edges, producer.id, consumer.parentId)))
    check(
      available && readBindings(consumer).some((v) => isEqual(v, [producer.id, next[1]])),
      'Replacement output is unavailable to this consumer',
      op,
    )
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
      for (const selector of readBindings(node)) {
        if (selector?.[0] && removed.has(selector[0])) {
          const diagnostic = `Node ${node.id} still references deleted node ${selector[0]} (${selector.slice(1).join('.')}). Use apply_edits to replace the binding and reconnect the path with the deletion, or clarify the intended output.`
          throw (
            replySourceRepair(graph, operations, node, selector, diagnostic) ??
            new ApplyError(diagnostic.slice(0, 1000))
          )
        }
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
  for (const op of bindings) context.aliases?.set(op.id, ids.get(op.id)!)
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
