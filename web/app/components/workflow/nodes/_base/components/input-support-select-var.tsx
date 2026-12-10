'use client'

import type { Node, NodeOutPutVar } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { noop } from 'es-toolkit/function'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useEffect, useEffectEvent, useState } from 'react'
import { useTranslation } from 'react-i18next'
import PromptEditor from '@/app/components/base/prompt-editor'
import { editorResourceKindAtom } from '@/app/components/workflow/editor-resource/state'
import { useStore } from '@/app/components/workflow/store/workflow'
import { BlockEnum } from '@/app/components/workflow/types'

const EMPTY_NODES: NonNullable<Props['availableNodes']> = []

type Props = {
  instanceId?: string
  className?: string
  placeholder?: string
  placeholderClassName?: string
  promptMinHeightClassName?: string
  value: string
  onChange: (value: string) => void
  onFocusChange?: (value: boolean) => void
  readOnly?: boolean
  justVar?: boolean
  nodesOutputVars?: NodeOutPutVar[]
  availableNodes?: Node[]
  insertVarTipToLeft?: boolean
}

const Editor = ({
  instanceId,
  className,
  placeholder,
  placeholderClassName,
  promptMinHeightClassName = 'min-h-[20px]',
  value,
  onChange,
  onFocusChange,
  readOnly,
  nodesOutputVars,
  availableNodes = EMPTY_NODES,
  insertVarTipToLeft,
}: Props) => {
  const { t } = useTranslation(['workflow'] as const)

  const [isFocus, setIsFocus] = useState(false)
  const setFocus = useCallback(() => setIsFocus(true), [])
  const setBlur = useCallback(() => setIsFocus(false), [])

  const notifyFocusChange = useEffectEvent((focused: boolean) => {
    onFocusChange?.(focused)
  })

  useEffect(() => {
    notifyFocusChange(isFocus)
  }, [isFocus])

  const resourceKind = useAtomValue(editorResourceKindAtom)
  const setShowInputFieldPanel = useStore((s) => s.setShowInputFieldPanel)

  return (
    <div className={cn(className, 'relative min-h-8')}>
      <>
        <PromptEditor
          instanceId={instanceId}
          className={cn(promptMinHeightClassName, 'leading-4.5')}
          placeholder={placeholder}
          placeholderClassName={placeholderClassName}
          value={value}
          contextBlock={{
            show: false,
            selectable: false,
            datasets: [],
            onAddContext: noop,
          }}
          historyBlock={{
            show: false,
            selectable: false,
            history: {
              user: 'Human',
              assistant: 'Assistant',
            },
            onEditRole: noop,
          }}
          queryBlock={{
            show: false,
            selectable: false,
          }}
          workflowVariableBlock={{
            show: true,
            variables: nodesOutputVars || [],
            workflowNodesMap: availableNodes.reduce((acc, node) => {
              acc[node.id] = {
                title: node.data.title,
                type: node.data.type,
                width: node.width,
                height: node.height,
                position: node.position,
              }
              if (node.data.type === BlockEnum.Start) {
                acc.sys = {
                  title: t(($) => $['blocks.start'], { ns: 'workflow' }),
                  type: BlockEnum.Start,
                }
              }
              return acc
            }, {} as any),
            showManageInputField: resourceKind === 'knowledge-pipeline',
            onManageInputField: () => setShowInputFieldPanel?.(true),
          }}
          onChange={onChange}
          editable={!readOnly}
          onBlur={setBlur}
          onFocus={setFocus}
        />
        {/* to patch Editor not support dynamic change editable status */}
        {readOnly && <div className="absolute inset-0 z-10"></div>}
        {isFocus && (
          <div
            className={cn(
              'absolute z-10',
              insertVarTipToLeft ? '-inset-s-3 top-1.5' : 'inset-e-1 -top-2.25',
            )}
          >
            <Tooltip>
              <TooltipTrigger
                render={
                  <div className="cursor-pointer rounded-[5px] border-[0.5px] border-divider-regular bg-components-badge-white-to-dark p-0.5 shadow-lg">
                    <span
                      aria-hidden
                      className="i-custom-vender-solid-development-variable-02 size-3.5 text-components-button-secondary-accent-text"
                    />
                  </div>
                }
              />
              <TooltipContent>
                {`${t(($) => $['common.insertVarTip'], { ns: 'workflow' })}`}
              </TooltipContent>
            </Tooltip>
          </div>
        )}
      </>
    </div>
  )
}
export default memo(Editor)
