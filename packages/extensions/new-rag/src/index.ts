import type { DifyWebExtension } from '@dify/web-sdk/extensions'
import { agentAccessErrorCode } from './agent-access/agent-access'
import {
  ChatCitationKnowledgeFsActionSlot,
  DatasetsCardMenuTopSlot,
  DatasetsListRootSlot,
  McpAuthorizeKnowledgeConsentSlot,
} from './slots'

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
