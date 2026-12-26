import type { MouseEvent } from 'react'
import type {
  AgentOutputBlockType,
  ContextBlockType,
  CurrentBlockType,
  ErrorMessageBlockType,
  ExternalToolBlockType,
  HistoryBlockType,
  LastRunBlockType,
  QueryBlockType,
  RequestURLBlockType,
  VariableBlockType,
  WorkflowVariableBlockType,
} from '../../types'
import type { InlineTriggerRule } from '../inline-trigger-menu/types'
import type { PickerMenuOption } from './hooks'
import type { ValueSelector, Var } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { Fragment, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { GeneratorType } from '@/app/components/app/configuration/config/automatic/types'
import VarReferenceVars, {
  VAR_REFERENCE_CHILD_POPUP_CLASS_NAME,
} from '@/app/components/workflow/nodes/_base/components/variable/var-reference-vars'
import {
  filterReferenceVars,
  flattenStructuredFields,
  getVariableStructuredOutput,
  normalizeSpecialVariableSelector,
  resolveSelectedChildVar,
  resolveVariableValueSelector,
} from '@/app/components/workflow/nodes/_base/components/variable/var-reference-vars.helpers'
import { INSERT_AGENT_OUTPUT_BLOCK_COMMAND } from '../agent-output-block/commands'
import { INSERT_CURRENT_BLOCK_COMMAND } from '../current-block/commands'
import { INSERT_ERROR_MESSAGE_BLOCK_COMMAND } from '../error-message-block/commands'
import { useInlineTriggerMenuContext } from '../inline-trigger-menu/context'
import {
  InlineTriggerMenuPopup,
  InlineTriggerMenuRoot,
} from '../inline-trigger-menu/inline-trigger-menu'
import { useInlineMenuKeyboard } from '../inline-trigger-menu/use-inline-menu-keyboard'
import { INSERT_LAST_RUN_BLOCK_COMMAND } from '../last-run-block/commands'
import { INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND } from '../workflow-variable-block/commands'
import { useOptions } from './hooks'
import { PromptMenuItem } from './prompt-option'
import { VariableMenuItem } from './variable-option'

type ComponentPickerProps = {
  disableSlashPicker?: boolean
  disableBracePicker?: boolean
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

type FlatNavigableEntry =
  | {
      kind: 'workflow-var'
      id: string
      index: number
      disabled: boolean
      nodeId: string
      isFlat?: boolean
      variable: Var
      valueSelector: ValueSelector | undefined
      structuredOutput: ReturnType<typeof getVariableStructuredOutput>
    }
  | {
      kind: 'option'
      id: string
      index: number
      disabled: boolean
      option: PickerMenuOption
    }
  | {
      kind: 'agent-output'
      id: string
      index: number
      disabled: false
    }
  | {
      kind: 'manage-input-field'
      id: string
      index: number
      disabled: false
    }

const SLASH_RULE: InlineTriggerRule = { char: '/', requireBoundary: true }
const BRACE_RULE: InlineTriggerRule = { char: '{', requireBoundary: false }

function isInsideNestedVariablePopup(target: Node): boolean {
  return (
    target instanceof Element && Boolean(target.closest(`.${VAR_REFERENCE_CHILD_POPUP_CLASS_NAME}`))
  )
}

type ComponentPickerContentProps = Omit<
  ComponentPickerProps,
  'disableSlashPicker' | 'disableBracePicker'
>

function ComponentPickerContent({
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
}: ComponentPickerContentProps) {
  const { t } = useTranslation(['workflowAgent', 'pipeline'])
  const listboxId = useId()
  const optionIdPrefix = `${listboxId}-opt-`
  const childListboxId = `${listboxId}-child`
  const childOptionIdPrefix = `${childListboxId}-opt-`
  const [editor] = useLexicalComposerContext()
  const { session, dismiss, replaceMatch } = useInlineTriggerMenuContext()

  // Keyed by monotonic session.id + query so every open/reopen/filter transition starts clean
  // with zero reset effects or prop-drilled refs.
  const [highlightState, setHighlightState] = useState<{ key: string; index: number } | null>(null)
  const [submenuState, setSubmenuState] = useState<{
    key: string
    parentIndex: number
    childIndex: number | null
    source: 'pointer' | 'keyboard'
  } | null>(null)
  const submenuCloseTimeout = useTimeout()
  // Tracks the last pointer position within the active session so moving the mouse onto any row
  // immediately highlights it, while a stationary cursor under the popup never steals keyboard focus.
  const pointerPosRef = useRef<{ sessionId: number; x: number; y: number } | null>(null)

  const queryString = session?.query ?? ''
  const sessionId = session?.id ?? -1
  const resetKey = session ? `${session.id}:${queryString}` : ''

  const showWorkflowVariables = Boolean(workflowVariableBlock?.show)
  const showManageInputField = Boolean(
    showWorkflowVariables && workflowVariableBlock?.showManageInputField,
  )
  const onManageInputField = workflowVariableBlock?.onManageInputField
  const filterWorkflowVar = workflowVariableBlock?.filterVar
  const showAgentOutputAction = session?.trigger === '/' && Boolean(agentOutputBlock?.show)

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

  const filteredWorkflowVars = showWorkflowVariables
    ? filterReferenceVars(workflowVariableOptions, queryString)
    : []

  const navigableEntries: FlatNavigableEntry[] = []
  for (const node of filteredWorkflowVars) {
    for (const variable of node.vars) {
      const index = navigableEntries.length
      const structuredOutput = getVariableStructuredOutput(variable)
      const valueSelector = resolveVariableValueSelector({
        itemData: variable,
        isFlat: node.isFlat,
        isSupportFileVar,
        nodeId: node.nodeId,
        objPath: [],
        filterVar: filterWorkflowVar,
      })
      navigableEntries.push({
        kind: 'workflow-var',
        id: `${optionIdPrefix}${index}`,
        index,
        disabled: !valueSelector && !structuredOutput,
        nodeId: node.nodeId,
        isFlat: node.isFlat,
        variable,
        valueSelector,
        structuredOutput,
      })
    }
  }
  const optionBaseIndex = navigableEntries.length
  for (const option of allFlattenOptions) {
    const index = navigableEntries.length
    navigableEntries.push({
      kind: 'option',
      id: `${optionIdPrefix}${index}`,
      index,
      disabled: option.disabled,
      option,
    })
  }
  const agentOutputEntryIndex = showAgentOutputAction ? navigableEntries.length : -1
  if (showAgentOutputAction) {
    navigableEntries.push({
      kind: 'agent-output',
      id: `${optionIdPrefix}${agentOutputEntryIndex}`,
      index: agentOutputEntryIndex,
      disabled: false,
    })
  }
  const manageInputFieldEntryIndex = showManageInputField ? navigableEntries.length : -1
  if (showManageInputField) {
    navigableEntries.push({
      kind: 'manage-input-field',
      id: `${optionIdPrefix}${manageInputFieldEntryIndex}`,
      index: manageInputFieldEntryIndex,
      disabled: false,
    })
  }

  const enabledEntries = navigableEntries.filter((entry) => !entry.disabled)
  const preferredIndex = highlightState?.key === resetKey ? highlightState.index : null
  const activeEntry =
    (preferredIndex !== null
      ? enabledEntries.find((entry) => entry.index === preferredIndex)
      : undefined) ??
    enabledEntries[0] ??
    null
  const effectiveActiveIndex = activeEntry?.index ?? -1

  const activeSubmenu = submenuState?.key === resetKey ? submenuState : null
  const isSubmenuKeyboardActive = activeSubmenu !== null && activeSubmenu.childIndex !== null
  const activeSubmenuParent =
    activeSubmenu !== null ? navigableEntries[activeSubmenu.parentIndex] : undefined
  const getSelectableChildFields = (
    entry: Extract<FlatNavigableEntry, { kind: 'workflow-var' }>,
  ) => {
    if (!entry.structuredOutput) return []
    const allFields = flattenStructuredFields(
      [entry.nodeId, entry.variable.variable],
      entry.structuredOutput,
    )
    if (!filterWorkflowVar) return allFields
    const selectable = allFields.filter((field) => {
      const selector = normalizeSpecialVariableSelector(field.valueSelector)
      const selectedItem = resolveSelectedChildVar(entry.variable, field.valueSelector, field.field)
      return filterWorkflowVar(selectedItem, selector)
    })
    return selectable.length > 0 ? selectable : allFields
  }
  const activeSubmenuFields =
    activeSubmenuParent?.kind === 'workflow-var'
      ? getSelectableChildFields(activeSubmenuParent)
      : []
  const activeChildField =
    isSubmenuKeyboardActive && activeSubmenuFields.length > 0
      ? activeSubmenuFields[Math.min(activeSubmenu.childIndex!, activeSubmenuFields.length - 1)]
      : undefined
  const activeChildOptionId = activeChildField
    ? `${childOptionIdPrefix}${activeChildField.key}`
    : undefined

  const isMenuOpen = Boolean(
    session && (allFlattenOptions.length > 0 || showWorkflowVariables || showAgentOutputAction),
  )

  const activeDescendantId = isSubmenuKeyboardActive ? activeChildOptionId : activeEntry?.id
  const activeAriaControlsId = isSubmenuKeyboardActive ? childListboxId : listboxId

  useEffect(() => {
    if (!isMenuOpen || !activeDescendantId) return
    const activeElement = editor.getRootElement()?.ownerDocument.getElementById(activeDescendantId)
    activeElement?.scrollIntoView?.({ block: 'nearest' })
  }, [activeDescendantId, editor, isMenuOpen])

  const closeSubmenu = () => {
    submenuCloseTimeout.clear()
    setSubmenuState(null)
  }

  const handleSelectWorkflowVariable = (variables: ValueSelector, variable: Var) => {
    const selector = filterWorkflowVar ? normalizeSpecialVariableSelector(variables) : variables
    if (filterWorkflowVar && !filterWorkflowVar(variable, selector)) return

    closeSubmenu()
    replaceMatch(() => {
      if (selector.length === 1) {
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
    })
  }

  const handleSelectOption = (option: PickerMenuOption) => {
    if (option.disabled) return
    closeSubmenu()
    replaceMatch(() => option.onSelect())
  }

  const handleInsertAgentOutput = () => {
    closeSubmenu()
    replaceMatch(() => {
      editor.dispatchCommand(INSERT_AGENT_OUTPUT_BLOCK_COMMAND, undefined)
    })
  }

  const handleManageInputField = () => {
    closeSubmenu()
    dismiss()
    onManageInputField?.()
  }

  const openSubmenuForEntry = (entry: Extract<FlatNavigableEntry, { kind: 'workflow-var' }>) => {
    const fields = getSelectableChildFields(entry)
    if (!fields.length) return false
    submenuCloseTimeout.clear()
    setSubmenuState({
      key: resetKey,
      parentIndex: entry.index,
      childIndex: 0,
      source: 'keyboard',
    })
    return true
  }

  const moveActiveIndex = (delta: 1 | -1) => {
    if (isSubmenuKeyboardActive && activeSubmenuFields.length > 0) {
      submenuCloseTimeout.clear()
      const nextChild =
        (activeSubmenu.childIndex! + delta + activeSubmenuFields.length) %
        activeSubmenuFields.length
      setSubmenuState({
        key: resetKey,
        parentIndex: activeSubmenu.parentIndex,
        childIndex: nextChild,
        source: 'keyboard',
      })
      return true
    }

    if (!enabledEntries.length) return false
    if (activeSubmenu) closeSubmenu()
    const currentPos = enabledEntries.findIndex((entry) => entry.index === effectiveActiveIndex)
    const nextPos =
      currentPos === -1
        ? delta === 1
          ? 0
          : enabledEntries.length - 1
        : (currentPos + delta + enabledEntries.length) % enabledEntries.length
    setHighlightState({ key: resetKey, index: enabledEntries[nextPos]!.index })
    return true
  }

  const handleConfirm = () => {
    if (
      isSubmenuKeyboardActive &&
      activeChildField &&
      activeSubmenuParent?.kind === 'workflow-var'
    ) {
      const selector = filterWorkflowVar
        ? normalizeSpecialVariableSelector(activeChildField.valueSelector)
        : activeChildField.valueSelector
      const selectedItem = resolveSelectedChildVar(
        activeSubmenuParent.variable,
        activeChildField.valueSelector,
        activeChildField.field,
      )
      if (!filterWorkflowVar || filterWorkflowVar(selectedItem, selector))
        handleSelectWorkflowVariable(selector, selectedItem)
      return true
    }

    if (!activeEntry || activeEntry.disabled) {
      dismiss()
      return false
    }

    if (activeEntry.kind === 'option') {
      handleSelectOption(activeEntry.option)
      return true
    }

    if (activeEntry.kind === 'agent-output') {
      handleInsertAgentOutput()
      return true
    }

    if (activeEntry.kind === 'manage-input-field') {
      handleManageInputField()
      return true
    }

    if (activeEntry.valueSelector) {
      handleSelectWorkflowVariable(activeEntry.valueSelector, activeEntry.variable)
      return true
    }

    // When a parent object variable is rejected by filterVar but has selectable child fields,
    // Enter expands the child panel instead of silently doing nothing.
    return openSubmenuForEntry(activeEntry)
  }

  useInlineMenuKeyboard({
    open: isMenuOpen,
    onArrowDown: () => moveActiveIndex(1),
    onArrowUp: () => moveActiveIndex(-1),
    onHome: () => {
      if (isSubmenuKeyboardActive && activeSubmenuFields.length > 0) {
        submenuCloseTimeout.clear()
        setSubmenuState({
          key: resetKey,
          parentIndex: activeSubmenu.parentIndex,
          childIndex: 0,
          source: 'keyboard',
        })
        return true
      }
      if (!enabledEntries.length) return false
      if (activeSubmenu) closeSubmenu()
      setHighlightState({ key: resetKey, index: enabledEntries[0]!.index })
      return true
    },
    onEnd: () => {
      if (isSubmenuKeyboardActive && activeSubmenuFields.length > 0) {
        submenuCloseTimeout.clear()
        setSubmenuState({
          key: resetKey,
          parentIndex: activeSubmenu.parentIndex,
          childIndex: activeSubmenuFields.length - 1,
          source: 'keyboard',
        })
        return true
      }
      if (!enabledEntries.length) return false
      if (activeSubmenu) closeSubmenu()
      setHighlightState({ key: resetKey, index: enabledEntries[enabledEntries.length - 1]!.index })
      return true
    },
    onArrowRight: () => {
      if (isSubmenuKeyboardActive || !activeEntry || activeEntry.kind !== 'workflow-var')
        return false
      return openSubmenuForEntry(activeEntry)
    },
    onArrowLeft: () => {
      if (!activeSubmenu) return false
      setHighlightState({ key: resetKey, index: activeSubmenu.parentIndex })
      closeSubmenu()
      return true
    },
    onEnter: handleConfirm,
    onTab: (event) => {
      if (event?.shiftKey) {
        closeSubmenu()
        dismiss()
        return false
      }
      if (isSubmenuKeyboardActive && activeChildField) return handleConfirm()
      if (!activeEntry || activeEntry.disabled) {
        closeSubmenu()
        dismiss()
        return false
      }
      return handleConfirm()
    },
    onEscape: () => {
      closeSubmenu()
      dismiss()
      return true
    },
  })

  const handleListboxMouseMove = (event: MouseEvent<HTMLDivElement>) => {
    const prev = pointerPosRef.current
    if (
      prev &&
      prev.sessionId === sessionId &&
      prev.x === event.clientX &&
      prev.y === event.clientY
    )
      return
    pointerPosRef.current = { sessionId, x: event.clientX, y: event.clientY }

    const optionElement = (event.target as Element | null)?.closest<HTMLElement>(
      '[data-option-index]',
    )
    if (!optionElement) return
    const index = Number(optionElement.dataset.optionIndex)
    if (!Number.isInteger(index)) return
    const entry = navigableEntries[index]
    if (!entry || entry.disabled) return
    if (effectiveActiveIndex !== index) setHighlightState({ key: resetKey, index })
    if (activeSubmenu && activeSubmenu.parentIndex !== index) closeSubmenu()
  }

  const controlledSelection = {
    optionIdPrefix,
    activeIndex: effectiveActiveIndex,
    openSubmenuIndex: activeSubmenu?.parentIndex ?? null,
    isSubmenuKeyboardActive,
    childListboxId,
    childOptionIdPrefix,
    activeChildKey: activeChildField?.key,
    onSubmenuPointerEnter: (index: number) => {
      submenuCloseTimeout.clear()
      setSubmenuState((current) =>
        current?.key === resetKey && current.parentIndex === index
          ? current
          : { key: resetKey, parentIndex: index, childIndex: null, source: 'pointer' },
      )
    },
    onSubmenuPointerLeave: (index: number) => {
      submenuCloseTimeout.start(100, () => {
        setSubmenuState((current) =>
          current?.key === resetKey && current.parentIndex === index && current.source === 'pointer'
            ? null
            : current,
        )
      })
    },
    onSubmenuPopupPointerEnter: (index: number) => {
      if (activeSubmenu?.parentIndex === index) submenuCloseTimeout.clear()
    },
    onHighlightChild: (key: string) => {
      submenuCloseTimeout.clear()
      if (!activeSubmenu) return
      const nextChildIndex = activeSubmenuFields.findIndex((field) => field.key === key)
      if (nextChildIndex >= 0) {
        setSubmenuState({
          key: resetKey,
          parentIndex: activeSubmenu.parentIndex,
          childIndex: nextChildIndex,
          source: activeSubmenu.source,
        })
      }
    },
  }

  const extraOptions = allFlattenOptions.length > 0 && (
    <>
      {showWorkflowVariables && <Separator decorative className="my-1 bg-divider-subtle" />}
      <div>
        {allFlattenOptions.map((option, index) => {
          const flatIndex = optionBaseIndex + index
          const optionId = `${optionIdPrefix}${flatIndex}`
          const isOptionSelected = effectiveActiveIndex === flatIndex
          return (
            <Fragment key={option.key}>
              {index !== 0 && allFlattenOptions.at(index - 1)?.group !== option.group && (
                <Separator decorative className="my-1 bg-divider-subtle" />
              )}
              {option.kind === 'prompt' ? (
                <PromptMenuItem
                  id={optionId}
                  optionIndex={flatIndex}
                  title={option.title}
                  icon={option.icon}
                  disabled={option.disabled}
                  isSelected={isOptionSelected}
                  onClick={() => handleSelectOption(option)}
                />
              ) : (
                <VariableMenuItem
                  id={optionId}
                  optionIndex={flatIndex}
                  title={option.title}
                  icon={option.icon}
                  extraElement={option.extraElement}
                  queryString={queryString}
                  isSelected={isOptionSelected}
                  onClick={() => handleSelectOption(option)}
                />
              )}
            </Fragment>
          )
        })}
      </div>
    </>
  )

  const isAgentOutputSelected =
    agentOutputEntryIndex >= 0 && effectiveActiveIndex === agentOutputEntryIndex
  const agentOutputOption = showAgentOutputAction && (
    <>
      {(showWorkflowVariables || allFlattenOptions.length > 0) && (
        <Separator decorative className="my-1 bg-divider-subtle" />
      )}
      <button
        id={`${optionIdPrefix}${agentOutputEntryIndex}`}
        type="button"
        role="option"
        tabIndex={-1}
        aria-selected={isAgentOutputSelected}
        data-option-index={agentOutputEntryIndex}
        className={cn(
          'flex h-6 w-full items-center gap-1 rounded-md border-0 bg-transparent py-1 ps-3 pe-1 text-start system-sm-regular text-text-secondary hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          isAgentOutputSelected && 'bg-state-base-hover',
        )}
        onClick={handleInsertAgentOutput}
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
    </>
  )

  const isManageInputFieldSelected =
    manageInputFieldEntryIndex >= 0 && effectiveActiveIndex === manageInputFieldEntryIndex
  const manageInputFieldOption = showManageInputField && (
    <>
      <Separator decorative className="my-1 bg-divider-subtle" />
      <button
        id={`${optionIdPrefix}${manageInputFieldEntryIndex}`}
        type="button"
        role="option"
        tabIndex={-1}
        aria-selected={isManageInputFieldSelected}
        data-option-index={manageInputFieldEntryIndex}
        className={cn(
          'flex h-8 w-full items-center rounded-md border-0 bg-transparent px-3 text-start system-xs-medium text-text-tertiary hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          isManageInputFieldSelected && 'bg-state-base-hover',
        )}
        onClick={handleManageInputField}
      >
        <span
          aria-hidden="true"
          className="me-1 i-ri-add-line size-4 shrink-0 text-text-tertiary"
        />
        <span className="min-w-0 flex-1 truncate">
          {t(($) => $['inputField.create'], { ns: 'pipeline' })}
        </span>
        <span className="ms-2 shrink-0 border-s border-divider-regular ps-2">
          {t(($) => $['inputField.manage'], { ns: 'pipeline' })}
        </span>
      </button>
    </>
  )

  const extraContent = (extraOptions || agentOutputOption || manageInputFieldOption) && (
    <>
      {extraOptions}
      {agentOutputOption}
      {manageInputFieldOption}
    </>
  )

  return (
    <InlineTriggerMenuPopup
      open={isMenuOpen}
      role="presentation"
      ariaControlsId={activeAriaControlsId}
      activeDescendantId={activeDescendantId}
      ariaHasPopup="listbox"
      side="bottom"
      align="start"
      sideOffset={4}
      collisionPadding={8}
      className="w-65 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-1 shadow-lg"
    >
      {showWorkflowVariables ? (
        <VarReferenceVars
          hideSearch
          searchText={queryString}
          vars={workflowVariableOptions}
          onChange={handleSelectWorkflowVariable}
          filterVar={filterWorkflowVar}
          isSupportFileVar={isSupportFileVar}
          onClose={dismiss}
          showManageInputField={showManageInputField}
          onManageInputField={onManageInputField}
          isInCodeGeneratorInstructionEditor={currentBlock?.generatorType === GeneratorType.code}
          controlledSelection={controlledSelection}
          listboxId={listboxId}
          listboxLabel="Typeahead menu"
          extraListboxContent={extraContent}
          onListboxMouseMove={handleListboxMouseMove}
        />
      ) : (
        <div
          id={listboxId}
          role="listbox"
          tabIndex={-1}
          aria-label="Typeahead menu"
          className="max-h-[34vh] overflow-x-hidden overflow-y-auto"
          onMouseMove={handleListboxMouseMove}
        >
          {extraContent}
        </div>
      )}
    </InlineTriggerMenuPopup>
  )
}

function ComponentPicker({
  disableSlashPicker = false,
  disableBracePicker = false,
  ...contentProps
}: ComponentPickerProps) {
  const triggers = useMemo<InlineTriggerRule[]>(() => {
    const rules: InlineTriggerRule[] = []
    if (!disableSlashPicker) rules.push(SLASH_RULE)
    if (!disableBracePicker) rules.push(BRACE_RULE)
    return rules
  }, [disableBracePicker, disableSlashPicker])

  return (
    <InlineTriggerMenuRoot triggers={triggers} isInsideMenu={isInsideNestedVariablePopup}>
      <ComponentPickerContent {...contentProps} />
    </InlineTriggerMenuRoot>
  )
}

export default ComponentPicker
