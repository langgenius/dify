'use client'
import type { ReactNode } from 'react'
import type { ExternalTraceRun } from '../external-trace-row'
import type { TracingPanelProps } from '../tracing-panel'
import type { IterationDurationMap, NodeTracing } from '@/types/workflow'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import TracingList from '../tracing-list'

const i18nPrefix = 'singleRun'

const countIterDuration = (
  iteration: NodeTracing[],
  iterDurationMap: IterationDurationMap,
): string => {
  const IterRunIndex = iteration[0]?.execution_metadata?.iteration_index as number
  const iterRunId = iteration[0]?.execution_metadata?.parallel_mode_run_id
  const iterItem = iterDurationMap[iterRunId || IterRunIndex]
  const duration = iterItem
  return `${duration && duration > 0.01 ? duration.toFixed(2) : 0.01}s`
}

type IterationStatusProps = {
  readonly iteration: NodeTracing[]
  readonly iterDurationMap?: IterationDurationMap
  readonly isExpanded: boolean
}

const IterationStatus = ({ iteration, iterDurationMap, isExpanded }: IterationStatusProps) => {
  const hasFailed = iteration.some((item) => item.status === NodeRunningStatus.Failed)
  const isRunning = iteration.some((item) => item.status === NodeRunningStatus.Running)
  const hasDurationMap = iterDurationMap && Object.keys(iterDurationMap).length !== 0

  if (hasFailed)
    return (
      <span aria-hidden="true" className="i-ri-error-warning-line size-4 text-text-destructive" />
    )

  if (isRunning)
    return (
      <span
        aria-hidden="true"
        className="i-ri-loader-2-line size-3.5 animate-spin text-primary-600"
      />
    )

  return (
    <>
      {hasDurationMap && (
        <div className="system-xs-regular text-text-tertiary">
          {countIterDuration(iteration, iterDurationMap)}
        </div>
      )}
      <span
        aria-hidden="true"
        className={cn(
          'i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform duration-200',
          isExpanded && 'rotate-90',
        )}
      />
    </>
  )
}

type Props = {
  readonly list: NodeTracing[][]
  readonly onBack: () => void
  readonly iterDurationMap?: IterationDurationMap
  readonly externalTraceRun?: ExternalTraceRun
  readonly renderTracingPanel?: (props: TracingPanelProps) => ReactNode
}

const IterationResultPanel = ({
  list,
  onBack,
  iterDurationMap,
  externalTraceRun,
  renderTracingPanel,
}: Props) => {
  const { t } = useTranslation(['workflow'])
  const [expandedIterations, setExpandedIterations] = useState<Record<number, boolean>>({})

  const toggleIteration = useCallback((index: number) => {
    setExpandedIterations((prev) => ({
      ...prev,
      [index]: !prev[index],
    }))
  }, [])
  return (
    <div className="bg-components-panel-bg">
      <button
        type="button"
        className="flex h-8 w-full items-center border-b-[0.5px] border-b-divider-regular px-4 text-start text-text-accent-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={(e) => {
          e.stopPropagation()
          e.nativeEvent.stopImmediatePropagation()
          onBack()
        }}
      >
        <span aria-hidden="true" className="me-1 i-ri-arrow-left-line size-4" />
        <div className="system-sm-medium">
          {t(($) => $[`${i18nPrefix}.back`], { ns: 'workflow' })}
        </div>
      </button>
      {/* List */}
      <div className="bg-components-panel-bg p-2">
        {list.map((iteration, index) => (
          <div
            key={index}
            className={cn('mb-1 overflow-hidden rounded-xl border-none bg-background-section-burn')}
          >
            <button
              type="button"
              aria-expanded={!!expandedIterations[index]}
              className={cn(
                'flex w-full items-center justify-between px-3 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                expandedIterations[index] ? 'pt-3 pb-2' : 'py-3',
                'rounded-xl text-start',
              )}
              onClick={() => toggleIteration(index)}
            >
              <div className={cn('flex grow items-center gap-2')}>
                <div className="flex h-4 w-4 shrink-0 items-center justify-center rounded-[5px] border-divider-subtle bg-util-colors-cyan-cyan-500">
                  <span
                    aria-hidden
                    className="i-custom-vender-workflow-iteration size-3 text-text-primary-on-surface"
                  />
                </div>
                <span className="grow system-sm-semibold-uppercase text-text-primary">
                  {t(($) => $[`${i18nPrefix}.iteration`], { ns: 'workflow' })} {index + 1}
                </span>
                <IterationStatus
                  iteration={iteration}
                  iterDurationMap={iterDurationMap}
                  isExpanded={!!expandedIterations[index]}
                />
              </div>
            </button>
            {expandedIterations[index] && <div className="h-px grow bg-divider-subtle"></div>}
            <div
              inert={!expandedIterations[index]}
              aria-hidden={!expandedIterations[index]}
              className={cn(
                'transition-all duration-200',
                expandedIterations[index] ? 'opacity-100' : 'max-h-0 overflow-hidden opacity-0',
              )}
            >
              {renderTracingPanel ? (
                renderTracingPanel({
                  list: iteration,
                  className: 'bg-background-section-burn',
                  externalTraceRun,
                })
              ) : (
                <div className="bg-background-section-burn py-2">
                  <TracingList list={iteration} externalTraceRun={externalTraceRun} />
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
export default memo(IterationResultPanel)
