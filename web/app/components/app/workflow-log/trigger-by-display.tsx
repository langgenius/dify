'use client'

import type { TFunction } from 'i18next'
import type { TriggerMetadata } from '@/models/log'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import BlockIcon from '@/app/components/workflow/block-icon'
import { BlockEnum } from '@/app/components/workflow/types'
import { WorkflowRunTriggeredFrom } from '@/models/log'

type TriggerByDisplayProps = {
  triggeredFrom: WorkflowRunTriggeredFrom
  className?: string
  showText?: boolean
  triggerMetadata?: TriggerMetadata
}

const getTriggerDisplayName = (
  triggeredFrom: WorkflowRunTriggeredFrom,
  t: TFunction<['appLog']>,
) => {
  const nameMap: Record<WorkflowRunTriggeredFrom, string> = {
    debugging: t(($) => $['triggerBy.debugging'], { ns: 'appLog' }),
    'app-run': t(($) => $['triggerBy.appRun'], { ns: 'appLog' }),
    webhook: t(($) => $['triggerBy.webhook'], { ns: 'appLog' }),
    schedule: t(($) => $['triggerBy.schedule'], { ns: 'appLog' }),
    plugin: t(($) => $['triggerBy.plugin'], { ns: 'appLog' }),
    'rag-pipeline-run': t(($) => $['triggerBy.ragPipelineRun'], { ns: 'appLog' }),
    'rag-pipeline-debugging': t(($) => $['triggerBy.ragPipelineDebugging'], { ns: 'appLog' }),
  }

  return nameMap[triggeredFrom] || triggeredFrom
}

const getTriggerIcon = (
  triggeredFrom: WorkflowRunTriggeredFrom,
  metadata: TriggerMetadata | undefined,
) => {
  switch (triggeredFrom) {
    case 'webhook':
      return (
        <div className="rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-blue-blue-500 p-1 shadow-md">
          <span
            aria-hidden
            className="i-custom-vender-workflow-webhook-line size-4 text-text-primary-on-surface"
          />
        </div>
      )
    case 'schedule':
      return (
        <div className="rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-violet-violet-500 p-1 shadow-md">
          <span
            aria-hidden
            className="i-custom-vender-workflow-schedule size-4 text-text-primary-on-surface"
          />
        </div>
      )
    case 'plugin':
      return (
        <BlockIcon
          type={BlockEnum.TriggerPlugin}
          size="md"
          toolIcon={metadata?.icon || metadata?.icon_dark || undefined}
          toolIconDark={metadata?.icon_dark || undefined}
        />
      )
    case 'debugging':
      return (
        <div className="rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-blue-blue-500 p-1 shadow-md">
          <span
            aria-hidden
            className="i-custom-vender-workflow-code size-4 text-text-primary-on-surface"
          />
        </div>
      )
    case 'rag-pipeline-run':
    case 'rag-pipeline-debugging':
      return (
        <div className="rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-green-green-500 p-1 shadow-md">
          <span
            aria-hidden
            className="i-custom-vender-workflow-knowledge-retrieval size-4 text-text-primary-on-surface"
          />
        </div>
      )
    case 'app-run':
    default:
      // For user input types (app-run, etc.), use webapp icon
      return (
        <div className="rounded-lg border-[0.5px] border-divider-subtle bg-util-colors-blue-brand-blue-brand-500 p-1 shadow-md">
          <span
            aria-hidden
            className="i-custom-vender-workflow-window-cursor size-4 text-text-primary-on-surface"
          />
        </div>
      )
  }
}

const TriggerByDisplay = ({
  triggeredFrom,
  className = '',
  showText = true,
  triggerMetadata,
}: TriggerByDisplayProps) => {
  const { t } = useTranslation(['appLog'])

  const eventName =
    triggeredFrom === WorkflowRunTriggeredFrom.PLUGIN ? triggerMetadata?.event_name : undefined
  const label = (
    <span className="line-clamp-2 system-sm-regular text-text-secondary">
      {eventName || getTriggerDisplayName(triggeredFrom, t)}
    </span>
  )
  const icon = getTriggerIcon(triggeredFrom, triggerMetadata)

  return (
    <div className={`flex items-center gap-1.5 ${className}`}>
      <div className="flex shrink-0 items-center justify-center">{icon}</div>
      {showText &&
        (eventName ? (
          <Tooltip>
            <TooltipTrigger render={label} />
            <TooltipContent>{eventName}</TooltipContent>
          </Tooltip>
        ) : (
          label
        ))}
    </div>
  )
}

export default TriggerByDisplay
