'use client'
import type { ReactNode } from 'react'
import type { ExternalTraceRun } from '../external-trace-row'
import type { TracingPanelProps } from '../tracing-panel'
import type { LoopDurationMap, LoopVariableMap, NodeTracing } from '@/types/workflow'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import TracingList from '../tracing-list'

const i18nPrefix = 'singleRun'

const getLoopRunKey = (loop: NodeTracing[], fallbackIndex: number) => {
  const executionMetadata = loop[0]?.execution_metadata

  if (executionMetadata?.parallel_mode_run_id !== undefined)
    return executionMetadata.parallel_mode_run_id

  if (executionMetadata?.loop_index !== undefined) return String(executionMetadata.loop_index)

  return String(fallbackIndex)
}

const countLoopDuration = (
  loop: NodeTracing[],
  index: number,
  loopDurationMap: LoopDurationMap,
): string => {
  const loopItem = loopDurationMap[getLoopRunKey(loop, index)]
  const duration = loopItem
  return `${duration && duration > 0.01 ? duration.toFixed(2) : 0.01}s`
}

type LoopStatusProps = {
  readonly index: number
  readonly loop: NodeTracing[]
  readonly loopDurationMap?: LoopDurationMap
  readonly isExpanded: boolean
}

const LoopStatus = ({ index, loop, loopDurationMap, isExpanded }: LoopStatusProps) => {
  const hasFailed = loop.some((item) => item.status === NodeRunningStatus.Failed)
  const isRunning = loop.some((item) => item.status === NodeRunningStatus.Running)
  const hasDurationMap = loopDurationMap && Object.keys(loopDurationMap).length !== 0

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
          {countLoopDuration(loop, index, loopDurationMap)}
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
  readonly loopDurationMap?: LoopDurationMap
  readonly loopVariableMap?: LoopVariableMap
  readonly externalTraceRun?: ExternalTraceRun
  readonly renderTracingPanel?: (props: TracingPanelProps) => ReactNode
}

const LoopResultPanel = ({
  list,
  onBack,
  loopDurationMap,
  loopVariableMap,
  externalTraceRun,
  renderTracingPanel,
}: Props) => {
  const { t } = useTranslation(['workflow', 'workflowLogic'])
  const [expandedLoops, setExpandedLoops] = useState<Record<number, boolean>>({})

  const toggleLoop = useCallback((index: number) => {
    setExpandedLoops((prev) => ({
      ...prev,
      [index]: !prev[index],
    }))
  }, [])

  return (
    <div className="bg-components-panel-bg">
      <button
        type="button"
        className="flex h-8 w-full items-center border-b-[0.5px] border-b-divider-regular px-4 text-text-accent-secondary"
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
        {list.map((loop, index) => (
          <div
            key={index}
            className={cn('mb-1 overflow-hidden rounded-xl border-none bg-background-section-burn')}
          >
            <button
              type="button"
              aria-expanded={!!expandedLoops[index]}
              className={cn(
                'flex w-full items-center justify-between px-3',
                expandedLoops[index] ? 'pt-3 pb-2' : 'py-3',
                'rounded-xl text-start',
              )}
              onClick={() => toggleLoop(index)}
            >
              <div className={cn('flex grow items-center gap-2')}>
                <div className="flex h-4 w-4 shrink-0 items-center justify-center rounded-[5px] border-divider-subtle bg-util-colors-cyan-cyan-500">
                  <span
                    aria-hidden
                    className="i-custom-vender-workflow-loop size-3 text-text-primary-on-surface"
                  />
                </div>
                <span className="grow system-sm-semibold-uppercase text-text-primary">
                  {t(($) => $[`${i18nPrefix}.loop`], { ns: 'workflow' })} {index + 1}
                </span>
                <LoopStatus
                  index={index}
                  loop={loop}
                  loopDurationMap={loopDurationMap}
                  isExpanded={!!expandedLoops[index]}
                />
              </div>
            </button>
            {expandedLoops[index] && <div className="h-px grow bg-divider-subtle"></div>}
            <div
              inert={!expandedLoops[index]}
              aria-hidden={!expandedLoops[index]}
              className={cn(
                'transition-all duration-200',
                expandedLoops[index] ? 'opacity-100' : 'max-h-0 overflow-hidden opacity-0',
              )}
            >
              {loopVariableMap?.[getLoopRunKey(loop, index)] && (
                <div className="p-2 pb-0">
                  <CodeEditor
                    readOnly
                    title={
                      <div>
                        {t(($) => $['nodes.loop.loopVariables'], {
                          ns: 'workflowLogic',
                        }).toLocaleUpperCase()}
                      </div>
                    }
                    language={CodeLanguage.json}
                    height={112}
                    value={loopVariableMap[getLoopRunKey(loop, index)]}
                    isJSONStringifyBeauty
                  />
                </div>
              )}
              {renderTracingPanel ? (
                renderTracingPanel({
                  list: loop,
                  className: 'bg-background-section-burn',
                  externalTraceRun,
                })
              ) : (
                <div className="bg-background-section-burn py-2">
                  <TracingList list={loop} externalTraceRun={externalTraceRun} />
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
export default memo(LoopResultPanel)
