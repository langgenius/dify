import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { getAgentDetailPath } from '@/features/agent-v2/agent-detail/routes'

const layoutClassName = 'min-w-0 flex-1 px-3'

export function EditInConsoleLink({ agentId }: { agentId: string }) {
  const { t } = useTranslation(['workflowAgent'])
  const label = t(($) => $['nodes.agent.roster.editInConsole'], { ns: 'workflowAgent' })

  return (
    <Link
      className={cn(buttonVariants(), layoutClassName)}
      to={getAgentDetailPath(agentId, 'configure')}
      target="_blank"
      rel="noopener noreferrer"
    >
      <span aria-hidden className="i-ri-external-link-line size-4 shrink-0" />
      <span className="truncate" title={label}>
        {label}
      </span>
    </Link>
  )
}
