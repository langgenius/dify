import type { createActivity } from './activity-buffer'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import styles from './signal.module.css'

const sampleMs = 200

function Waveform({ bars }: { bars: number[] }) {
  return (
    <svg aria-hidden viewBox="0 0 64 16" className="h-4 w-16 shrink-0 text-text-accent">
      <path
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        d={bars
          .map((value, i) => {
            const height = Math.min(7, Math.log2(value + 1) * 1.8)
            return `M${i * 4 + 2} ${8 - height}v${2 * height}`
          })
          .join(' ')}
      />
    </svg>
  )
}

export default function Activity({ activity }: { activity: ReturnType<typeof createActivity> }) {
  const { t, i18n } = useTranslation(['workflow', 'workflowGenerator'])
  const [sample, setSample] = useState<ReturnType<typeof activity.sample>>()
  useEffect(() => {
    const timer = window.setInterval(() => setSample(activity.sample()), sampleMs)
    return () => window.clearInterval(timer)
  }, [activity])
  if (!sample) return null
  const { calls, bars, rate, elapsed, showTool } = sample
  const last = calls.at(-1)
  const label = t(($) => $['pointAndTalk.activity'], { ns: 'workflow' })
  const steps = sample.outline.flatMap((step) => {
    switch (step) {
      case 'start':
      case 'llm':
      case 'tool':
      case 'code':
      case 'iteration':
      case 'loop':
      case 'end':
      case 'answer':
        return [t(($) => $[`blocks.${step}`], { ns: 'workflow' })]
      default:
        return []
    }
  })
  const summary = steps.length
    ? steps.join(' → ')
    : !calls.length && elapsed >= 1200
      ? t(($) => $['workflowGenerator.phases.planning'], { ns: 'workflowGenerator' })
      : ''
  const seconds = (elapsed / 1000).toLocaleString(i18n.language, {
    style: 'unit',
    unit: 'second',
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  })
  const milliseconds = (ms: number) =>
    ms.toLocaleString(i18n.language, { style: 'unit', unit: 'millisecond' })
  const speed = rate !== null ? `${rate} ${t(($) => $['pointAndTalk.tokensPerSecond'])}` : null
  return (
    <>
      {last && <span key={last.sequence} aria-hidden className={styles.toolPulse} />}
      <Popover>
        <PopoverTrigger
          openOnHover
          className={`${styles.activity} flex max-w-60 flex-col items-center gap-1 border border-divider-subtle bg-components-panel-bg px-2.5 py-1 system-xs-regular text-text-secondary tabular-nums shadow-xs hover:text-text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-text-accent active:text-text-accent data-popup-open:text-text-accent ${summary ? 'rounded-xl' : 'rounded-full'}`}
        >
          <span className="sr-only">{label} </span>
          {summary && (
            <span title={summary} className="max-w-full truncate system-xs-medium">
              {summary}
            </span>
          )}
          <span className="flex items-center gap-2">
            {last && showTool ? (
              <>
                <span aria-hidden className="i-ri-tools-line size-3.5 text-text-accent" />
                {last.tool}
                {last.result && (
                  <span className="text-text-tertiary">{milliseconds(last.result.elapsed_ms)}</span>
                )}
              </>
            ) : (
              <>
                <Waveform bars={bars} />
                {speed ?? seconds}
              </>
            )}
          </span>
        </PopoverTrigger>
        <PopoverContent side="inline-end" sideOffset={8} className="w-60 p-3">
          <div className="flex items-center justify-between system-xs-medium text-text-secondary">
            <PopoverTitle>{label}</PopoverTitle>
            <span className="tabular-nums">{seconds}</span>
          </div>
          {summary && <div className="mt-2 system-xs-regular text-text-secondary">{summary}</div>}
          <div className="mt-2 flex items-center justify-between system-xs-regular text-text-tertiary tabular-nums">
            <Waveform bars={bars} />
            {speed}
          </div>
          {calls.length > 0 && (
            <ul className="mt-2 space-y-1.5 border-t border-divider-subtle pt-2">
              {calls.map(({ sequence, tool, result }) => (
                <li
                  key={sequence}
                  className="flex items-center gap-1.5 system-xs-regular text-text-secondary"
                >
                  <span
                    aria-hidden
                    className={
                      !result
                        ? 'i-ri-loader-4-line size-3.5 text-text-accent motion-safe:animate-spin'
                        : result.success
                          ? 'i-ri-check-line size-3.5 text-text-success'
                          : 'i-ri-error-warning-line size-3.5 text-text-destructive'
                    }
                  />
                  {tool}
                  {result && (
                    <span className="sr-only">
                      {result.success
                        ? t(($) => $['tracing.status.succeeded'], { ns: 'workflow' })
                        : t(($) => $['tracing.status.failed'], { ns: 'workflow' })}
                    </span>
                  )}
                  <span className="ms-auto text-text-tertiary tabular-nums">
                    {result
                      ? milliseconds(result.elapsed_ms)
                      : t(($) => $['common.running'], { ns: 'workflow' })}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </PopoverContent>
      </Popover>
    </>
  )
}
