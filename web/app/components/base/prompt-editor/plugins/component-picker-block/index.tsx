import type { PopoverChangeEventDetails, PopoverPositionerProps } from '@langgenius/dify-ui/popover'
import type { MenuRenderFn, MenuResolution } from '@lexical/react/LexicalTypeaheadMenuPlugin'
import type { LexicalEditor, TextNode } from 'lexical'
import type {
  AgentOutputBlockType,
  ContextBlockType,
  CurrentBlockType,
  ErrorMessageBlockType,
  ExternalToolBlockType,
  HistoryBlockType,
  LastRunBlockType,
  MenuTextMatch,
  QueryBlockType,
  RequestURLBlockType,
  VariableBlockType,
  WorkflowVariableBlockType,
} from '../../types'
import type { PickerBlockMenuOption } from './menu'
import type { Var } from '@/app/components/workflow/types'
import {
  Popover,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
} from '@langgenius/dify-ui/popover'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { LexicalTypeaheadMenuPlugin } from '@lexical/react/LexicalTypeaheadMenuPlugin'
import { mergeRegister } from '@lexical/utils'
import { BLUR_COMMAND, COMMAND_PRIORITY_EDITOR, FOCUS_COMMAND, KEY_ESCAPE_COMMAND } from 'lexical'
import { Fragment, memo, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { GeneratorType } from '@/app/components/app/configuration/config/automatic/types'
import VarReferenceVars, {
  VAR_REFERENCE_CHILD_POPUP_CLASS_NAME,
} from '@/app/components/workflow/nodes/_base/components/variable/var-reference-vars'
import { normalizeSpecialVariableSelector } from '@/app/components/workflow/nodes/_base/components/variable/var-reference-vars.helpers'
import { useBasicTypeaheadTriggerMatch } from '../../hooks'
import { $splitNodeContainingQuery } from '../../utils'
import { INSERT_AGENT_OUTPUT_BLOCK_COMMAND } from '../agent-output-block/commands'
import { INSERT_CURRENT_BLOCK_COMMAND } from '../current-block/commands'
import { INSERT_ERROR_MESSAGE_BLOCK_COMMAND } from '../error-message-block/commands'
import { INSERT_LAST_RUN_BLOCK_COMMAND } from '../last-run-block/commands'
import { INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND } from '../workflow-variable-block/commands'
import { useOptions } from './hooks'

type ComponentPickerProps = {
  triggerString: string
  contextBlock?: ContextBlockType
  queryBlock?: QueryBlockType
  requestURLBlock?: RequestURLBlockType
  historyBlock?: HistoryBlockType
  variableBlock?: VariableBlockType
  externalToolBlock?: ExternalToolBlockType
  workflowVariableBlock?: WorkflowVariableBlockType
  agentOutputBlock?: AgentOutputBlockType
  currentBlock?: CurrentBlockType
  errorMessageBlock?: ErrorMessageBlockType
  lastRunBlock?: LastRunBlockType
  isSupportFileVar?: boolean
}
const PICKER_COLLISION_AVOIDANCE = {
  side: 'flip',
  align: 'shift',
  fallbackAxisSide: 'none',
} as const satisfies PopoverPositionerProps['collisionAvoidance']

function getTriggerRect(root: HTMLElement | null, resolution: MenuResolution | null): DOMRect {
  if (resolution) {
    const rect = resolution.getRect()
    if (rect.width > 0 || rect.height > 0) return rect
  }
  const selection = root?.ownerDocument.getSelection()
  if (
    root &&
    selection &&
    selection.rangeCount > 0 &&
    selection.anchorNode &&
    root.contains(selection.anchorNode)
  ) {
    const rect = selection.getRangeAt(0).getBoundingClientRect()
    if (rect.width > 0 || rect.height > 0) return rect
  }
  return root?.getBoundingClientRect() ?? new DOMRect()
}

const ComponentPicker = ({
  triggerString,
  contextBlock,
  queryBlock,
  requestURLBlock,
  historyBlock,
  variableBlock,
  externalToolBlock,
  workflowVariableBlock,
  agentOutputBlock,
  currentBlock,
  errorMessageBlock,
  lastRunBlock,
  isSupportFileVar,
}: ComponentPickerProps) => {
  const { t } = useTranslation(['workflow', 'workflowAgent'])
  const pickerId = useId()
  const [editor] = useLexicalComposerContext()
  const [keyboardTarget, setKeyboardTarget] = useState<HTMLElement | null>(null)
  const [resolution, setResolution] = useState<MenuResolution | null>(null)
  useEffect(() => editor.registerRootListener(setKeyboardTarget), [editor])

  const virtualAnchor = useMemo(
    () =>
      keyboardTarget
        ? {
            contextElement: keyboardTarget,
            getBoundingClientRect: () => getTriggerRect(keyboardTarget, resolution),
          }
        : null,
    [keyboardTarget, resolution],
  )
  const triggerMatchRef = useRef<MenuTextMatch | null>(null)
  const baseCheckForTriggerMatch = useBasicTypeaheadTriggerMatch(triggerString, {
    minLength: 0,
    maxLength: 75,
    requireTriggerBoundary: triggerString === '/',
  })
  const checkForTriggerMatch = useCallback(
    (text: string, editor: LexicalEditor) => {
      const match = baseCheckForTriggerMatch(text, editor)
      triggerMatchRef.current = match
      return match
    },
    [baseCheckForTriggerMatch],
  )

  const [queryString, setQueryString] = useState<string | null>(null)
  const [blurHidden, setBlurHidden] = useState(false)
  const blurTimeout = useTimeout()
  const showAgentOutputAction = triggerString === '/' && agentOutputBlock?.show

  useEffect(() => {
    const unregister = mergeRegister(
      editor.registerCommand(
        BLUR_COMMAND,
        (event) => {
          const target = event?.relatedTarget as HTMLElement
          const isVariableMenuTarget =
            target?.classList?.contains('var-search-input') ||
            target?.closest?.(`.${VAR_REFERENCE_CHILD_POPUP_CLASS_NAME}`)
          if (isVariableMenuTarget) blurTimeout.clear()
          else blurTimeout.start(200, () => setBlurHidden(true))
          return false
        },
        COMMAND_PRIORITY_EDITOR,
      ),
      editor.registerCommand(
        FOCUS_COMMAND,
        () => {
          blurTimeout.clear()
          setBlurHidden(false)
          return false
        },
        COMMAND_PRIORITY_EDITOR,
      ),
    )

    return () => {
      blurTimeout.clear()
      unregister()
    }
  }, [editor, blurTimeout])

  const { allFlattenOptions, workflowVariableOptions } = useOptions(
    contextBlock,
    queryBlock,
    historyBlock,
    variableBlock,
    externalToolBlock,
    workflowVariableBlock,
    requestURLBlock,
    currentBlock,
    errorMessageBlock,
    lastRunBlock,
    queryString || undefined,
  )

  const onSelectOption = useCallback(
    (
      selectedOption: PickerBlockMenuOption,
      nodeToRemove: TextNode | null,
      closeMenu: () => void,
    ) => {
      editor.update(() => {
        if (nodeToRemove && selectedOption?.key) nodeToRemove.remove()

        selectedOption.onSelectMenuOption()
        closeMenu()
      })
    },
    [editor],
  )

  const filterWorkflowVar = workflowVariableBlock?.filterVar
  const handleSelectWorkflowVariable = useCallback(
    (variables: string[], variable: Var) => {
      const selector = filterWorkflowVar ? normalizeSpecialVariableSelector(variables) : variables
      if (filterWorkflowVar && !filterWorkflowVar(variable, selector)) return

      editor.update(() => {
        const currentTriggerMatch =
          triggerMatchRef.current ?? checkForTriggerMatch(triggerString, editor)
        const needRemove = currentTriggerMatch
          ? $splitNodeContainingQuery(currentTriggerMatch)
          : null
        if (needRemove) needRemove.remove()
      })
      const isFlat = selector.length === 1
      if (isFlat) {
        const varName = selector[0]
        if (varName === 'current') editor.dispatchCommand(INSERT_CURRENT_BLOCK_COMMAND, undefined)
        else if (varName === 'error_message')
          editor.dispatchCommand(INSERT_ERROR_MESSAGE_BLOCK_COMMAND, undefined)
        else if (varName === 'last_run')
          editor.dispatchCommand(INSERT_LAST_RUN_BLOCK_COMMAND, undefined)
      } else if (
        !filterWorkflowVar &&
        (selector[1] === 'sys.query' || selector[1] === 'sys.files')
      ) {
        editor.dispatchCommand(INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND, [selector[1]])
      } else {
        editor.dispatchCommand(INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND, selector)
      }
    },
    [editor, checkForTriggerMatch, triggerString, filterWorkflowVar],
  )

  const resetTypeaheadState = useCallback(() => {
    triggerMatchRef.current = null
    setQueryString(null)
    setBlurHidden(true)
  }, [])

  const handleClose = useCallback(() => {
    const escapeEvent = new KeyboardEvent('keydown', { key: 'Escape' })
    editor.dispatchCommand(KEY_ESCAPE_COMMAND, escapeEvent)
  }, [editor])

  const handleOpenChange = useCallback(
    (open: boolean, details: PopoverChangeEventDetails) => {
      if (open) return
      if (details.reason === 'focus-out') {
        details.cancel()
        return
      }
      if (
        details.reason === 'outside-press' &&
        details.event instanceof Event &&
        details.event.target instanceof Node &&
        editor.getRootElement()?.contains(details.event.target)
      ) {
        details.cancel()
        return
      }
      handleClose()
    },
    [editor, handleClose],
  )

  const showWorkflowVariables = workflowVariableBlock?.show
  const showManageInputField = workflowVariableBlock?.showManageInputField
  const onManageInputField = workflowVariableBlock?.onManageInputField
  const hasVisibleMenu = Boolean(
    resolution &&
    !blurHidden &&
    (allFlattenOptions.length || showWorkflowVariables || showAgentOutputAction),
  )

  useEffect(() => {
    if (!keyboardTarget || !hasVisibleMenu) return

    const syncAriaControls = () => {
      const current = keyboardTarget.getAttribute('aria-controls')
      if (!current || current === 'typeahead-menu')
        keyboardTarget.setAttribute('aria-controls', pickerId)
    }

    syncAriaControls()
    const observer = new MutationObserver(syncAriaControls)
    observer.observe(keyboardTarget, { attributes: true, attributeFilter: ['aria-controls'] })

    return () => {
      observer.disconnect()
      if (keyboardTarget.getAttribute('aria-controls') === pickerId)
        keyboardTarget.removeAttribute('aria-controls')
    }
  }, [keyboardTarget, hasVisibleMenu, pickerId])

  const renderMenu = useCallback<MenuRenderFn<PickerBlockMenuOption>>(
    (anchorElementRef, { options, selectedIndex, selectOptionAndCleanUp, setHighlightedIndex }) => {
      const effectiveQueryString = triggerMatchRef.current?.matchingString ?? queryString

      const isMenuOpen = Boolean(
        !blurHidden &&
        anchorElementRef.current &&
        (allFlattenOptions.length || showWorkflowVariables || showAgentOutputAction),
      )

      return (
        <Popover open={isMenuOpen} modal={false} onOpenChange={handleOpenChange}>
          <PopoverPortal>
            <PopoverPositioner
              anchor={virtualAnchor}
              side="bottom"
              align="start"
              sideOffset={0}
              collisionPadding={8}
              collisionAvoidance={PICKER_COLLISION_AVOIDANCE}
            >
              <PopoverPopup
                id={pickerId}
                role="listbox"
                aria-label="Typeahead menu"
                initialFocus={false}
                finalFocus={false}
                className="w-65 rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 shadow-lg transition-none"
              >
                {showWorkflowVariables && (
                  <div className="p-1">
                    <VarReferenceVars
                      hideSearch={triggerString === '/'}
                      keyboardTarget={keyboardTarget}
                      searchText={triggerString === '/' ? effectiveQueryString || '' : undefined}
                      searchBoxClassName="mt-1"
                      vars={workflowVariableOptions}
                      onChange={(variables, variable) => {
                        handleSelectWorkflowVariable(variables, variable)
                      }}
                      filterVar={filterWorkflowVar}
                      maxHeightClass="max-h-[34vh]"
                      isSupportFileVar={isSupportFileVar}
                      onClose={handleClose}
                      onBlur={handleClose}
                      showManageInputField={showManageInputField}
                      onManageInputField={onManageInputField}
                      isInCodeGeneratorInstructionEditor={
                        currentBlock?.generatorType === GeneratorType.code
                      }
                    />
                  </div>
                )}
                {showWorkflowVariables && !!options.length && (
                  <div className="my-1 h-px w-full -translate-x-1 bg-divider-subtle"></div>
                )}
                {!!options.length && (
                  <div>
                    {options.map((option, index) => (
                      <Fragment key={option.key}>
                        {
                          // Divider
                          index !== 0 && options.at(index - 1)?.group !== option.group && (
                            <div className="my-1 h-px w-full -translate-x-1 bg-divider-subtle"></div>
                          )
                        }
                        {option.renderMenuOption({
                          queryString: effectiveQueryString,
                          isSelected: showWorkflowVariables ? false : selectedIndex === index,
                          onSelect: () => {
                            selectOptionAndCleanUp(option)
                          },
                          onSetHighlight: () => {
                            setHighlightedIndex(index)
                          },
                        })}
                      </Fragment>
                    ))}
                  </div>
                )}
                {showAgentOutputAction && (
                  <div className="mt-1 border-t border-divider-subtle p-1">
                    <button
                      type="button"
                      className="flex h-6 w-full items-center gap-1 rounded-md py-1 ps-3 pe-1 text-start system-sm-regular text-text-secondary hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => {
                        editor.update(() => {
                          const currentTriggerMatch =
                            triggerMatchRef.current ?? checkForTriggerMatch(triggerString, editor)
                          const needRemove = currentTriggerMatch
                            ? $splitNodeContainingQuery(currentTriggerMatch)
                            : null
                          if (needRemove) needRemove.remove()
                        })
                        editor.dispatchCommand(INSERT_AGENT_OUTPUT_BLOCK_COMMAND, undefined)
                        resetTypeaheadState()
                      }}
                    >
                      <span aria-hidden="true" className="i-ri-add-line size-4 shrink-0" />
                      <span className="min-w-0 flex-1 truncate">
                        {t(($) => $['nodes.agent.outputVars.newOutput'], { ns: 'workflowAgent' })}
                      </span>
                      <span
                        aria-hidden="true"
                        className="i-ri-question-line size-3.5 shrink-0 text-text-quaternary"
                      />
                    </button>
                  </div>
                )}
              </PopoverPopup>
            </PopoverPositioner>
          </PopoverPortal>
        </Popover>
      )
    },
    [
      blurHidden,
      allFlattenOptions.length,
      showWorkflowVariables,
      showAgentOutputAction,
      handleOpenChange,
      pickerId,
      virtualAnchor,
      workflowVariableOptions,
      isSupportFileVar,
      handleClose,
      currentBlock?.generatorType,
      handleSelectWorkflowVariable,
      keyboardTarget,
      queryString,
      triggerString,
      showManageInputField,
      onManageInputField,
      filterWorkflowVar,
      editor,
      checkForTriggerMatch,
      t,
      resetTypeaheadState,
    ],
  )

  const handleMenuClose = useCallback(() => {
    setResolution(null)
  }, [])

  return (
    <LexicalTypeaheadMenuPlugin
      options={allFlattenOptions}
      onQueryChange={setQueryString}
      onSelectOption={onSelectOption}
      onOpen={setResolution}
      onClose={handleMenuClose}
      // Base UI PopoverPortal owns the rendered listbox surface; hide Lexical's empty legacy anchor container.
      anchorClassName="hidden!"
      menuRenderFn={renderMenu}
      triggerFn={checkForTriggerMatch}
    />
  )
}

export default memo(ComponentPicker)
