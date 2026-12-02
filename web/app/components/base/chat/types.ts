import type {
  AgentToolActivity,
  ToolCallLimitMetadata,
} from '@dify/contracts/api/console/agent/types.gen'
import type { IChatItem } from '@/app/components/base/chat/chat/type'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { WorkflowRunningStatus } from '@/app/components/workflow/types'
import type { AgentConfig } from '@/models/debug'
import type { ModelConfig } from '@/types/app'
import type {
  HumanInputFilledFormData,
  HumanInputFormData,
  NodeTracing,
  WorkflowPausedResponse,
} from '@/types/workflow'

export type { Inputs } from '@/models/debug'

export { TransferMethod } from '@/types/app'

export type EnableType = {
  enabled: boolean
}

export type ChatConfig = Omit<ModelConfig, 'model' | 'system_parameters' | 'agent_mode'> & {
  agent_mode: Pick<AgentConfig, 'enabled' | 'tools'> & { strategy?: AgentConfig['strategy'] }
  supportAnnotation?: boolean
  appId?: string
  questionEditEnable?: boolean
  supportFeedback?: boolean
  supportCitationHitInfo?: boolean
  system_parameters?: {
    audio_file_size_limit: number
    file_size_limit: number
    image_file_size_limit: number
    video_file_size_limit: number
    workflow_file_upload_limit: number
  }
  more_like_this: {
    enabled: boolean
  }
}

export type WorkflowProcess = {
  status: WorkflowRunningStatus
  tracing: NodeTracing[]
  pauseReasons?: WorkflowPausedResponse['data']['reasons']
  error?: string
  expand?: boolean // for UI
  resultText?: string
  files?: FileEntity[]
  humanInputFormDataList?: HumanInputFormData[]
  humanInputFilledFormDataList?: HumanInputFilledFormData[]
}

export type WorkflowAgentToolActivityStatus = AgentToolActivity['status']

export type WorkflowAgentToolActivity = {
  id: string
  node_id: string
  node_execution_id: string
  label: string
  status: WorkflowAgentToolActivityStatus
  error: string | null
  data: {
    tool_call_id: string
    tool_name: string
    tool_input: string
    tool_output: string
    node_title: string
    call_limit?: ToolCallLimitMetadata | null
  }
}

export type ChatItem = IChatItem & {
  isError?: boolean
  /** The server's reason for a failed answer, shown in place of the generic failure text. */
  errorMessage?: string
  workflowProcess?: WorkflowProcess
  workflowAgentActivities?: WorkflowAgentToolActivity[]
  conversationId?: string
  allFiles?: FileEntity[]
}

export type ChatItemInTree = {
  children?: ChatItemInTree[]
} & ChatItem

export type OnSend = {
  (message: string, files?: FileEntity[]): void | boolean | Promise<void | boolean>
  (
    message: string,
    files: FileEntity[] | undefined,
    isRegenerate: boolean,
    lastAnswer?: ChatItem | null,
  ): void | boolean | Promise<void | boolean>
}

export type OnRegenerate = (
  chatItem: ChatItem,
  editedQuestion?: { message: string; files?: FileEntity[] },
) => void

export type Callback = {
  onSuccess: () => void
}

export type Feedback = {
  rating: 'like' | 'dislike' | null
  content?: string | null
}

export type OnFeedback = (messageId: string, feedback: Feedback) => Promise<void>
