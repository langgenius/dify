'use client'
import type { AgentToolCallResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useState } from 'react'
import { useLocale } from '#i18n'
import BlockIcon from '@/app/components/workflow/block-icon'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { BlockEnum } from '@/app/components/workflow/types'

const getToolIcon = (icon: AgentToolCallResponse['tool_icon']) => {
  if (typeof icon === 'string') return icon
  if (icon?.content !== undefined && icon.background !== undefined)
    return { content: icon.content, background: icon.background }
  return undefined
}

type Props = Readonly<{
  toolCall: Partial<AgentToolCallResponse> & Pick<AgentToolCallResponse, 'status'>
  isLLM: boolean
  isFinal?: boolean
  tokens?: number
  observation?: any
  finalAnswer?: any
}>

const ToolCallItem: FC<Props> = ({
  toolCall,
  isLLM = false,
  isFinal,
  tokens,
  observation,
  finalAnswer,
}) => {
  const [collapseState, setCollapseState] = useState<boolean>(true)
  const locale = useLocale()
  const toolName = isLLM
    ? 'LLM'
    : typeof toolCall.tool_label === 'string'
      ? toolCall.tool_label
      : toolCall.tool_label?.[locale] || toolCall.tool_label?.[locale.replaceAll('-', '_')]

  const getTime = (time: number) => {
    if (time < 1) return `${(time * 1000).toFixed(3)} ms`
    if (time > 60) return `${Math.floor(time / 60)} m ${(time % 60).toFixed(3)} s`
    return `${time.toFixed(3)} s`
  }

  const getTokenCount = (tokens: number) => {
    if (tokens < 1000) return tokens
    if (tokens >= 1000 && tokens < 1000000)
      return `${Number.parseFloat((tokens / 1000).toFixed(3))}K`
    if (tokens >= 1000000) return `${Number.parseFloat((tokens / 1000000).toFixed(3))}M`
  }

  return (
    <div className={cn('py-1')}>
      <div
        className={cn(
          'group rounded-2xl border border-components-panel-border bg-background-default shadow-xs transition-all hover:shadow-md',
        )}
      >
        <button
          type="button"
          className={cn(
            'flex w-full items-center py-3 ps-1.5 pe-3 text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
            !collapseState && 'pb-2!',
          )}
          onClick={() => setCollapseState(!collapseState)}
        >
          <span
            aria-hidden
            className={cn(
              'i-custom-vender-line-arrows-chevron-right h-3.5 w-3.5',
              cn(
                'me-1 size-3 shrink-0 text-text-quaternary transition-all group-hover:text-text-tertiary',
                !collapseState && 'rotate-90',
              ),
            )}
          />
          <BlockIcon
            className={cn('me-2 shrink-0')}
            type={isLLM ? BlockEnum.LLM : BlockEnum.Tool}
            toolIcon={getToolIcon(toolCall.tool_icon)}
          />
          <div
            className={cn('grow truncate text-[13px] leading-4 font-semibold text-text-secondary')}
            title={toolName}
          >
            {toolName}
          </div>
          <div className="shrink-0 text-xs leading-4.5 text-text-tertiary">
            {!!toolCall.time_cost && <span>{getTime(toolCall.time_cost || 0)}</span>}
            {isLLM && <span>{`${getTokenCount(tokens || 0)} tokens`}</span>}
          </div>
          {toolCall.status === 'success' && (
            <span
              aria-hidden="true"
              className="ms-2 i-ri-checkbox-circle-line h-3.5 w-3.5 shrink-0 text-[#12B76A]"
            />
          )}
          {toolCall.status === 'error' && (
            <span
              aria-hidden="true"
              className="ms-2 i-ri-error-warning-line h-3.5 w-3.5 shrink-0 text-[#F04438]"
            />
          )}
        </button>
        {!collapseState && (
          <div className="pb-2">
            <div className={cn('px-2.5 py-1')}>
              {toolCall.status === 'error' && (
                <div className="rounded-lg border-[0.5px] border-[rbga(0,0,0,0.05)] bg-[#fef3f2] px-3 py-2.5 text-xs leading-4.5 text-[#d92d20] shadow-xs">
                  {toolCall.error}
                </div>
              )}
            </div>
            {toolCall.tool_input && (
              <div className={cn('px-2.5 py-1')}>
                <CodeEditor
                  readOnly
                  title={<div>INPUT</div>}
                  language={CodeLanguage.json}
                  value={toolCall.tool_input}
                  isJSONStringifyBeauty
                />
              </div>
            )}
            {toolCall.tool_output && (
              <div className={cn('px-2.5 py-1')}>
                <CodeEditor
                  readOnly
                  title={<div>OUTPUT</div>}
                  language={CodeLanguage.json}
                  value={toolCall.tool_output}
                  isJSONStringifyBeauty
                />
              </div>
            )}
            {isLLM && (
              <div className={cn('px-2.5 py-1')}>
                <CodeEditor
                  readOnly
                  title={<div>OBSERVATION</div>}
                  language={CodeLanguage.json}
                  value={observation}
                  isJSONStringifyBeauty
                />
              </div>
            )}
            {isLLM && (
              <div className={cn('px-2.5 py-1')}>
                <CodeEditor
                  readOnly
                  title={<div>{isFinal ? 'FINAL ANSWER' : 'THOUGHT'}</div>}
                  language={CodeLanguage.json}
                  value={finalAnswer}
                  isJSONStringifyBeauty
                />
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default ToolCallItem
