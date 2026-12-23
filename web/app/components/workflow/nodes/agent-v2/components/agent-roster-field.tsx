import type { AgentAppDetailWithSite } from '@dify/contracts/api/console/agent/types.gen'
import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { DialogTriggerProps } from '@langgenius/dify-ui/dialog'
import type { ComponentProps } from 'react'
import type { AgentDetailError } from '../types'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { WorkflowAgentSelectorContent } from '@/app/components/workflow/block-selector/workflow-agent-selector'

type SelectorContentProps = ComponentProps<typeof WorkflowAgentSelectorContent>
type AgentCardSummary = NonNullable<AppIconProps['icon']> & {
  name: string
  role?: AgentAppDetailWithSite['role']
}

function InlineSetupAvatar() {
  return (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-background-default-burn">
      <span
        aria-hidden
        className="i-custom-vender-agent-v2-configure h-3.5 w-3 text-text-tertiary"
      />
    </span>
  )
}

function AgentCardIdentity({
  agent,
  isInlineSetup,
  isPlanDisabled = false,
}: {
  agent?: AgentCardSummary
  isInlineSetup: boolean
  isPlanDisabled?: boolean
}) {
  const { t } = useTranslation(['workflowAgent', 'app'])

  if (isInlineSetup) {
    return (
      <>
        <InlineSetupAvatar />
        <span className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
          <span className="truncate system-sm-medium text-text-secondary">
            {t(($) => $['nodes.agent.roster.inlineSetup.name'], { ns: 'workflowAgent' })}
          </span>
          <span className="truncate system-xs-regular text-text-tertiary">
            {t(($) => $['nodes.agent.roster.inlineSetup.type'], { ns: 'workflowAgent' })}
          </span>
        </span>
      </>
    )
  }

  if (!agent) return null

  return (
    <>
      <AppIcon size="small" icon={agent} className={isPlanDisabled ? 'opacity-60' : undefined} />
      <span className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
        <span
          className={cn(
            'truncate system-sm-medium',
            isPlanDisabled ? 'text-text-tertiary' : 'text-text-secondary',
          )}
        >
          {agent.name}
        </span>
        {isPlanDisabled ? (
          <span className="flex items-center gap-1 system-xs-regular text-text-tertiary">
            <span aria-hidden className="i-ri-lock-line size-3 shrink-0" />
            {t(($) => $['studio.planLocked.status'], { ns: 'app' })}
          </span>
        ) : (
          <span className="truncate system-xs-regular text-text-tertiary">{agent.role}</span>
        )}
      </span>
    </>
  )
}

function AgentCardLoading() {
  return (
    <>
      <Skeleton className="size-8 rounded-lg" />
      <span className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
        <SkeletonText className="w-24 system-sm-medium" />
        <SkeletonText className="w-16 system-xs-regular" />
      </span>
    </>
  )
}

export type AgentRosterFieldProps = {
  agent?: AgentAppDetailWithSite
  planDisabledAgent?: AgentCardSummary
  agentId?: string
  canOpenPanel?: boolean
  readOnly?: boolean
  error?: AgentDetailError
  isLoading?: boolean
  isInlineSetup?: boolean
  isRetrying?: ButtonProps['loading']
  isPending?: ButtonProps['loading']
  panelHandle?: DialogTriggerProps['handle']
  onChange: SelectorContentProps['onSelect']
  onSelectExternal?: SelectorContentProps['onSelectExternal']
  onRetry?: ButtonProps['onClick']
  onStartFromScratch?: SelectorContentProps['onStartFromScratch']
}

export function AgentRosterField({
  agent,
  planDisabledAgent,
  agentId,
  canOpenPanel = true,
  readOnly = false,
  error,
  isPending = false,
  isLoading = false,
  isInlineSetup = false,
  isRetrying = false,
  panelHandle,
  onChange,
  onSelectExternal,
  onRetry,
  onStartFromScratch,
}: AgentRosterFieldProps) {
  const { t } = useTranslation(['common', 'workflow', 'workflowAgent', 'agentRoster'])
  const labelId = useId()
  const [pickerOpen, setPickerOpen] = useState(false)
  const isUnavailable = error?.kind === 'unavailable'
  const triggerName = isInlineSetup
    ? t(($) => $['nodes.agent.roster.inlineSetup.name'], { ns: 'workflowAgent' })
    : (agent?.name ?? '')
  const rosterRequiredMessage = t(($) => $['errorMsg.fieldRequired'], {
    ns: 'workflow',
    field: t(($) => $['nodes.agent.roster.label'], { ns: 'workflow' }),
  })

  return (
    <div role="group" aria-labelledby={labelId} className="grid min-w-0 gap-1 px-4 py-2">
      <div className="flex h-6 items-center gap-2">
        <span
          id={labelId}
          className="min-w-0 flex-1 py-1 system-sm-semibold-uppercase text-text-secondary"
        >
          {t(($) => $['nodes.agent.roster.label'], { ns: 'workflow' })}
        </span>
        {!readOnly && (
          <Popover open={pickerOpen} onOpenChange={setPickerOpen}>
            <PopoverTrigger
              render={
                <Button
                  variant="ghost"
                  size="sm"
                  loading={isPending}
                  className="shrink-0 text-text-tertiary data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
                />
              }
            >
              {t(($) => $['nodes.agent.roster.change'], { ns: 'workflowAgent' })}
            </PopoverTrigger>
            <PopoverContent
              align="start"
              className="w-92 max-w-[calc(100vw-2rem)] overflow-visible"
            >
              <PopoverTitle className="sr-only">
                {t(($) => $['roster.nodeSelector.dialogLabel'], { ns: 'agentRoster' })}
              </PopoverTitle>
              <WorkflowAgentSelectorContent
                onSelect={onChange}
                onSelectExternal={onSelectExternal}
                onStartFromScratch={onStartFromScratch}
                onRequestClose={() => setPickerOpen(false)}
              />
            </PopoverContent>
          </Popover>
        )}
      </div>
      {planDisabledAgent ? (
        <div
          role="group"
          aria-disabled
          className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3"
        >
          <AgentCardIdentity agent={planDisabledAgent} isInlineSetup={false} isPlanDisabled />
        </div>
      ) : error ? (
        <div
          role="alert"
          className={cn(
            'flex min-h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] bg-components-panel-on-panel-item-bg p-2 text-start shadow-xs shadow-shadow-shadow-3',
            isUnavailable
              ? 'border-components-panel-border ps-3 text-text-warning'
              : 'border-state-destructive-border text-text-destructive',
          )}
        >
          {isUnavailable ? (
            <StatusDot status="warning" />
          ) : (
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-state-destructive-hover">
              <span aria-hidden className="i-ri-error-warning-line size-4" />
            </span>
          )}
          <span className="line-clamp-2 min-w-0 flex-1 system-xs-medium">{error.message}</span>
          {onRetry && (
            <Button
              variant="secondary"
              size="sm"
              className="shrink-0"
              loading={isRetrying}
              onClick={onRetry}
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          )}
        </div>
      ) : isInlineSetup || agent ? (
        canOpenPanel ? (
          <DialogTrigger
            handle={panelHandle}
            aria-label={t(($) => $['nodes.agent.roster.openPanel'], {
              ns: 'workflowAgent',
              name: triggerName,
            })}
            aria-busy={isLoading || undefined}
            className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3 hover:bg-components-panel-on-panel-item-bg-hover"
          >
            {isLoading ? (
              <AgentCardLoading />
            ) : (
              <AgentCardIdentity agent={agent} isInlineSetup={isInlineSetup} />
            )}
            <span className="flex shrink-0 items-center text-text-tertiary">
              <span aria-hidden className="i-ri-arrow-right-line size-4" />
            </span>
          </DialogTrigger>
        ) : (
          <div className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3">
            <AgentCardIdentity agent={agent} isInlineSetup={isInlineSetup} />
          </div>
        )
      ) : isPending || agentId ? (
        <div
          aria-busy="true"
          className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3"
        >
          <AgentCardLoading />
        </div>
      ) : (
        <div className="flex h-13 w-full min-w-0 items-center gap-2 rounded-[10px] border-[0.5px] border-state-destructive-border bg-components-panel-on-panel-item-bg py-2 ps-2 pe-4 text-start shadow-xs shadow-shadow-shadow-3">
          <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-state-destructive-hover text-text-destructive">
            <span aria-hidden className="i-ri-error-warning-line size-4" />
          </span>
          <span className="min-w-0 flex-1 truncate system-sm-medium text-text-destructive">
            {rosterRequiredMessage}
          </span>
        </div>
      )}
    </div>
  )
}
