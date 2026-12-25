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
import { ContentEditable } from '@lexical/react/LexicalContentEditable'
import { LexicalErrorBoundary } from '@lexical/react/LexicalErrorBoundary'
import { HistoryPlugin } from '@lexical/react/LexicalHistoryPlugin'
import { OnChangePlugin } from '@lexical/react/LexicalOnChangePlugin'
import { RichTextPlugin } from '@lexical/react/LexicalRichTextPlugin'
import { AgentOutputBlock, AgentOutputBlockReplacementBlock } from './plugins/agent-output-block'
import ComponentPickerBlock from './plugins/component-picker-block'
import { ContextBlock } from './plugins/context-block'
import ContextBlockReplacementBlock from './plugins/context-block/context-block-replacement-block'
import { CurrentBlock } from './plugins/current-block'
import CurrentBlockReplacementBlock from './plugins/current-block/current-block-replacement-block'
import DraggableBlockPlugin from './plugins/draggable-plugin'
import { ErrorMessageBlock } from './plugins/error-message-block'
import ErrorMessageBlockReplacementBlock from './plugins/error-message-block/error-message-block-replacement-block'
import { HistoryBlock } from './plugins/history-block'
import HistoryBlockReplacementBlock from './plugins/history-block/history-block-replacement-block'
import { HITLInputBlock } from './plugins/hitl-input-block'
import HITLInputBlockReplacementBlock from './plugins/hitl-input-block/hitl-input-block-replacement-block'
import { LastRunBlock } from './plugins/last-run-block'
import LastRunReplacementBlock from './plugins/last-run-block/last-run-block-replacement-block'
import OnBlurBlock from './plugins/on-blur-or-focus-block'
import Placeholder from './plugins/placeholder'
import { QueryBlock } from './plugins/query-block'
import QueryBlockReplacementBlock from './plugins/query-block/query-block-replacement-block'
import { RequestURLBlock } from './plugins/request-url-block'
import RequestURLBlockReplacementBlock from './plugins/request-url-block/request-url-block-replacement-block'
import RosterReferenceBlock from './plugins/roster-reference-block'
import ShortcutsPopupPlugin from './plugins/shortcuts-popup-plugin'
import UpdateBlock from './plugins/update-block'
import VariableBlock from './plugins/variable-block'
import VariableValueBlock from './plugins/variable-value-block'
import { WorkflowVariableBlock } from './plugins/workflow-variable-block'
import WorkflowVariableBlockReplacementBlock from './plugins/workflow-variable-block/workflow-variable-block-replacement-block'

type ShortcutPopup = {
  hotkey: HotkeyChord
  displayMode?: ShortcutPopupDisplayMode
  Popup: ComponentType<{ onClose: () => void; onInsert: ShortcutPopupInsertHandler }>
}

type PromptEditorContentAriaProps = Pick<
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

type PromptEditorContentProps = PromptEditorContentAriaProps & {
  id?: string
  compact?: boolean
  className?: string
  placeholder?: string | ReactNode
  placeholderClassName?: string
  style?: CSSProperties
  shortcutPopups: ShortcutPopup[]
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
  onBlur?: () => void
  onFocus?: () => void
  instanceId?: string
  floatingAnchorElem: HTMLDivElement | null
  onEditorChange: (editorState: EditorState, editor: LexicalEditor, tags: Set<string>) => void
}

const getShortcutPopupKey = (
  hotkey: HotkeyChord,
  displayMode: ShortcutPopupDisplayMode | undefined,
  Popup: ComponentType<{ onClose: () => void; onInsert: ShortcutPopupInsertHandler }>,
) => {
  const popupKey = Popup.displayName ?? Popup.name ?? 'Popup'

  return `${popupKey}:${displayMode ?? 'default'}:${hotkey}`
}

const PromptEditorContent = ({
  'aria-controls': ariaControls,
  'aria-haspopup': ariaHasPopup,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
  'aria-describedby': ariaDescribedBy,
  'aria-invalid': ariaInvalid,
  'aria-multiline': ariaMultiline,
  'aria-disabled': ariaDisabled,
  id,
  compact,
  className,
  placeholder,
  placeholderClassName,
  style,
  shortcutPopups,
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
  disableSlashPicker,
  disableBracePicker,
  onBlur,
  onFocus,
  instanceId,
  floatingAnchorElem,
  onEditorChange,
}: PromptEditorContentProps) => {
  return (
    <>
      <RichTextPlugin
        contentEditable={
          <ContentEditable
            id={id}
            role="textbox"
            aria-controls={ariaControls}
            aria-haspopup={ariaHasPopup}
            aria-label={ariaLabel}
            aria-labelledby={ariaLabelledBy}
            aria-describedby={ariaDescribedBy}
            aria-invalid={ariaInvalid}
            aria-multiline={ariaMultiline}
            aria-disabled={ariaDisabled}
            className={cn(
              'group/editable text-text-secondary outline-hidden group-[.clamp]:max-h-24 group-[.clamp]:overflow-y-auto',
              compact ? 'text-[13px] leading-5' : 'text-sm/6',
              className,
            )}
            style={style || {}}
          />
        }
        placeholder={
          <Placeholder value={placeholder} className={placeholderClassName} compact={compact} />
        }
        ErrorBoundary={LexicalErrorBoundary}
      />
      {shortcutPopups.map(({ hotkey, displayMode, Popup }) => (
        <ShortcutsPopupPlugin
          key={getShortcutPopupKey(hotkey, displayMode, Popup)}
          hotkey={hotkey}
          displayMode={displayMode}
        >
          {(closePortal, onInsert) => <Popup onClose={closePortal} onInsert={onInsert} />}
        </ShortcutsPopupPlugin>
      ))}
      {!disableSlashPicker && (
        <ComponentPickerBlock
          triggerString="/"
          contextBlock={contextBlock}
          historyBlock={historyBlock}
          queryBlock={queryBlock}
          requestURLBlock={requestURLBlock}
          variableBlock={variableBlock}
          externalToolBlock={externalToolBlock}
          workflowVariableBlock={workflowVariableBlock}
          agentOutputBlock={agentOutputBlock}
          currentBlock={currentBlock}
          errorMessageBlock={errorMessageBlock}
          lastRunBlock={lastRunBlock}
          isSupportFileVar={isSupportFileVar}
        />
      )}
      {!disableBracePicker && (
        <ComponentPickerBlock
          triggerString="{"
          contextBlock={contextBlock}
          historyBlock={historyBlock}
          queryBlock={queryBlock}
          requestURLBlock={requestURLBlock}
          variableBlock={variableBlock}
          externalToolBlock={externalToolBlock}
          workflowVariableBlock={workflowVariableBlock}
          agentOutputBlock={agentOutputBlock}
          currentBlock={currentBlock}
          errorMessageBlock={errorMessageBlock}
          lastRunBlock={lastRunBlock}
          isSupportFileVar={isSupportFileVar}
        />
      )}
      {contextBlock?.show && (
        <>
          <ContextBlock {...contextBlock} />
          <ContextBlockReplacementBlock {...contextBlock} />
        </>
      )}
      {queryBlock?.show && (
        <>
          <QueryBlock {...queryBlock} />
          <QueryBlockReplacementBlock />
        </>
      )}
      {historyBlock?.show && (
        <>
          <HistoryBlock {...historyBlock} />
          <HistoryBlockReplacementBlock {...historyBlock} />
        </>
      )}
      {(variableBlock?.show || externalToolBlock?.show) && (
        <>
          <VariableBlock />
          <VariableValueBlock />
        </>
      )}
      {rosterReferenceBlock?.show && <RosterReferenceBlock />}
      {workflowVariableBlock?.show && (
        <>
          <WorkflowVariableBlock {...workflowVariableBlock} />
          <WorkflowVariableBlockReplacementBlock {...workflowVariableBlock} />
        </>
      )}
      {agentOutputBlock?.show && (
        <>
          <AgentOutputBlock {...agentOutputBlock} />
          <AgentOutputBlockReplacementBlock {...agentOutputBlock} />
        </>
      )}
      {hitlInputBlock?.show && (
        <>
          <HITLInputBlock {...hitlInputBlock} />
          <HITLInputBlockReplacementBlock {...hitlInputBlock} />
        </>
      )}
      {currentBlock?.show && (
        <>
          <CurrentBlock {...currentBlock} />
          <CurrentBlockReplacementBlock {...currentBlock} />
        </>
      )}
      {requestURLBlock?.show && (
        <>
          <RequestURLBlock {...requestURLBlock} />
          <RequestURLBlockReplacementBlock {...requestURLBlock} />
        </>
      )}
      {errorMessageBlock?.show && (
        <>
          <ErrorMessageBlock {...errorMessageBlock} />
          <ErrorMessageBlockReplacementBlock {...errorMessageBlock} />
        </>
      )}
      {lastRunBlock?.show && (
        <>
          <LastRunBlock {...lastRunBlock} />
          <LastRunReplacementBlock {...lastRunBlock} />
        </>
      )}
      {isSupportFileVar && <VariableValueBlock />}
      <OnChangePlugin ignoreSelectionChange onChange={onEditorChange} />
      <OnBlurBlock onBlur={onBlur} onFocus={onFocus} />
      <UpdateBlock instanceId={instanceId} />
      <HistoryPlugin />
      {floatingAnchorElem && <DraggableBlockPlugin anchorElem={floatingAnchorElem} />}
    </>
  )
}

export default PromptEditorContent
