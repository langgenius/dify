'use client'
import type { TriggerLogEntity } from '@/app/components/workflow/block-selector/types'
import { cn } from '@langgenius/dify-ui/cn'
import dayjs from 'dayjs'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { toast } from '@/app/notifications'

type Props = {
  logs: TriggerLogEntity[]
  className?: string
}

const LogTypeEnum = {
  REQUEST: 'request',
  RESPONSE: 'response',
} as const

type LogTypeEnum = (typeof LogTypeEnum)[keyof typeof LogTypeEnum]

const parseRequestData = (data: any) => {
  if (typeof data === 'string' && data.startsWith('payload=')) {
    try {
      const urlDecoded = decodeURIComponent(data.substring(8)) // Remove 'payload='
      return JSON.parse(urlDecoded)
    } catch {
      return data
    }
  }

  if (typeof data === 'object') return data

  try {
    return JSON.parse(data)
  } catch {
    return data
  }
}

type JsonContentProps = {
  originalData: any
  title: LogTypeEnum
}

const JsonContent = ({ originalData, title }: JsonContentProps) => {
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const parsedData =
    title === LogTypeEnum.REQUEST
      ? { headers: originalData.headers, data: parseRequestData(originalData.data) }
      : originalData
  const isJsonObject = typeof parsedData === 'object'

  if (isJsonObject) {
    return (
      <CodeEditor
        readOnly
        title={<div className="system-xs-semibold-uppercase text-text-secondary">{title}</div>}
        language={CodeLanguage.json}
        value={parsedData}
        isJSONStringifyBeauty
        nodeId=""
      />
    )
  }

  return (
    <div className="rounded-md bg-components-input-bg-normal">
      <div className="flex items-center justify-between px-2 py-1">
        <div className="system-xs-semibold-uppercase text-text-secondary">{title}</div>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation()
            navigator.clipboard.writeText(String(parsedData))
            toast.success(t(($) => $['actionMsg.copySuccessfully'], { ns: 'common' }))
          }}
          className="rounded-md p-0.5 hover:bg-components-panel-border"
        >
          <span aria-hidden="true" className="i-ri-file-copy-line size-4 text-text-tertiary" />
        </button>
      </div>
      <div className="px-2 pt-1 pb-2">
        <pre className="code-xs-regular break-all whitespace-pre-wrap text-text-secondary">
          {String(parsedData)}
        </pre>
      </div>
    </div>
  )
}

const LogViewer = ({ logs, className }: Props) => {
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const [expandedLogs, setExpandedLogs] = useState<Set<string>>(new Set())

  const toggleLogExpansion = (logId: string) => {
    const newExpanded = new Set(expandedLogs)
    if (newExpanded.has(logId)) newExpanded.delete(logId)
    else newExpanded.add(logId)

    setExpandedLogs(newExpanded)
  }

  if (!logs || logs.length === 0) return null

  return (
    <div className={cn('flex flex-col gap-1', className)}>
      {logs.map((log, index) => {
        const logId = log.id || index.toString()
        const isExpanded = expandedLogs.has(logId)
        const isSuccess = log.response.status_code === 200
        const isError = log.response.status_code >= 400

        return (
          <div
            key={logId}
            className={cn(
              'relative overflow-hidden rounded-lg border bg-components-panel-on-panel-item-bg shadow-sm hover:bg-components-panel-on-panel-item-bg-hover',
              isError && 'border-state-destructive-border',
              !isError && isExpanded && 'border-components-panel-border',
              !isError && !isExpanded && 'border-components-panel-border-subtle',
            )}
          >
            {isError && (
              <div className="pointer-events-none absolute inset-s-0 top-0 h-7 w-44.75">
                <svg
                  xmlns="http://www.w3.org/2000/svg"
                  width="179"
                  height="28"
                  viewBox="0 0 179 28"
                  fill="none"
                  className="size-full"
                >
                  <g filter="url(#filter0_f_error_glow)">
                    <circle cx="27" cy="14" r="32" fill="#F04438" fillOpacity="0.25" />
                  </g>
                  <defs>
                    <filter
                      id="filter0_f_error_glow"
                      x="-125"
                      y="-138"
                      width="304"
                      height="304"
                      filterUnits="userSpaceOnUse"
                      colorInterpolationFilters="sRGB"
                    >
                      <feFlood floodOpacity="0" result="BackgroundImageFix" />
                      <feBlend
                        mode="normal"
                        in="SourceGraphic"
                        in2="BackgroundImageFix"
                        result="shape"
                      />
                      <feGaussianBlur stdDeviation="60" result="effect1_foregroundBlur" />
                    </filter>
                  </defs>
                </svg>
              </div>
            )}

            <button
              type="button"
              onClick={() => toggleLogExpansion(logId)}
              className={cn(
                'flex w-full items-center justify-between px-2 py-1.5 text-start',
                isExpanded ? 'pt-2 pb-1' : 'min-h-7',
              )}
            >
              <div className="flex items-center gap-0">
                {isExpanded ? (
                  <span
                    aria-hidden="true"
                    className="i-ri-arrow-down-s-line size-4 text-text-tertiary"
                  />
                ) : (
                  <span
                    aria-hidden="true"
                    className="i-ri-arrow-right-s-line size-4 text-text-tertiary"
                  />
                )}
                <div className="system-xs-semibold-uppercase text-text-secondary">
                  {t(($) => $[`modal.manual.logs.${LogTypeEnum.REQUEST}`], { ns: 'pluginTrigger' })}{' '}
                  #{index + 1}
                </div>
              </div>

              <div className="flex items-center gap-1">
                <div className="system-xs-regular text-text-tertiary">
                  {dayjs(log.created_at).format('HH:mm:ss')}
                </div>
                <div className="size-3.5">
                  {isSuccess ? (
                    <span
                      aria-hidden="true"
                      className="i-ri-checkbox-circle-fill size-full text-text-success"
                    />
                  ) : (
                    <span
                      aria-hidden="true"
                      className="i-ri-error-warning-fill size-full text-text-destructive"
                    />
                  )}
                </div>
              </div>
            </button>

            {isExpanded && (
              <div className="flex flex-col gap-1 px-1 pb-1">
                <JsonContent originalData={log.request} title={LogTypeEnum.REQUEST} />
                <JsonContent originalData={log.response} title={LogTypeEnum.RESPONSE} />
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}

export default LogViewer
