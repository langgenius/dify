import type {
  ToolParameter as ContractToolParameter,
  DatasourceProviderType,
  ToolProviderType,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { Variable, VarType } from '@/app/components/workflow/types'

type LocalizedText<T = string> = {
  en_US: T
  zh_Hans: T
  [key: string]: T
}

export const AuthType = {
  none: 'none',
  apiKey: 'api_key', // backward compatibility
  apiKeyHeader: 'api_key_header',
  apiKeyQuery: 'api_key_query',
} as const

export type AuthType = (typeof AuthType)[keyof typeof AuthType]

export const AuthHeaderPrefix = {
  basic: 'basic',
  bearer: 'bearer',
  custom: 'custom',
} as const

export type AuthHeaderPrefix = (typeof AuthHeaderPrefix)[keyof typeof AuthHeaderPrefix]

export type Credential = {
  auth_type: AuthType
  api_key_header?: string
  api_key_value?: string
  api_key_header_prefix?: AuthHeaderPrefix
  api_key_query_param?: string
}

export const CollectionType = {
  all: 'all',
  builtIn: 'builtin',
  custom: 'api',
  model: 'model',
  workflow: 'workflow',
  mcp: 'mcp',
  datasource: 'datasource',
  trigger: 'trigger',
} as const

export type CollectionType = (typeof CollectionType)[keyof typeof CollectionType]

export type CollectionProviderType = CollectionType | DatasourceProviderType | ToolProviderType

export type Emoji = {
  background: string
  content: string
}

export type Collection = {
  id: string
  name: string
  author: string
  description: LocalizedText
  icon: string | Emoji
  icon_dark?: string | Emoji
  label: LocalizedText
  type: CollectionProviderType
  team_credentials: Record<string, any>
  is_team_authorization: boolean
  allow_delete: boolean
  labels: string[]
  tools?: Tool[]
  plugin_id?: string
  letter?: string
  // MCP Server
  server_url?: string
  updated_at?: number
  server_identifier?: string
  timeout?: number
  sse_read_timeout?: number
  headers?: Record<string, string>
  masked_headers?: Record<string, string>
  is_authorized?: boolean
  provider?: string
  credential_id?: string
  is_dynamic_registration?: boolean
  authentication?: {
    client_id?: string
    client_secret?: string
  }
  configuration?: {
    timeout?: number
    sse_read_timeout?: number
  }
  // M3 — user-identity forwarding (MCP). Single selector now drives both
  // "is forwarding on?" and "which mechanism to use?". Pre-collapse builds
  // also sent a redundant `forward_user_identity` boolean; the api dropped
  // it, so the field is gone here too.
  identity_mode?: 'off' | 'idp_token'
  // Workflow
  workflow_app_id?: string
}

export type ToolParameterShowOnCondition = {
  variable: string
  value: string
}

export type ToolParameter = {
  name: string
  label: LocalizedText
  human_description: LocalizedText
  type: string
  form: string
  llm_description: string
  required: boolean
  multiple: boolean
  default?: ContractToolParameter['default']
  options?: {
    label: LocalizedText
    value: string
    show_on?: ToolParameterShowOnCondition[]
  }[]
  /** Reset this parameter when any listed sibling parameter changes. */
  reset_on_change?: string[]
  /** Plugin YAML `show_on`: AND-joined sibling param equality conditions. Empty/missing means always show. */
  show_on?: ToolParameterShowOnCondition[]
  min?: number
  max?: number
}

type TriggerParameter = {
  name: string
  label: LocalizedText
  human_description: LocalizedText
  type: string
  form: string
  llm_description: string
  required: boolean
  multiple: boolean
  default: string
  options?: {
    label: LocalizedText
    value: string
  }[]
}

// Action
export type Event = {
  name: string
  author: string
  label: LocalizedText
  description: LocalizedText
  parameters: TriggerParameter[]
  labels: string[]
  output_schema: Record<string, any>
}

export type Tool = {
  name: string
  author: string
  label: LocalizedText
  description: any
  parameters: ToolParameter[]
  labels: string[]
  output_schema: Record<string, any>
}

export type ToolCredential = {
  name: string
  label: LocalizedText
  help: LocalizedText | null
  placeholder: LocalizedText
  type: string
  required: boolean
  default: string
  options?: {
    label: LocalizedText
    value: string
    show_on?: ToolParameterShowOnCondition[]
  }[]
  show_on?: ToolParameterShowOnCondition[]
}

export type CustomCollectionBackend = {
  provider: string
  original_provider?: string
  credentials: Credential
  icon: Emoji
  schema_type: string
  schema: string
  privacy_policy: string
  custom_disclaimer: string
  tools?: CustomParamSchema[]
  labels: string[]
}

type ParamItem = {
  name: string
  label: LocalizedText
  human_description: LocalizedText
  llm_description: string
  type: string
  form: string
  required: boolean
  default?: ContractToolParameter['default']
  min?: number
  max?: number
  options?: {
    label: LocalizedText
    value: string
  }[]
}

export type CustomParamSchema = {
  operation_id: string // name
  summary: string
  server_url: string
  method: string
  parameters: ParamItem[]
}

export type WorkflowToolProviderParameter = {
  name: string
  form: string
  description: string
  required?: boolean
  type?: string
}

export type WorkflowToolOutputSource = {
  nodeId: string
  nodeTitle: string
  outputIndex: number
}

export type WorkflowToolOutputVariable = Variable & {
  source?: WorkflowToolOutputSource
}

export type WorkflowToolProviderOutputParameter = {
  name: string
  description: string
  type?: VarType
  source?: WorkflowToolOutputSource
  reserved?: boolean
}

export type WorkflowToolProviderOutputSchema = {
  type: string
  properties: Record<
    string,
    {
      type: string
      description: string
    }
  >
}

export type WorkflowToolProviderRequest = {
  name: string
  label: string
  icon: Emoji
  description: string
  parameters: WorkflowToolProviderParameter[]
  labels: string[]
  privacy_policy: string
}

export type WorkflowToolProviderResponse = {
  workflow_app_id: string
  workflow_tool_id: string
  label: string
  name: string
  icon: Emoji
  description: string
  synced: boolean
  tool: {
    author: string
    name: string
    label: LocalizedText
    description: LocalizedText
    labels: string[]
    parameters: ParamItem[]
    output_schema: WorkflowToolProviderOutputSchema
  }
  privacy_policy: string
}

export type MCPServerDetail = {
  id: string
  server_code: string
  description: string
  status: string
  parameters?: Record<string, string>
  headers?: Record<string, string>
}

export const MCPAuthMethod = {
  authentication: 'authentication',
  headers: 'headers',
  configurations: 'configurations',
} as const

export type MCPAuthMethod = (typeof MCPAuthMethod)[keyof typeof MCPAuthMethod]
