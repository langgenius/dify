'use client'
import type { FC } from 'react'
import type { CodeLanguage } from '../../../code/types'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { Node, NodeOutPutVar } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import copy from 'copy-to-clipboard'
import * as React from 'react'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import PromptEditorHeightResizeWrap from '@/app/components/app/configuration/config-prompt/prompt-editor-height-resize-wrap'
import FileListInLog from '@/app/components/base/file-uploader/file-list-in-log'
import useToggleExpend from '@/app/components/workflow/nodes/_base/hooks/use-toggle-expend'
import CodeGeneratorButton from '../code-generator-button'
import ToggleExpandBtn from '../toggle-expand-btn'
import Wrap from './wrap'

type Props = Readonly<{
  nodeId?: string
  className?: string
  title: React.JSX.Element | string
  headerRight?: React.JSX.Element
  children: React.JSX.Element
  minHeight?: number
  value: string
  isFocus: boolean
  isInNode?: boolean
  onGenerated?: (prompt: string) => void
  codeLanguages?: CodeLanguage
  fileList?: {
    varName: string
    list: FileEntity[]
  }[]
  showFileList?: boolean
  showCodeGenerator?: boolean
  tip?: React.JSX.Element
  nodesOutputVars?: NodeOutPutVar[]
  availableNodes?: Node[]
  footer?: React.ReactNode
}>

const Base: FC<Props> = ({
  nodeId,
  className,
  title,
  headerRight,
  children,
  minHeight = 120,
  value,
  isFocus,
  isInNode,
  onGenerated,
  codeLanguages,
  fileList = [],
  showFileList,
  showCodeGenerator = false,
  tip,
  footer,
}) => {
  const { t } = useTranslation(['common'])
  const ref = useRef<HTMLDivElement>(null)
  const { wrapClassName, wrapStyle, isExpand, setIsExpand, editorExpandHeight } = useToggleExpend({
    ref,
    hasFooter: false,
    isInNode,
  })

  const editorContentMinHeight = minHeight - 28
  const [editorContentHeight, setEditorContentHeight] = useState(editorContentMinHeight)

  const [isCopied, setIsCopied] = React.useState(false)
  const handleCopy = useCallback(() => {
    copy(value)
    setIsCopied(true)
    setTimeout(() => {
      setIsCopied(false)
    }, 2000)
  }, [value])

  return (
    <Wrap className={cn(wrapClassName)} style={wrapStyle} isInNode={isInNode} isExpand={isExpand}>
      <div
        ref={ref}
        className={cn(
          className,
          isExpand ? 'h-full border-0' : 'rounded-lg border',
          !isFocus
            ? 'border-transparent bg-components-input-bg-normal'
            : 'overflow-hidden border-components-input-border-hover bg-components-input-bg-hover',
        )}
      >
        <div className="flex h-7 items-center justify-between ps-3 pe-2 pt-1">
          <div className="system-xs-semibold-uppercase text-text-secondary">{title}</div>
          {/* oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Isolates header action button clicks from parent editor focus/collapse handlers. */}
          <div
            className="flex items-center"
            onClick={(e) => {
              e.nativeEvent.stopImmediatePropagation()
              e.stopPropagation()
            }}
          >
            {headerRight}
            {!!(showCodeGenerator && codeLanguages) && (
              <div className="ms-1">
                <CodeGeneratorButton
                  onGenerated={onGenerated}
                  codeLanguages={codeLanguages}
                  currentCode={value}
                  nodeId={nodeId!}
                />
              </div>
            )}
            <IconButton
              aria-label={t(($) => $['operation.copy'], { ns: 'common' })}
              className="ms-1"
              onClick={handleCopy}
            >
              {!isCopied ? (
                <span aria-hidden="true" className="i-custom-vender-line-files-copy size-4" />
              ) : (
                <span aria-hidden="true" className="i-custom-vender-line-files-copy-check size-4" />
              )}
            </IconButton>
            <div className="ms-1">
              <ToggleExpandBtn isExpand={isExpand} onExpandChange={setIsExpand} />
            </div>
          </div>
        </div>
        {!!tip && <div className="px-1 py-0.5">{tip}</div>}
        <PromptEditorHeightResizeWrap
          height={isExpand ? editorExpandHeight : editorContentHeight}
          minHeight={editorContentMinHeight}
          onHeightChange={setEditorContentHeight}
          hideResize={isExpand}
        >
          <div className="h-full ps-2 pb-2">{children}</div>
        </PromptEditorHeightResizeWrap>
        {showFileList && fileList.length > 0 && <FileListInLog fileList={fileList} />}
        {footer}
      </div>
    </Wrap>
  )
}
export default React.memo(Base)
