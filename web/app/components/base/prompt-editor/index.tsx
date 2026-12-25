import type { HotkeyChord } from '@tanstack/react-hotkeys'
import type { EditorState, LexicalEditor } from 'lexical'
import type { AriaAttributes, ComponentType, CSSProperties, ReactNode } from 'react'
import type {
  ShortcutPopupDisplayMode,
  ShortcutPopupInsertHandler,
} from './plugins/shortcuts-popup-plugin'
import type {
  AgentOutputBlockType,
  ContextBlockType,
  CurrentBlockType,
  ErrorMessageBlockType,
  ExternalToolBlockType,
  HistoryBlockType,
  HITLInputBlockType,
  LastRunBlockType,
  QueryBlockType,
  RequestURLBlockType,
  RosterReferenceBlockType,
  VariableBlockType,
  WorkflowVariableBlockType,
} from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { CodeNode } from '@lexical/code-core'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { LexicalExtensionComposer } from '@lexical/react/LexicalExtensionComposer'
import { $getRoot, defineExtension, TextNode } from 'lexical'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useEventEmitterContextContext } from '@/context/event-emitter'
import { UPDATE_DATASETS_EVENT_EMITTER, UPDATE_HISTORY_EVENT_EMITTER } from './constants'
import { AgentOutputBlockNode } from './plugins/agent-output-block/node'
import { ContextBlockNode } from './plugins/context-block/node'
import { CurrentBlockNode } from './plugins/current-block/node'
import { CustomTextNode } from './plugins/custom-text/node'
import { ErrorMessageBlockNode } from './plugins/error-message-block/node'
import { HistoryBlockNode } from './plugins/history-block/node'
import { HITLInputNode } from './plugins/hitl-input-block/node'
import { LastRunBlockNode } from './plugins/last-run-block/node'
import { QueryBlockNode } from './plugins/query-block/node'
import { RequestURLBlockNode } from './plugins/request-url-block/node'
import { RosterReferenceBlockContext } from './plugins/roster-reference-block/context'
import { RosterReferenceBlockNode } from './plugins/roster-reference-block/node'
import { VariableValueBlockNode } from './plugins/variable-value-block/node'
import { WorkflowVariableWarningContext } from './plugins/workflow-variable-block/context'
import { WorkflowVariableBlockNode } from './plugins/workflow-variable-block/node'
import PromptEditorContent from './prompt-editor-content'
import { textToEditorState } from './utils'

const VALUE_SYNC_TAG = 'prompt-editor-value-sync'

const ValueSyncPlugin = ({
  value,
  consumeEmittedValue,
}: {
  value?: string
  consumeEmittedValue: (incomingValue: string) => boolean
}) => {
  const [editor] = useLexicalComposerContext()
  const prevValueRef = useRef(value)

  useLayoutEffect(() => {
    if (value === undefined) {
      prevValueRef.current = undefined
      return
    }
    if (prevValueRef.current === value) return
    prevValueRef.current = value

    if (consumeEmittedValue(value)) return

    const shouldUpdate = editor.getEditorState().read(() => {
      const currentText = $getRoot()
        .getChildren()
        .map((node) => node.getTextContent())
        .join('\n')
      return currentText !== value
    })

    if (!shouldUpdate) return

    const editorState = editor.parseEditorState(textToEditorState(value))
    editor.setEditorState(editorState, { tag: VALUE_SYNC_TAG })
    editor.update(
      () => {
        $getRoot()
          .getAllTextNodes()
          .forEach((node) => {
            if (node instanceof CustomTextNode) node.markDirty()
          })
      },
      { tag: VALUE_SYNC_TAG },
    )
  }, [consumeEmittedValue, editor, value])

  return null
}

const EditableSyncPlugin = ({ editable }: { editable: boolean }) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    editor.setEditable(editable)
  }, [editor, editable])

  return null
}

type PromptEditorAriaProps = Pick<
  AriaAttributes,
  | 'aria-controls'
  | 'aria-haspopup'
  | 'aria-label'
  | 'aria-labelledby'
  | 'aria-describedby'
  | 'aria-invalid'
  | 'aria-multiline'
  | 'aria-disabled'
>

type PromptEditorProps = PromptEditorAriaProps & {
  id?: string
  instanceId?: string
  children?: ReactNode
  compact?: boolean
  wrapperClassName?: string
  className?: string
  placeholder?: string | ReactNode
  placeholderClassName?: string
  style?: CSSProperties
  value?: string
  editable?: boolean
  batchChanges?: boolean
  registerPromptFlush?: (flush: () => void) => () => void
  onChange?: (text: string) => void
  onBlur?: () => void
  onFocus?: () => void
  contextBlock?: ContextBlockType
  queryBlock?: QueryBlockType
  requestURLBlock?: RequestURLBlockType
  historyBlock?: HistoryBlockType
  variableBlock?: VariableBlockType
  rosterReferenceBlock?: RosterReferenceBlockType
  externalToolBlock?: ExternalToolBlockType
  workflowVariableBlock?: WorkflowVariableBlockType
  agentOutputBlock?: AgentOutputBlockType
  hitlInputBlock?: HITLInputBlockType
  currentBlock?: CurrentBlockType
  errorMessageBlock?: ErrorMessageBlockType
  lastRunBlock?: LastRunBlockType
  isSupportFileVar?: boolean
  disableSlashPicker?: boolean
  disableBracePicker?: boolean
  shortcutPopups?: Array<{
    hotkey: HotkeyChord
    displayMode?: ShortcutPopupDisplayMode
    Popup: ComponentType<{ onClose: () => void; onInsert: ShortcutPopupInsertHandler }>
  }>
}

const PromptEditor = ({
  'aria-controls': ariaControls,
  'aria-haspopup': ariaHasPopup,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
  'aria-describedby': ariaDescribedBy,
  'aria-invalid': ariaInvalid,
  'aria-multiline': ariaMultiline,
  'aria-disabled': ariaDisabled,
  id,
  instanceId,
  children,
  compact,
  wrapperClassName,
  className,
  placeholder,
  placeholderClassName,
  style,
  value,
  editable = true,
  batchChanges = false,
  registerPromptFlush,
  onChange,
  onBlur,
  onFocus,
  contextBlock,
  queryBlock,
  requestURLBlock,
  historyBlock,
  variableBlock,
  rosterReferenceBlock,
  externalToolBlock,
  workflowVariableBlock,
  agentOutputBlock,
  hitlInputBlock,
  currentBlock,
  errorMessageBlock,
  lastRunBlock,
  isSupportFileVar,
  disableSlashPicker = false,
  disableBracePicker = false,
  shortcutPopups = [],
}: PromptEditorProps) => {
  const { eventEmitter } = useEventEmitterContextContext()
  const [extension] = useState(() =>
    defineExtension({
      name: 'prompt-editor',
      editable,
      theme: {
        paragraph: 'group-[.clamp]:line-clamp-5 group-focus/editable:line-clamp-none!',
      },
      namespace: 'prompt-editor',
      nodes: [
        CodeNode,
        CustomTextNode,
        {
          replace: TextNode,
          with: (node: TextNode) => new CustomTextNode(node.__text),
          withKlass: CustomTextNode,
        },
        ContextBlockNode,
        HistoryBlockNode,
        QueryBlockNode,
        RequestURLBlockNode,
        WorkflowVariableBlockNode,
        VariableValueBlockNode,
        RosterReferenceBlockNode,
        HITLInputNode,
        CurrentBlockNode,
        ErrorMessageBlockNode,
        LastRunBlockNode, // LastRunBlockNode is used for error message block replacement
        AgentOutputBlockNode,
      ],
      $initialEditorState: textToEditorState(value || ''),
      onError: (error: Error) => {
        throw error
      },
    }),
  )

  const changeTimeout = useTimeout()
  const pendingRef = useRef<{ text: string; value?: string } | undefined>(undefined)
  const emittedValuesRef = useRef<string[]>([])
  const onChangeRef = useRef(onChange)
  const valueRef = useRef(value)
  useLayoutEffect(() => {
    onChangeRef.current = onChange
    valueRef.current = value
    if (!editable || value === undefined) {
      changeTimeout.clear()
      pendingRef.current = undefined
      emittedValuesRef.current = []
    }
  }, [changeTimeout, editable, onChange, value])

  const consumeEmittedValue = useCallback(
    (incomingValue: string): boolean => {
      const emittedIndex = emittedValuesRef.current.indexOf(incomingValue)
      if (emittedIndex !== -1) {
        emittedValuesRef.current.splice(0, emittedIndex + 1)
        if (pendingRef.current) {
          if (pendingRef.current.text === incomingValue) {
            changeTimeout.clear()
            pendingRef.current = undefined
          } else {
            pendingRef.current = { ...pendingRef.current, value: incomingValue }
          }
        }
        return true
      }

      emittedValuesRef.current = []
      changeTimeout.clear()
      pendingRef.current = undefined
      return false
    },
    [changeTimeout],
  )

  const flushChange = useCallback(() => {
    changeTimeout.clear()
    const pending = pendingRef.current
    pendingRef.current = undefined
    if (pending && onChangeRef.current) {
      if (valueRef.current !== undefined) emittedValuesRef.current.push(pending.text)
      onChangeRef.current(pending.text)
    }
  }, [changeTimeout])

  useEffect(() => {
    if (!batchChanges) return
    const unregister = registerPromptFlush?.(flushChange)
    return () => {
      unregister?.()
      flushChange()
    }
  }, [batchChanges, flushChange, registerPromptFlush])

  const handleBlur = useCallback(() => {
    if (batchChanges) queueMicrotask(flushChange)
    onBlur?.()
  }, [batchChanges, flushChange, onBlur])

  const handleEditorChange = useCallback(
    (editorState: EditorState, editor: LexicalEditor, tags: Set<string>) => {
      if (tags.has(VALUE_SYNC_TAG) || editor.isComposing()) return

      const text = editorState.read(() => {
        return $getRoot()
          .getChildren()
          .map((p) => p.getTextContent())
          .join('\n')
      })
      if (!batchChanges) {
        if (onChange) {
          if (value !== undefined) emittedValuesRef.current.push(text)
          onChange(text)
        }
        return
      }

      const overdue = pendingRef.current && !changeTimeout.isStarted()
      pendingRef.current = text === value ? undefined : { text, value }
      if (!pendingRef.current || changeTimeout.isStarted()) return
      if (overdue) flushChange()
      else
        changeTimeout.start(250, () => {
          if (!editor.isComposing()) flushChange()
        })
    },
    [batchChanges, changeTimeout, flushChange, onChange, value],
  )

  useEffect(() => {
    eventEmitter?.emit({
      type: UPDATE_DATASETS_EVENT_EMITTER,
      payload: contextBlock?.datasets,
    })
  }, [eventEmitter, contextBlock?.datasets])
  useEffect(() => {
    eventEmitter?.emit({
      type: UPDATE_HISTORY_EVENT_EMITTER,
      payload: historyBlock?.history,
    })
  }, [eventEmitter, historyBlock?.history])

  const [floatingAnchorElem, setFloatingAnchorElem] = useState<HTMLDivElement | null>(null)

  const onRef = useCallback((nextFloatingAnchorElem: HTMLDivElement | null) => {
    setFloatingAnchorElem((currentFloatingAnchorElem) => {
      if (currentFloatingAnchorElem === nextFloatingAnchorElem) return currentFloatingAnchorElem

      return nextFloatingAnchorElem
    })
  }, [])

  return (
    <RosterReferenceBlockContext value={rosterReferenceBlock}>
      <WorkflowVariableWarningContext value={workflowVariableBlock?.getWarning}>
        <LexicalExtensionComposer extension={extension} contentEditable={null}>
          <div className={cn('relative', wrapperClassName)} ref={onRef}>
            <PromptEditorContent
              id={id}
              aria-controls={ariaControls}
              aria-haspopup={ariaHasPopup}
              aria-label={ariaLabel}
              aria-labelledby={ariaLabelledBy}
              aria-describedby={ariaDescribedBy}
              aria-invalid={ariaInvalid}
              aria-multiline={ariaMultiline}
              aria-disabled={ariaDisabled}
              compact={compact}
              className={className}
              placeholder={placeholder}
              placeholderClassName={placeholderClassName}
              style={style}
              shortcutPopups={shortcutPopups}
              contextBlock={contextBlock}
              queryBlock={queryBlock}
              requestURLBlock={requestURLBlock}
              historyBlock={historyBlock}
              variableBlock={variableBlock}
              rosterReferenceBlock={rosterReferenceBlock}
              externalToolBlock={externalToolBlock}
              workflowVariableBlock={workflowVariableBlock}
              agentOutputBlock={agentOutputBlock}
              hitlInputBlock={hitlInputBlock}
              currentBlock={currentBlock}
              errorMessageBlock={errorMessageBlock}
              lastRunBlock={lastRunBlock}
              isSupportFileVar={isSupportFileVar}
              disableSlashPicker={disableSlashPicker}
              disableBracePicker={disableBracePicker}
              onBlur={handleBlur}
              onFocus={onFocus}
              instanceId={instanceId}
              floatingAnchorElem={floatingAnchorElem}
              onEditorChange={handleEditorChange}
            />
            <ValueSyncPlugin value={value} consumeEmittedValue={consumeEmittedValue} />
            <EditableSyncPlugin editable={editable} />
            {children}
          </div>
        </LexicalExtensionComposer>
      </WorkflowVariableWarningContext>
    </RosterReferenceBlockContext>
  )
}

export default PromptEditor
