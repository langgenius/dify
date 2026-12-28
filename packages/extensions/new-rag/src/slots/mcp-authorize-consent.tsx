import type {
  KnowledgeBasesConsentAnswer,
  McpAuthorizationResponse,
} from '@dify/contracts/api/console/mcp/types.gen'
import { KnowledgeBaseConsent } from '../knowledge-base-consent'

export function McpAuthorizeKnowledgeConsentSlot(props: {
  data: NonNullable<McpAuthorizationResponse['knowledge_bases']>
  value: KnowledgeBasesConsentAnswer | undefined
  onChange: (value: KnowledgeBasesConsentAnswer | undefined) => void
  disabled: boolean
  error: unknown
}) {
  return <KnowledgeBaseConsent {...props} />
}
