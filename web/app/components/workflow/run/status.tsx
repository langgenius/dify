'use client'
import { cn } from '@langgenius/dify-ui/cn'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { ENABLE_HITL_IM } from '@/config'
import { useDocLink } from '@/context/i18n'
import { resolveConsoleHumanInputFormURL } from '@/features/human-input/console/links'
import { consoleQuery } from '@/service/console'
import { basePath } from '@/utils/var'
import StatusContainer from './status-container'
import { getRunStatusPresentation } from './status-presentation'
import { RunTokenCount } from './token-count'

type ResultProps = {
  status: string
  time?: number
  tokens?: number
  error?: string
  exceptionCounts?: number
  isListening?: boolean
  workflowRunId?: string
  onOpenTracingTab?: () => void
  externalWait?: boolean
  humanInputWait?: boolean
  liveExternalWait?: boolean
  preserveUnknownTokens?: boolean
}

const StatusPanel = ({
  status,
  time,
  tokens,
  error,
  exceptionCounts,
  isListening = false,
  workflowRunId,
  onOpenTracingTab,
  externalWait = false,
  humanInputWait = false,
  liveExternalWait = true,
  preserveUnknownTokens = false,
}: ResultProps) => {
  const { t } = useTranslation([
    'runLog',
    'workflow',
    'appLog',
    'workflowHumanInput',
    'share',
    'agentRoster',
    'agentV2',
  ])
  const { displayStatus, staticExternalWait, showPendingMetrics } = getRunStatusPresentation({
    status,
    externalWait,
    humanInputWait,
    liveExternalWait,
  })
  const docLink = useDocLink()
  const { data: pausedDetails, isLoading: isLoadingPausedDetails } = useQuery(
    consoleQuery.workflow.byWorkflowRunId.pauseDetails.get.queryOptions({
      input:
        status === 'paused' && workflowRunId && (!externalWait || humanInputWait)
          ? { params: { workflow_run_id: workflowRunId } }
          : skipToken,
    }),
  )

  const pausedReasons = useMemo(() => {
    const reasons: string[] = []
    if (!pausedDetails) return reasons
    const hasHumanInputNode = pausedDetails.paused_nodes.some(
      (node) => node.pause_type.type === 'human_input',
    )
    if (hasHumanInputNode) {
      reasons.push(t(($) => $['nodes.humanInput.log.reasonContent'], { ns: 'workflowHumanInput' }))
    }
    return reasons
  }, [pausedDetails, t])

  const pausedInputURLs = useMemo(() => {
    const inputURLs: string[] = []
    if (!pausedDetails) return inputURLs
    const { paused_nodes } = pausedDetails
    const hasHumanInputNode = paused_nodes.some((node) => node.pause_type.type === 'human_input')
    if (hasHumanInputNode) {
      paused_nodes.forEach((node) => {
        if (node.pause_type.type === 'human_input' && node.pause_type.backstage_input_url) {
          if (!ENABLE_HITL_IM && node.pause_type.form_version === '2') return
          inputURLs.push(
            node.pause_type.form_version === '2'
              ? resolveConsoleHumanInputFormURL(node.pause_type.backstage_input_url, basePath)
              : node.pause_type.backstage_input_url,
          )
        }
      })
    }
    return inputURLs
  }, [pausedDetails])

  const hasUnavailableV2Form =
    !ENABLE_HITL_IM &&
    pausedDetails?.paused_nodes.some(
      (node) => node.pause_type.type === 'human_input' && node.pause_type.form_version === '2',
    )

  const partialSucceededTip = exceptionCounts ? (
    <Trans
      i18nKey={($) => $['nodes.common.errorHandle.partialSucceeded.tip']}
      ns="workflow"
      values={{ num: exceptionCounts }}
      components={{
        tracingLink: onOpenTracingTab ? (
          <button
            type="button"
            className="rounded-sm text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            onClick={onOpenTracingTab}
          >
            {t(($) => $.tracing, { ns: 'runLog' })}
          </button>
        ) : (
          <span />
        ),
      }}
    />
  ) : null

  return (
    <StatusContainer status={displayStatus}>
      <div className="flex">
        <div className={cn('max-w-30 flex-[33%]', status === 'partial-succeeded' && 'min-w-35')}>
          <div className="mb-1 system-2xs-medium-uppercase text-text-tertiary">
            {t(($) => $['resultPanel.status'], { ns: 'runLog' })}
          </div>
          <div
            className={cn(
              'flex items-center gap-1 system-xs-semibold-uppercase',
              displayStatus === 'scheduled' && 'text-text-secondary',
              displayStatus === 'succeeded' && 'text-util-colors-green-green-600',
              displayStatus === 'partial-succeeded' && 'text-util-colors-green-green-600',
              displayStatus === 'failed' && 'text-util-colors-red-red-600',
              (displayStatus === 'stopped' || displayStatus === 'paused') &&
                'text-util-colors-warning-warning-600',
              displayStatus === 'running' && 'text-util-colors-blue-light-blue-light-600',
            )}
          >
            {displayStatus === 'scheduled' && (
              <>
                <StatusDot status="disabled" />
                <span>{t(($) => $['status.scheduled'], { ns: 'appLog' })}</span>
              </>
            )}
            {displayStatus === 'running' && (
              <>
                <StatusDot status="normal" />
                <span>
                  {isListening
                    ? t(($) => $['common.listening'], { ns: 'workflow' })
                    : t(($) => $['status.running'], { ns: 'appLog' })}
                </span>
              </>
            )}
            {displayStatus === 'succeeded' && (
              <>
                <StatusDot status="success" />
                <span>{t(($) => $['status.succeeded'], { ns: 'appLog' })}</span>
              </>
            )}
            {displayStatus === 'partial-succeeded' && (
              <>
                <StatusDot status="success" />
                <span>{t(($) => $['status.partial-succeeded'], { ns: 'appLog' })}</span>
              </>
            )}
            {displayStatus === 'exception' && (
              <>
                <StatusDot status="warning" />
                <span>{t(($) => $['tracing.status.exception'], { ns: 'workflow' })}</span>
              </>
            )}
            {displayStatus === 'failed' && (
              <>
                <StatusDot status="error" />
                <span>{t(($) => $['status.failed'], { ns: 'appLog' })}</span>
              </>
            )}
            {displayStatus === 'stopped' && (
              <>
                <StatusDot status="warning" />
                <span>{t(($) => $['status.stopped'], { ns: 'appLog' })}</span>
              </>
            )}
            {displayStatus === 'stop_unconfirmed' && (
              <>
                <StatusDot status="warning" />
                <span>{t(($) => $['toolCalls.stopUnconfirmed'], { ns: 'agentV2' })}</span>
              </>
            )}
            {displayStatus === 'paused' && (
              <>
                <StatusDot status="warning" />
                <span>{t(($) => $['status.paused'], { ns: 'appLog' })}</span>
              </>
            )}
          </div>
        </div>
        <div className="max-w-38 flex-[33%]">
          <div className="mb-1 system-2xs-medium-uppercase text-text-tertiary">
            {t(($) => $['resultPanel.time'], { ns: 'runLog' })}
          </div>
          <div className="flex items-center gap-1 system-sm-medium text-text-secondary">
            {showPendingMetrics ? (
              <SkeletonText className="w-16 system-sm-medium" />
            ) : (
              <span>
                {time && (displayStatus !== 'paused' || staticExternalWait)
                  ? `${time.toFixed(3)}s`
                  : '-'}
              </span>
            )}
          </div>
        </div>
        <div className="flex-[33%]">
          <div className="mb-1 system-2xs-medium-uppercase text-text-tertiary">
            {t(($) => $['resultPanel.tokens'], { ns: 'runLog' })}
          </div>
          <div className="flex items-center gap-1 system-sm-medium text-text-secondary">
            {showPendingMetrics ? (
              <SkeletonText className="w-20 system-sm-medium" />
            ) : displayStatus === 'paused' ? (
              <span>-</span>
            ) : (
              <RunTokenCount tokens={tokens} preserveUnknownTokens={preserveUnknownTokens} />
            )}
          </div>
        </div>
      </div>
      {status === 'failed' && error && (
        <>
          <div className="my-2 h-[0.5px] bg-divider-subtle" />
          <div className="system-xs-regular whitespace-pre-wrap text-text-destructive">{error}</div>
          {!!exceptionCounts && (
            <>
              <div className="my-2 h-[0.5px] bg-divider-subtle" />
              <div className="system-xs-regular text-text-destructive">{partialSucceededTip}</div>
            </>
          )}
        </>
      )}
      {status === 'partial-succeeded' && !!exceptionCounts && (
        <>
          <div className="my-2 h-[0.5px] bg-divider-deep" />
          <div className="system-xs-medium text-text-warning">{partialSucceededTip}</div>
        </>
      )}
      {status === 'exception' && (
        <>
          <div className="my-2 h-[0.5px] bg-divider-deep" />
          <div className="system-xs-medium text-text-warning">
            {error}
            <TextLink href={docLink('/use-dify/debug/error-type')} target="_blank">
              {t(($) => $['common.learnMore'], { ns: 'workflow' })}
            </TextLink>
          </div>
        </>
      )}
      {status === 'paused' && externalWait && (
        <p className="relative mt-2 border-t border-divider-subtle pt-2 system-xs-regular text-text-tertiary">
          {t(($) => $['external.workflow.waiting'], { ns: 'agentRoster' })}
        </p>
      )}
      {status === 'paused' && (!externalWait || humanInputWait) && (
        <>
          <div className="my-2 h-[0.5px] bg-divider-deep" />
          <div className="flex flex-col gap-y-2 system-xs-medium">
            <div className="flex flex-col gap-y-0.5">
              <div className="system-2xs-medium-uppercase text-text-tertiary">
                {t(($) => $['nodes.humanInput.log.reason'], { ns: 'workflowHumanInput' })}
              </div>
              {isLoadingPausedDetails ? (
                <SkeletonText className="w-20 system-xs-medium" />
              ) : pausedReasons.length > 0 ? (
                pausedReasons.map((reason) => (
                  <div className="truncate system-xs-medium text-text-secondary" key={reason}>
                    {reason}
                  </div>
                ))
              ) : (
                <div className="system-xs-medium text-text-secondary">-</div>
              )}
            </div>
            {hasUnavailableV2Form && (
              <p className="system-xs-regular text-text-tertiary">
                {t(($) => $['humanInputV2.unavailable'], { ns: 'share' })}
              </p>
            )}
            {pausedInputURLs.length > 0 && (
              <div className="flex flex-col gap-y-0.5">
                <div className="system-2xs-medium-uppercase text-text-tertiary">
                  {t(($) => $['nodes.humanInput.log.backstageInputURL'], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
                {pausedInputURLs.map((url) => (
                  <TextLink key={url} href={url} target="_blank" className="system-xs-medium">
                    {url}
                  </TextLink>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </StatusContainer>
  )
}

export default StatusPanel
