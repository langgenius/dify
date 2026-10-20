import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  ApiKeyCreateAction,
  ApiKeyDialogContent,
} from '@/app/components/api-key/api-key-dialog-content'
import { ApiKeyListContent } from '@/app/components/api-key/api-key-list-content'
import { CreatedApiKeyDialog } from '@/app/components/api-key/created-api-key-dialog'
import { consoleQuery } from '@/service/console'

type AgentApiKeyDialogContentProps = {
  agentId: string
  canManage: boolean
  isCreating: boolean
  isDeleting: boolean
  createdKey: string | undefined
  onCreate: (onSuccess: () => void) => void
  onDelete: (keyId: string, onSuccess: () => void) => void
}

export function AgentApiKeyDialogContent(props: AgentApiKeyDialogContentProps) {
  const { t } = useTranslation(['appApi'])
  const keys = useQuery(
    consoleQuery.agent.byAgentId.apiKeys.get.queryOptions({
      input: { params: { agent_id: props.agentId } },
      enabled: false,
    }),
  )
  return (
    <ApiKeyDialogContent
      allowCopy
      closeDisabled={props.isCreating || props.isDeleting}
      limitDescription={
        keys.data && t(($) => $['apiKeyModal.keyLimit'], { limit: keys.data.max_keys })
      }
    >
      <AgentApiKeys {...props} />
    </ApiKeyDialogContent>
  )
}

function AgentApiKeys({
  agentId,
  canManage,
  isCreating,
  isDeleting,
  createdKey,
  onCreate,
  onDelete,
}: AgentApiKeyDialogContentProps) {
  const keys = useSuspenseQuery(
    consoleQuery.agent.byAgentId.apiKeys.get.queryOptions({
      input: { params: { agent_id: agentId } },
      refetchOnMount: 'always',
    }),
  )
  const [createdOpen, setCreatedOpen] = useState(false)
  const createButtonRef = useRef<HTMLButtonElement>(null)
  const atLimit = keys.data.data.length >= keys.data.max_keys
  return (
    <ApiKeyListContent
      apiKeys={keys.data.data}
      canManage={canManage}
      allowCopy
      isDeleting={isDeleting}
      isFetching={keys.isFetching}
      isError={keys.isError}
      onRetry={() => {
        void keys.refetch()
      }}
      onDelete={onDelete}
      finalFocus={createButtonRef}
    >
      <ApiKeyCreateAction
        ref={createButtonRef}
        atLimit={atLimit}
        disabled={!canManage || keys.isError}
        focusableWhenDisabled={canManage}
        loading={isCreating}
        onClick={() => onCreate(() => setCreatedOpen(true))}
      />
      <CreatedApiKeyDialog
        open={createdOpen}
        onOpenChange={setCreatedOpen}
        value={createdKey}
        finalFocus={createButtonRef}
      />
    </ApiKeyListContent>
  )
}
