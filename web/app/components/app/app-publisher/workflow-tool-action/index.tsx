import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { buildIntegrationPath } from '@/app/components/integrations/routes'
import SuggestedAction from '../suggested-action'
import WorkflowToolDisabledReason from './disabled-reason'
import WorkflowToolLoadingStatus from './loading-status'
import WorkflowToolSetupStatus from './setup-status'
import WorkflowToolStateLabel from './state-label'

type WorkflowToolActionProps = {
  disabled: boolean
  isLoading: boolean
  message?: string
  tooltipMessage?: string
  outdated: boolean
  versionOutdated?: boolean
  published: boolean
  onConfigure: () => void
}

const WorkflowToolAction = ({
  disabled,
  isLoading,
  message,
  tooltipMessage,
  outdated,
  versionOutdated = false,
  published,
  onConfigure,
}: WorkflowToolActionProps) => {
  const { t } = useTranslation(['appApi', 'workflow', 'navigation'])
  const disabledReasonId = useId()
  const tooltipReason = disabled ? tooltipMessage : undefined
  const disabledReason = disabled && !tooltipReason ? message : undefined
  const hasDisabledReason = Boolean(disabledReason || tooltipReason)
  const workflowToolLabel = t(($) => $['common.workflowAsTool'], { ns: 'navigation' })

  if (!published || isLoading)
    return (
      <Tooltip disabled={!tooltipReason}>
        <TooltipTrigger render={<div className="w-full rounded-lg" />}>
          <SuggestedAction
            className="flex-1"
            disabled={disabled}
            focusableWhenDisabled={hasDisabledReason}
            aria-describedby={disabledReason ? disabledReasonId : undefined}
            aria-description={tooltipReason}
            description={t(($) => $['common.workflowAsToolDescription'], { ns: 'workflow' })}
            endIcon={
              isLoading ? (
                <WorkflowToolLoadingStatus label={t(($) => $.loading, { ns: 'appApi' })} />
              ) : (
                <WorkflowToolSetupStatus
                  label={t(($) => $['common.configureRequired'], { ns: 'workflow' })}
                />
              )
            }
            icon={<span className="i-ri-hammer-line size-4" />}
            onClick={onConfigure}
          >
            {workflowToolLabel}
          </SuggestedAction>
          {disabledReason && (
            <WorkflowToolDisabledReason id={disabledReasonId} message={disabledReason} />
          )}
        </TooltipTrigger>
        <TooltipContent role="tooltip">{tooltipReason}</TooltipContent>
      </Tooltip>
    )

  const needsUpdate = outdated || versionOutdated
  const configureLabel = needsUpdate
    ? t(($) => $['common.workflowAsToolReconfigure'], { ns: 'workflow' })
    : t(($) => $['common.configure'], { ns: 'workflow' })
  const manageInToolsLabel = t(($) => $['common.manageInTools'], { ns: 'workflow' })
  const stateLabel = outdated
    ? t(($) => $['common.workflowAsToolUpdateNeeded'], { ns: 'workflow' })
    : versionOutdated
      ? t(($) => $['common.workflowAsToolVersionOutdated'], { ns: 'workflow' })
      : t(($) => $['common.workflowAsToolReady'], { ns: 'workflow' })

  return (
    <Tooltip disabled={!tooltipReason}>
      <TooltipTrigger render={<div className="flex w-full flex-col rounded-lg" />}>
        <div className={cn('flex items-start gap-2 p-1', disabled && 'opacity-30')}>
          <span
            aria-hidden
            className="flex size-8 shrink-0 items-center justify-center rounded-lg border-[0.5px] border-divider-regular bg-components-panel-on-panel-item-bg text-text-secondary shadow-xs"
          >
            <span className="i-ri-hammer-line size-4" />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex min-h-7 items-center gap-2 pe-1 pt-1 pb-1">
              <span
                className="min-w-0 flex-1 truncate system-sm-medium text-text-secondary"
                title={workflowToolLabel}
              >
                {workflowToolLabel}
              </span>
              <WorkflowToolStateLabel label={stateLabel} outdated={needsUpdate} />
            </div>
            {needsUpdate && (
              <p className="pe-4 pb-1 system-xs-regular text-text-warning">
                {outdated
                  ? t(($) => $['common.workflowAsToolTip'], { ns: 'workflow' })
                  : t(($) => $['common.workflowAsToolVersionOutdatedTip'], { ns: 'workflow' })}
              </p>
            )}
            <div className="flex items-center gap-1 py-1">
              <Button
                variant="secondary"
                size="sm"
                disabled={disabled}
                focusableWhenDisabled={hasDisabledReason}
                aria-describedby={disabledReason ? disabledReasonId : undefined}
                aria-description={tooltipReason}
                className="gap-1 px-1.5"
                onClick={onConfigure}
              >
                <span aria-hidden className="i-ri-equalizer-2-line size-3.5" />
                {configureLabel}
              </Button>
              {disabled ? (
                <button
                  type="button"
                  disabled
                  className="flex h-6 cursor-not-allowed items-center gap-1 rounded-md px-2 system-xs-medium text-components-button-tertiary-text-disabled"
                >
                  {manageInToolsLabel}
                  <span aria-hidden className="i-ri-arrow-right-up-line size-3.5" />
                </button>
              ) : (
                <Link
                  to={buildIntegrationPath('workflow-tool')}
                  className="flex h-6 items-center gap-1 rounded-md px-2 system-xs-medium text-text-tertiary outline-hidden hover:bg-components-button-tertiary-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                >
                  {manageInToolsLabel}
                  <span aria-hidden className="i-ri-arrow-right-up-line size-3.5" />
                </Link>
              )}
            </div>
          </div>
        </div>
        {disabledReason && (
          <WorkflowToolDisabledReason id={disabledReasonId} message={disabledReason} />
        )}
      </TooltipTrigger>
      <TooltipContent role="tooltip">{tooltipReason}</TooltipContent>
    </Tooltip>
  )
}

export default WorkflowToolAction
