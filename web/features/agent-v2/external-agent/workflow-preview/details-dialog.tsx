import {
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { toExternalAgentOverview } from '../model'
import { ExternalAgentOverviewContent } from '../overview/content'
import { ExternalAgentIdentity } from '../overview/identity'

export function ExternalAgentDetailsDialogContent({ agentId }: { agentId: string }) {
  const { t } = useTranslation(['agentRoster', 'common'])
  return (
    <DialogContent className="max-h-[calc(100dvh-4rem)] w-320 overflow-hidden">
      <DialogHeader>
        <DialogTitle>{t(($) => $['external.connection.details'])}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <Separator decorative />
      <DialogBody className="flex flex-col">
        <ExternalAgentDetails agentId={agentId} />
      </DialogBody>
    </DialogContent>
  )
}

function ExternalAgentDetails({ agentId }: { agentId: string }) {
  const { t } = useTranslation(['agentRoster'])
  const query = useQuery(
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input: { params: { agent_id: agentId } },
      select: toExternalAgentOverview,
    }),
  )
  if (query.isPending) return <LoadingPlaceholder className="h-60" />
  if (query.isError)
    return (
      <p role="status" className="system-sm-regular text-text-tertiary">
        {t(($) => $['external.workflow.detailUnavailable'])}
      </p>
    )
  const overview = query.data
  return (
    <>
      <div className="flex shrink-0 items-center gap-4 pt-3 pb-6">
        <ExternalAgentIdentity agent={overview.agent} heading="h2" />
      </div>
      <div
        data-external-agent-overview-scroll
        className="@container/external-agent isolate -mx-6 min-h-0 flex-1 overflow-x-hidden overflow-y-auto"
      >
        <ExternalAgentOverviewContent overview={overview} readOnly />
      </div>
    </>
  )
}
