'use client'

import type {
  KnowledgeBasesConsentAnswer,
  KnowledgeBasesConsentResponse,
} from '@dify/contracts/api/console/mcp/types.gen'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { agentAccessErrorCode, rejectedKnowledgeBaseIds } from './agent-access/agent-access'
import { useKnowledgeBaseOptions } from './agent-access/knowledge-base-options'
import { KnowledgeBasePicker } from './agent-access/knowledge-base-picker'

const ERROR_COPY = {
  knowledge_base_agent_access_blocked: 'agents.errorBlocked',
  invalid_knowledge_bases: 'agents.errorKnowledgeBases',
} as const

type KnowledgeBaseErrorCode = keyof typeof ERROR_COPY

const isKnowledgeBaseErrorCode = (code: string): code is KnowledgeBaseErrorCode =>
  Object.hasOwn(ERROR_COPY, code)

function knowledgeBaseErrorCode(error: unknown): KnowledgeBaseErrorCode | undefined {
  const code = agentAccessErrorCode(error)
  if (code === undefined) return undefined
  return isKnowledgeBaseErrorCode(code) ? code : undefined
}

type Props = {
  data: KnowledgeBasesConsentResponse
  value: KnowledgeBasesConsentAnswer | undefined
  onChange: (value: KnowledgeBasesConsentAnswer | undefined) => void
  disabled: boolean
  error: unknown
}

/** The knowledge server's consent section: the bases an agent may read. No base chosen blocks Allow. */
export function KnowledgeBaseConsent({ data, value, onChange, disabled, error }: Props) {
  const { t } = useTranslation(['knowledgeSpace'])
  const knowledgeBases = useKnowledgeBaseOptions(data.agent_access_enabled)

  if (!data.agent_access_enabled) {
    return (
      <p
        role="alert"
        className="rounded-lg bg-state-warning-hover px-3 py-2 body-xs-regular text-text-warning"
      >
        {t(($) => $['agents.workspaceDisabled'])}
      </p>
    )
  }

  const errorCode = knowledgeBaseErrorCode(error)
  const rejectedNames = rejectedKnowledgeBaseIds(error)
    .map((id) => knowledgeBases.options.find((option) => option.id === id)?.name ?? id)
    .join(', ')

  return (
    <>
      <div className="flex flex-col gap-1">
        <span className="system-sm-medium text-text-secondary">
          {t(($) => $['agents.chooseKnowledgeBases'])}
        </span>
        {knowledgeBases.query.isPending ? (
          <LoadingPlaceholder className="h-16" />
        ) : (
          <KnowledgeBasePicker
            blocked={new Set(data.blocked_knowledge_base_ids)}
            disabled={disabled}
            hasMore={knowledgeBases.query.hasNextPage}
            loadingMore={knowledgeBases.query.isFetchingNextPage}
            onLoadMore={() => void knowledgeBases.query.fetchNextPage()}
            options={knowledgeBases.options}
            value={value?.knowledge_base_ids ?? []}
            onChange={(ids) => onChange(ids.length > 0 ? { knowledge_base_ids: ids } : undefined)}
          />
        )}
      </div>
      {errorCode && (
        <p role="alert" className="body-xs-regular text-text-destructive">
          {t(($) => $[ERROR_COPY[errorCode]], { names: rejectedNames })}
        </p>
      )}
      <p className="system-xs-regular text-text-tertiary">
        {t(($) => $['agents.authorizeFootnote'])}
      </p>
    </>
  )
}

/** Whether this section names the refusal of a decision, so the page adds no generic error. */
KnowledgeBaseConsent.explains = (error: unknown) => knowledgeBaseErrorCode(error) !== undefined
