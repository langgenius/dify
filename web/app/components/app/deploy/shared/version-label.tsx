'use client'

import type { WorkflowVersion } from '@dify/contracts/enterprise-app-deploy/types.gen'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useTranslation } from 'react-i18next'
import { getWorkflowVersionName } from '@/app/components/workflow/utils/version'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'

export function VersionLabel({
  version,
  versionsBehind,
  isLatest,
}: {
  version?: WorkflowVersion
  versionsBehind?: number
  isLatest?: boolean
}) {
  const { t } = useTranslation(['deployments', 'workflow', 'workflowHistory'])
  const { formatTimeFromNow } = useFormatTimeFromNow()

  if (!version) return <span className="text-text-quaternary">--</span>

  const name = getWorkflowVersionName(
    version,
    t(($) => $['versionHistory.defaultName'], { ns: 'workflowHistory' }),
  )
  const description = version.marked_comment
  const publishedAt = version.created_at === undefined ? undefined : version.created_at * 1000
  const publishedBy = version.created_by?.name
  const latest = isLatest ?? versionsBehind === 0
  const behind = versionsBehind !== undefined && versionsBehind > 0 ? versionsBehind : undefined
  const versionsBehindLabel =
    behind === undefined ? '' : t(($) => $['studio.versionsBehind'], { count: behind })

  return (
    <div className="flex min-w-0 items-center gap-1">
      <Popover>
        <PopoverTrigger
          openOnHover
          delay={300}
          closeDelay={200}
          render={
            <button
              type="button"
              className="min-h-6 min-w-0 cursor-help truncate rounded-sm border-b border-dotted border-text-quaternary system-md-medium text-text-secondary outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            >
              {name}
            </button>
          }
        />
        <PopoverContent
          side="top"
          className="w-74 max-w-[calc(100vw-32px)] border-0 bg-components-tooltip-bg px-4 py-3.5 text-start inset-ring-[0.5px] inset-ring-components-panel-border backdrop-blur-[5px]"
        >
          <div className="flex flex-col gap-1">
            <PopoverTitle className="system-sm-semibold text-text-secondary">{name}</PopoverTitle>
            {publishedAt !== undefined && publishedBy && (
              <p className="system-xs-regular whitespace-nowrap text-text-tertiary">
                {t(($) => $['common.publishedBy'], {
                  ns: 'workflow',
                  time: formatTimeFromNow(publishedAt),
                  author: publishedBy,
                })}
              </p>
            )}
            {description && (
              <>
                <span className="my-1 h-px w-4 bg-divider-regular" />
                <PopoverDescription className="system-xs-regular text-text-tertiary">
                  {description}
                </PopoverDescription>
              </>
            )}
          </div>
        </PopoverContent>
      </Popover>
      {latest && (
        <span className="inline-flex h-4.5 shrink-0 items-center rounded-[5px] border border-text-accent bg-components-badge-bg-dimm px-1 system-2xs-medium-uppercase text-text-accent">
          {t(($) => $['overview.chip.latest'])}
        </span>
      )}
      {behind !== undefined && (
        <Tooltip>
          <TooltipTrigger
            render={
              <button
                type="button"
                aria-label={versionsBehindLabel}
                className="inline-flex min-h-6 min-w-6 shrink-0 cursor-default items-center justify-center rounded-[5px] border border-util-colors-orange-orange-500 px-1 system-2xs-medium text-util-colors-orange-orange-700 outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              >
                <span aria-hidden className="i-ri-arrow-up-line size-3" />
                {behind}
              </button>
            }
          />
          <TooltipContent>{versionsBehindLabel}</TooltipContent>
        </Tooltip>
      )}
    </div>
  )
}
