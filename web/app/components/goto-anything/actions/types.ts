import type { AgentAppPartial } from '@dify/contracts/api/console/agent/types.gen'
import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { DatasetListItemResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { SkillResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { keepPreviousData } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import type { TypeWithI18N } from '@/app/components/base/form/types'
import type { Plugin } from '@/app/components/plugins/types'
import type { CommonNodeType } from '@/app/components/workflow/types'

type SearchResultType =
  | 'app'
  | 'knowledge'
  | 'plugin'
  | 'skill'
  | 'agent'
  | 'workflow-node'
  | 'command'

type BaseSearchResult<T> = {
  id: string
  title: string
  description?: string
  type: SearchResultType
  path?: string
  icon?: ReactNode
  data: T
}

export type AppSearchResult = {
  type: 'app'
} & BaseSearchResult<AppPartial>

export type PluginSearchResult = {
  type: 'plugin'
} & BaseSearchResult<Plugin>

export type KnowledgeSearchResult = {
  type: 'knowledge'
} & BaseSearchResult<DatasetListItemResponse>

export type SkillSearchResult = {
  type: 'skill'
} & BaseSearchResult<SkillResponse>

export type AgentSearchResult = {
  type: 'agent'
} & BaseSearchResult<AgentAppPartial>

type WorkflowNodeSearchResult = {
  type: 'workflow-node'
  metadata?: {
    nodeId: string
    nodeData: CommonNodeType
  }
} & BaseSearchResult<CommonNodeType>

export type CommandSearchResult = {
  type: 'command'
} & BaseSearchResult<{ command: string; args?: Record<string, unknown> }>

export type SearchResult =
  | AppSearchResult
  | PluginSearchResult
  | KnowledgeSearchResult
  | SkillSearchResult
  | AgentSearchResult
  | WorkflowNodeSearchResult
  | CommandSearchResult

type ActionItemBase = {
  key: '@app' | '@knowledge' | '@plugin' | '@skill' | '@agents' | '@node' | '/'
  shortcut: string
  title: string | TypeWithI18N
  description: string
  matches?: (query: string) => boolean
  action?: (data: SearchResult) => void
}

type RemoteActionItem = ActionItemBase & {
  source: 'remote'
}

type LocalActionItem = ActionItemBase & {
  source: 'local'
  search: (query: string, searchTerm: string, locale?: string) => SearchResult[]
}

export type ActionItem = RemoteActionItem | LocalActionItem

export type SearchQueryOptions = {
  enabled?: boolean
  placeholderData?: typeof keepPreviousData
}
