import type { RagPipelineDatasourceProviderResponse } from '@dify/contracts/api/console/rag/types.gen'
import type { SchemaDefinitionItemResponse } from '@dify/contracts/api/console/spec/types.gen'
import type { MarketplacePlugin } from '@dify/contracts/marketplace'
import type { Edge as ReactFlowEdge, Node as ReactFlowNode, Viewport, XYPosition } from 'reactflow'
import type {
  BlockClassification,
  BlockDefaultValue,
  PluginDefaultValue,
} from './block-selector/types'
import type {
  DefaultValueForm,
  ErrorHandleTypeEnum,
} from './nodes/_base/components/error-handle/types'
import type { WorkflowRetryConfig } from './nodes/_base/components/retry/types'
import type { VarKindType } from './nodes/_base/types'
import type { StructuredOutput } from './nodes/llm/types'
import type { ChatVarType } from './panel/chat-variable-panel/type'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { PluginMeta } from '@/app/components/plugins/types'
import type { Collection, Tool } from '@/app/components/tools/types'
import type { Resolution, TransferMethod } from '@/types/app'
import type {
  FileResponse,
  HumanInputFilledFormData,
  HumanInputFormData,
  NodeTracing,
  PanelProps,
} from '@/types/workflow'

export const BlockEnum = {
  Start: 'start',
  StartPlaceholder: 'start-placeholder',
  End: 'end',
  Answer: 'answer',
  LLM: 'llm',
  KnowledgeRetrieval: 'knowledge-retrieval',
  KnowledgeRetrievalV2: 'knowledge-retrieval-v2',
  QuestionClassifier: 'question-classifier',
  IfElse: 'if-else',
  Code: 'code',
  TemplateTransform: 'template-transform',
  HttpRequest: 'http-request',
  VariableAssigner: 'variable-assigner',
  VariableAggregator: 'variable-aggregator',
  Tool: 'tool',
  ParameterExtractor: 'parameter-extractor',
  Iteration: 'iteration',
  DocExtractor: 'document-extractor',
  ListFilter: 'list-operator',
  IterationStart: 'iteration-start',
  Assigner: 'assigner', // is now named as VariableAssigner
  Agent: 'agent',
  AgentV2: 'agent-v2',
  Loop: 'loop',
  LoopStart: 'loop-start',
  LoopEnd: 'loop-end',
  AgentLoop: 'agent-loop',
  AgentLoopStart: 'agent-loop-start',
  AgentLoopEnd: 'agent-loop-end',
  IntentExecutor: 'intent-executor',
  HumanInput: 'human-input',
  HumanInputV2: 'human-input-v2',
  DataSource: 'datasource',
  DataSourceEmpty: 'datasource-empty',
  KnowledgeBase: 'knowledge-index',
  TriggerSchedule: 'trigger-schedule',
  TriggerWebhook: 'trigger-webhook',
  TriggerPlugin: 'trigger-plugin',
} as const

export type BlockEnum = (typeof BlockEnum)[keyof typeof BlockEnum]

export const ControlMode = {
  Pointer: 'pointer',
  Hand: 'hand',
  Comment: 'comment',
} as const

export type ControlMode = (typeof ControlMode)[keyof typeof ControlMode]
export const ErrorHandleMode = {
  Terminated: 'terminated',
  ContinueOnError: 'continue-on-error',
  RemoveAbnormalOutput: 'remove-abnormal-output',
} as const

export type ErrorHandleMode = (typeof ErrorHandleMode)[keyof typeof ErrorHandleMode]
export type Branch = {
  id: string
  name: string
}

export type CommonNodeType<T = unknown> = {
  _connectedSourceHandleIds?: string[]
  _connectedTargetHandleIds?: string[]
  _targetBranches?: Branch[]
  _isSingleRun?: boolean
  _runningStatus?: NodeRunningStatus
  _runningBranchId?: string
  _singleRunningStatus?: NodeRunningStatus
  _isCandidate?: boolean
  _isBundled?: boolean
  _children?: { nodeId: string; nodeType: BlockEnum }[]
  _isEntering?: boolean
  _showAddVariablePopup?: boolean
  _holdAddVariablePopup?: boolean
  _iterationLength?: number
  _iterationIndex?: number
  _waitingRun?: boolean
  _retryIndex?: number
  _dataSourceStartToAdd?: boolean
  _isTempNode?: boolean
  _openInlineAgentPanel?: boolean
  isInIteration?: boolean
  iteration_id?: string
  selected?: boolean
  title: string
  desc: string
  type: BlockEnum
  width?: number
  height?: number
  position?: XYPosition
  _loopLength?: number
  _loopIndex?: number
  isInLoop?: boolean
  loop_id?: string
  error_strategy?: ErrorHandleTypeEnum
  retry_config?: WorkflowRetryConfig
  default_value?: DefaultValueForm[]
  credential_id?: string
  subscription_id?: string
  provider_id?: string
  _dimmed?: boolean
} & T &
  Partial<
    Pick<
      PluginDefaultValue,
      'provider_type' | 'provider_name' | 'plugin_id' | 'plugin_unique_identifier'
    >
  >

export type CommonEdgeType = {
  _hovering?: boolean
  _connectedNodeIsHovering?: boolean
  _connectedNodeIsSelected?: boolean
  _isBundled?: boolean
  _sourceRunningStatus?: NodeRunningStatus
  _targetRunningStatus?: NodeRunningStatus
  _waitingRun?: boolean
  isInIteration?: boolean
  iteration_id?: string
  isInLoop?: boolean
  loop_id?: string
  sourceType: BlockEnum
  targetType: BlockEnum
  _isTemp?: boolean
}

export type Node<T = unknown> = ReactFlowNode<CommonNodeType<T>>
export type NodeProps<T = unknown> = { id: string; data: CommonNodeType<T> }
export type NodePanelProps<T> = {
  id: string
  data: CommonNodeType<T>
  panelProps: PanelProps
}
export type Edge = ReactFlowEdge<CommonEdgeType>

export type WorkflowDataUpdater = {
  nodes: Node[]
  edges: Edge[]
  viewport: Viewport
}

export type ValueSelector = string[] // [nodeId, key | obj key path]

export type Variable = {
  variable: string
  label?:
    | string
    | {
        nodeType: BlockEnum
        nodeName: string
        variable: string
      }
  value_selector: ValueSelector
  value_type?: VarType
  variable_type?: VarKindType
  value?: string
  options?: string[]
  required?: boolean
  isParagraph?: boolean
}

export type LLMCompletionParams = Record<string, unknown>

export type LLMEnvironmentVariableValue = {
  provider: string
  name: string
  mode: string
  completion_params?: LLMCompletionParams
}

export type EnvironmentVariableValue = string | number | LLMEnvironmentVariableValue

export type EnvironmentVariable = {
  id: string
  name: string
  value: EnvironmentVariableValue
  value_type: 'string' | 'number' | 'secret' | 'llm'
  description: string
}

export type ConversationVariable = {
  id: string
  name: string
  value_type: ChatVarType
  value: any
  description: string
}

export type GlobalVariable = {
  name: string
  value_type: 'string' | 'number' | 'integer'
  description: string
}

export const InputVarType = {
  textInput: 'text-input',
  paragraph: 'paragraph',
  select: 'select',
  number: 'number',
  url: 'url',
  files: 'files',
  json: 'json', // obj, array
  jsonObject: 'json_object', // only object support define json schema
  contexts: 'contexts', // knowledge retrieval
  iterator: 'iterator', // iteration input
  singleFile: 'file',
  multiFiles: 'file-list',
  loop: 'loop', // loop input
  checkbox: 'checkbox',
} as const

export type InputVarType = (typeof InputVarType)[keyof typeof InputVarType]

export type InputVar = {
  type: InputVarType
  label:
    | string
    | {
        nodeType: BlockEnum
        nodeName: string
        variable: string
        isChatVar?: boolean
      }
  variable: string
  max_length?: number
  default?: string | number | boolean | FileEntity | FileEntity[]
  required: boolean
  hint?: string
  options?: string[]
  value_selector?: ValueSelector
  placeholder?: string
  unit?: string
  getVarValueFromDependent?: boolean
  hide?: boolean
  isFileItem?: boolean
  json_schema?: string | Record<string, any> // for jsonObject type
} & Partial<UploadFileSetting>

export type ModelConfig = LLMEnvironmentVariableValue & {
  completion_params: LLMCompletionParams
}

export const PromptRole = {
  system: 'system',
  user: 'user',
  assistant: 'assistant',
} as const

export type PromptRole = (typeof PromptRole)[keyof typeof PromptRole]

export const EditionType = {
  basic: 'basic',
  jinja2: 'jinja2',
} as const

export type EditionType = (typeof EditionType)[keyof typeof EditionType]

export type PromptItem = {
  id?: string
  role?: PromptRole
  text: string
  edition_type?: EditionType
  jinja2_text?: string
}

export const MemoryRole = {
  user: 'user',
  assistant: 'assistant',
} as const

export type MemoryRole = (typeof MemoryRole)[keyof typeof MemoryRole]

export type RolePrefix = {
  user: string
  assistant: string
}

export type Memory = {
  role_prefix?: RolePrefix
  window: {
    enabled: boolean
    size: number | null
  }
  query_prompt_template: string
}

export const VarType = {
  string: 'string',
  number: 'number',
  integer: 'integer',
  secret: 'secret',
  boolean: 'boolean',
  object: 'object',
  file: 'file',
  array: 'array',
  arrayString: 'array[string]',
  arrayNumber: 'array[number]',
  arrayObject: 'array[object]',
  arrayBoolean: 'array[boolean]',
  arrayFile: 'array[file]',
  any: 'any',
  arrayAny: 'array[any]',
} as const

export type VarType = (typeof VarType)[keyof typeof VarType]

export const ValueType = {
  variable: 'variable',
  constant: 'constant',
} as const

export type ValueType = (typeof ValueType)[keyof typeof ValueType]

export type Var = {
  variable: string
  type: VarType
  children?: Var[] | StructuredOutput // if type is obj, has the children struct
  isParagraph?: boolean
  isSelect?: boolean
  options?: string[]
  required?: boolean
  des?: string
  isException?: boolean
  isLoopVariable?: boolean
  nodeId?: string
  isRagVariable?: boolean
  schemaType?: string
}

export type NodeOutPutVar = {
  nodeId: string
  title: string
  vars: Var[]
  isStartNode?: boolean
  isLoop?: boolean
  isFlat?: boolean
}

export type WorkflowPluginCatalogs = {
  buildInTools?: ToolWithProvider[]
  customTools?: ToolWithProvider[]
  workflowTools?: ToolWithProvider[]
  mcpTools?: ToolWithProvider[]
  dataSourceList?: RagPipelineDatasourceProviderResponse[]
}

export type NodeDefault<T = object> = {
  metaData: {
    classification: BlockClassification
    sort: number
    type: BlockEnum
    title: string
    author: string
    description?: string
    helpLinkUri?: string
    isRequired?: boolean
    isUndeletable?: boolean
    isStart?: boolean
    isSingleton?: boolean
    isTypeFixed?: boolean
  }
  defaultValue: Partial<T>
  defaultRunInputData?: Record<string, any>
  checkValid: (
    payload: T,
    t: any,
    moreDataForCheckValid?: any,
  ) => { isValid: boolean; errorMessage?: string }
  getOutputVars?: (
    payload: T,
    allPluginInfoList: WorkflowPluginCatalogs,
    ragVariables?: Var[],
    utils?: {
      schemaTypeDefinitions?: SchemaDefinitionItemResponse[]
    },
  ) => Var[]
}

export type OnSelectBlock = (type: BlockEnum, defaultValue?: BlockDefaultValue) => void

export const WorkflowRunningStatus = {
  Waiting: 'waiting',
  Running: 'running',
  Succeeded: 'succeeded',
  Failed: 'failed',
  Stopped: 'stopped',
  StopUnconfirmed: 'stop_unconfirmed',
  Paused: 'paused',
} as const

export type WorkflowRunningStatus =
  (typeof WorkflowRunningStatus)[keyof typeof WorkflowRunningStatus]

export const WorkflowVersion = {
  Draft: 'draft',
  Latest: 'latest',
} as const

export const NodeRunningStatus = {
  NotStart: 'not-start',
  Waiting: 'waiting',
  Listening: 'listening',
  Running: 'running',
  Succeeded: 'succeeded',
  Failed: 'failed',
  Exception: 'exception',
  Retry: 'retry',
  Stopped: 'stopped',
  StopUnconfirmed: 'stop_unconfirmed',
  Paused: 'paused',
} as const

export type NodeRunningStatus = (typeof NodeRunningStatus)[keyof typeof NodeRunningStatus]

export type OnNodeAdd = (
  newNodePayload: {
    nodeType: BlockEnum
    sourceHandle?: string
    targetHandle?: string
    pluginDefaultValue?: BlockDefaultValue
  },
  oldNodesPayload: {
    prevNodeId?: string
    prevNodeSourceHandle?: string
    nextNodeId?: string
    nextNodeTargetHandle?: string
  },
) => void

export type RunFile = {
  type: string
  transfer_method: TransferMethod[]
  url?: string
  upload_file_id?: string
  related_id?: string
}

export type WorkflowRunningData = {
  task_id?: string
  message_id?: string
  conversation_id?: string
  result: {
    id?: string
    workflow_id?: string
    inputs?: string
    inputs_truncated: boolean
    process_data?: string
    process_data_truncated: boolean
    outputs?: string
    outputs_truncated: boolean
    outputs_full_content?: {
      download_url: string
    }
    status: string
    external_wait?: boolean
    human_input_wait?: boolean
    error?: string
    elapsed_time?: number
    total_tokens?: number
    created_at?: number
    created_by?: string
    finished_at?: number
    steps?: number
    showSteps?: boolean
    total_steps?: number
    files?: FileResponse[]
    exceptions_count?: number
  }
  tracing?: NodeTracing[]
  humanInputFormDataList?: HumanInputFormData[]
  humanInputFilledFormDataList?: HumanInputFilledFormData[]
}

export type HistoryWorkflowData = {
  id: string
  status: string
  conversation_id?: string
  finished_at?: number
}

export const ChangeType = {
  changeVarName: 'changeVarName',
  remove: 'remove',
} as const

export type ChangeType = (typeof ChangeType)[keyof typeof ChangeType]

export type MoreInfo = {
  type: ChangeType
  payload?: {
    beforeKey: string
    afterKey?: string
  }
}

export type ToolWithProvider = Collection & {
  tools: Tool[]
  meta?: PluginMeta
  plugin_unique_identifier?: string
}

export type RAGRecommendedPlugins = {
  installed_recommended_plugins: ToolWithProvider[]
  uninstalled_recommended_plugins: MarketplacePlugin[]
}

export const SupportUploadFileTypes = {
  image: 'image',
  document: 'document',
  audio: 'audio',
  video: 'video',
  custom: 'custom',
} as const

export type SupportUploadFileTypes =
  (typeof SupportUploadFileTypes)[keyof typeof SupportUploadFileTypes]

export type UploadFileSetting = {
  allowed_file_upload_methods: TransferMethod[]
  allowed_upload_methods?: TransferMethod[]
  allowed_file_types: SupportUploadFileTypes[]
  allowed_file_extensions?: string[]
  max_length: number
  number_limits?: number
}

export type VisionSetting = {
  variable_selector: ValueSelector
  detail: Resolution
}

export const WorkflowVersionFilterOptions = {
  all: 'all',
  onlyYours: 'onlyYours',
} as const

export type WorkflowVersionFilterOptions =
  (typeof WorkflowVersionFilterOptions)[keyof typeof WorkflowVersionFilterOptions]

export const VersionHistoryContextMenuOptions = {
  restore: 'restore',
  edit: 'edit',
  delete: 'delete',
  exportDSL: 'exportDSL',
  copyId: 'copyId',
} as const

export type VersionHistoryContextMenuOptions =
  (typeof VersionHistoryContextMenuOptions)[keyof typeof VersionHistoryContextMenuOptions]

export type ChildNodeTypeCount = {
  [key: string]: number
}

const TRIGGER_NODE_TYPES = [
  BlockEnum.TriggerSchedule,
  BlockEnum.TriggerWebhook,
  BlockEnum.TriggerPlugin,
] as const

// Type-safe trigger node type extracted from TRIGGER_NODE_TYPES array
export type TriggerNodeType = (typeof TRIGGER_NODE_TYPES)[number]

export function isTriggerNode(nodeType: BlockEnum): boolean {
  return TRIGGER_NODE_TYPES.includes(nodeType as any)
}

export type Block = {
  classification?: string
  type: BlockEnum
  title: string
  description?: string
}
