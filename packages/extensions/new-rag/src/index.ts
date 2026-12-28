import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import type { ComponentProps } from 'react'
import { createElement, lazy, Suspense } from 'react'
import { agentAccessErrorCode } from './agent-access/agent-access'
import { DatasetsCardMenuTopSlot } from './slots/card-menu-top'
import { ChatCitationKnowledgeFsActionSlot } from './slots/citation-action'

const LazyDatasetsListRootSlot = lazy(() =>
  import('./slots/datasets-list-root').then((m) => ({ default: m.DatasetsListRootSlot })),
)
const LazyMcpAuthorizeKnowledgeConsentSlot = lazy(() =>
  import('./slots/mcp-authorize-consent').then((m) => ({
    default: m.McpAuthorizeKnowledgeConsentSlot,
  })),
)

function DatasetsListRootSlot(props: ComponentProps<typeof LazyDatasetsListRootSlot>) {
  return createElement(Suspense, { fallback: null }, createElement(LazyDatasetsListRootSlot, props))
}

function McpAuthorizeKnowledgeConsentSlot(
  props: ComponentProps<typeof LazyMcpAuthorizeKnowledgeConsentSlot>,
) {
  return createElement(
    Suspense,
    { fallback: null },
    createElement(LazyMcpAuthorizeKnowledgeConsentSlot, props),
  )
}

const KNOWLEDGE_CONSENT_ERROR_CODES = new Set([
  'knowledge_base_agent_access_blocked',
  'invalid_knowledge_bases',
])

export const extension: DifyWebExtension = {
  id: 'new-rag',
  explainsMcpAuthorizeError: (error) => {
    const code = agentAccessErrorCode(error)
    return code !== undefined && KNOWLEDGE_CONSENT_ERROR_CODES.has(code)
  },
  slots: {
    'datasets.list.root': DatasetsListRootSlot,
    'datasets.card.menu-top': DatasetsCardMenuTopSlot,
    'chat.citation.knowledge-fs-action': ChatCitationKnowledgeFsActionSlot,
    'mcp.authorize.knowledge-consent': McpAuthorizeKnowledgeConsentSlot,
  },
}
