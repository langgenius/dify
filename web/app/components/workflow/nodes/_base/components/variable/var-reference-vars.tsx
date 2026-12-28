import type { MouseEvent, KeyboardEvent as ReactKeyboardEvent, ReactNode, RefObject } from 'react'
import type { Field } from '../../../llm/types'
import type { NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@langgenius/dify-ui/input-group'
import {
  Popover,
  PopoverContent,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { noop } from 'es-toolkit/function'
import { memo, useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ManageInputField from './manage-input-field'
import PickerStructurePanel from './object-child-tree-panel/picker'
import {
  filterReferenceVars,
  getVariableCategory,
  getVariableDisplayName,
  getVariableStructuredOutput,
  normalizeSpecialVariableSelector,
  resolveSelectedChildVar,
  resolveVariableValueSelector,
} from './var-reference-vars.helpers'
import VariableIconWithColor from './variable-label/variable-icon-with-color'

export const VAR_REFERENCE_CHILD_POPUP_CLASS_NAME = 'var-reference-vars-child-popup'

function indexFilteredVars(filteredVars: NodeOutPutVar[]) {
  let optionIndex = 0
  return filteredVars.map((node) => ({
    ...node,
    vars: node.vars.map((variable) => ({
      variable,
      optionIndex: optionIndex++,
    })),
  }))
}

type VarReferenceControlledSelection = {
  optionIdPrefix: string
  activeIndex: number
  openSubmenuIndex: number | null
  isSubmenuKeyboardActive: boolean
  childListboxId: string
  childOptionIdPrefix: string
  activeChildKey?: string
  onSubmenuPointerEnter: (index: number) => void
  onSubmenuPointerLeave: (index: number) => void
  onSubmenuPopupPointerEnter: (index: number) => void
  onHighlightChild: (key: string) => void
}

type ItemProps = {
  id?: string
  optionIndex?: number
  nodeId: string
  title: string
  objPath: string[]
  itemData: Var
  onChange: (value: ValueSelector, item: Var) => void
  onClose?: () => void
  itemWidth?: number
  isSupportFileVar?: boolean
  isException?: boolean
  isLoopVar?: boolean
  isFlat?: boolean
  isInCodeGeneratorInstructionEditor?: boolean
  className?: string
  preferSchemaType?: boolean
  isSelected?: boolean
  isSubmenuOpen?: boolean
  isSubmenuKeyboardActive?: boolean
  childListboxId?: string
  childOptionIdPrefix?: string
  activeChildKey?: string
  onActivate?: () => void
  onSubmenuPointerEnter?: () => void
  onSubmenuPointerLeave?: () => void
  onSubmenuPopupPointerEnter?: () => void
  onHighlightChild?: (key: string) => void
  filterVar?: (payload: Var, selector: ValueSelector) => boolean
}

const Item = ({
  id,
  optionIndex,
  nodeId,
  title,
  objPath,
  itemData,
  onChange,
  onClose,
  isSupportFileVar,
  isException,
  isLoopVar,
  isFlat,
  isInCodeGeneratorInstructionEditor,
  className,
  preferSchemaType,
  isSelected,
  isSubmenuOpen = false,
  isSubmenuKeyboardActive = false,
  childListboxId,
  childOptionIdPrefix,
  activeChildKey,
  onActivate,
  onSubmenuPointerEnter,
  onSubmenuPointerLeave,
  onSubmenuPopupPointerEnter,
  onHighlightChild,
  filterVar,
}: ItemProps) => {
  const isEnv = itemData.variable.startsWith('env.')
  const isChatVar = itemData.variable.startsWith('conversation.')
  const isRagVariable = itemData.isRagVariable
  const flatVarIcon = (() => {
    if (!isFlat) return null
    switch (itemData.variable) {
      case 'current':
        return (
          <span
            aria-hidden
            className={cn(
              'size-3.5 shrink-0 text-util-colors-violet-violet-600',
              isInCodeGeneratorInstructionEditor
                ? 'i-custom-vender-line-general-code-assistant'
                : 'i-custom-vender-line-general-magic-edit',
            )}
          />
        )
      case 'error_message':
        return (
          <span
            aria-hidden
            className="i-custom-vender-solid-development-variable-02 size-3.5 shrink-0 text-util-colors-orange-dark-orange-dark-600"
          />
        )
      default:
        return (
          <span
            aria-hidden
            className="i-custom-vender-solid-development-variable-02 size-3.5 shrink-0 text-text-accent"
          />
        )
    }
  })()

  const varName = getVariableDisplayName(
    itemData.variable,
    !!isFlat,
    isInCodeGeneratorInstructionEditor,
  )

  const rowRef = useRef<HTMLButtonElement | null>(null)
  const structuredOutput = getVariableStructuredOutput(itemData)
  const hasChildren = structuredOutput !== null
  const resolvedValueSelector = resolveVariableValueSelector({
    itemData,
    isFlat,
    isSupportFileVar,
    nodeId,
    objPath,
    filterVar,
  })
  const isControlledOption = Boolean(id)
  const isDisabled = isControlledOption && !resolvedValueSelector && !hasChildren

  const handleChosen = (e: MouseEvent) => {
    e.stopPropagation()
    e.nativeEvent.stopImmediatePropagation()
    if (resolvedValueSelector) onChange(resolvedValueSelector, itemData)
  }
  const variableCategory = getVariableCategory({ isEnv, isChatVar, isLoopVar, isRagVariable })

  const isControlledPopover = Boolean(onSubmenuPointerEnter)
  const popoverOpen = isControlledPopover ? isSubmenuOpen : undefined

  const isChildFieldDisabled = (valueSelector: ValueSelector, field: Field) => {
    if (!filterVar) return false
    const selector = normalizeSpecialVariableSelector(valueSelector)
    const selectedItem = resolveSelectedChildVar(itemData, valueSelector, field)
    return !filterVar(selectedItem, selector)
  }

  const handleChildSelect = (valueSelector: ValueSelector, field?: Field) => {
    const selector = filterVar ? normalizeSpecialVariableSelector(valueSelector) : valueSelector
    const selectedItem = resolveSelectedChildVar(itemData, valueSelector, field)
    if (filterVar && !filterVar(selectedItem, selector)) return
    onChange(selector, selectedItem)
  }

  const itemButton = (
    <button
      ref={rowRef}
      id={id}
      type="button"
      role={isControlledOption ? 'option' : undefined}
      tabIndex={isControlledOption ? -1 : undefined}
      aria-selected={isControlledOption ? Boolean(isSelected && !isDisabled) : undefined}
      aria-disabled={isDisabled || undefined}
      data-option-index={optionIndex}
      data-popup-open={isControlledPopover && popoverOpen ? '' : undefined}
      className={cn(
        'relative flex h-6 w-full items-center rounded-md border-0 bg-transparent ps-3 text-start outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        hasChildren
          ? 'group pe-1 hover:bg-components-panel-on-panel-item-bg-hover data-popup-open:bg-components-panel-on-panel-item-bg-hover'
          : !isDisabled && 'pe-4.5 hover:bg-state-base-hover',
        isDisabled && 'cursor-not-allowed pe-4.5 opacity-30',
        isSelected &&
          !isDisabled &&
          (hasChildren ? 'bg-components-panel-on-panel-item-bg-hover' : 'bg-state-base-hover'),
        className,
      )}
      data-selected={isSelected && !isDisabled ? 'true' : 'false'}
      onClick={handleChosen}
      onMouseEnter={
        isControlledPopover && hasChildren
          ? onSubmenuPointerEnter
          : !isControlledOption
            ? onActivate
            : undefined
      }
      onMouseLeave={isControlledPopover && hasChildren ? onSubmenuPointerLeave : undefined}
      onMouseDown={(e) => {
        e.preventDefault()
        e.stopPropagation()
        e.nativeEvent.stopImmediatePropagation()
      }}
    >
      <span className="flex w-0 grow items-center">
        {!isFlat && (
          <VariableIconWithColor
            variables={itemData.variable.split('.')}
            variableCategory={variableCategory}
            isExceptionVariable={isException}
          />
        )}
        {isFlat && flatVarIcon}

        {!isEnv && !isChatVar && !isRagVariable && (
          <span
            title={itemData.variable}
            className="ms-1 block w-0 grow truncate system-sm-medium text-text-secondary"
          >
            {varName}
          </span>
        )}
        {isEnv && (
          <span
            title={itemData.variable}
            className="ms-1 block w-0 grow truncate system-sm-medium text-text-secondary"
          >
            {itemData.variable.replace('env.', '')}
          </span>
        )}
        {isChatVar && (
          <span
            title={itemData.des}
            className="ms-1 block w-0 grow truncate system-sm-medium text-text-secondary"
          >
            {itemData.variable.replace('conversation.', '')}
          </span>
        )}
        {isRagVariable && (
          <span
            title={itemData.des}
            className="ms-1 block w-0 grow truncate system-sm-medium text-text-secondary"
          >
            {itemData.variable.split('.').slice(-1)[0]}
          </span>
        )}
      </span>
      <span className="ms-1 shrink-0 text-xs font-normal text-text-tertiary capitalize">
        {preferSchemaType && itemData.schemaType ? itemData.schemaType : itemData.type}
      </span>
      {hasChildren && (
        <span
          aria-hidden
          className="ms-0.5 i-custom-vender-line-arrows-chevron-right size-3 text-text-quaternary group-hover:text-text-tertiary group-data-popup-open:text-text-tertiary"
        />
      )}
    </button>
  )

  if (!hasChildren) return itemButton

  // In controlled inline-listbox mode, anchor the nested PopoverPositioner directly to `rowRef`
  // instead of wrapping `role="option"` in `PopoverTrigger`, preventing invalid `aria-haspopup` /
  // `aria-expanded` on `option` and preventing Base UI FocusGuards from mounting inside `listbox`.
  if (isControlledPopover) {
    return (
      <>
        {itemButton}
        <Popover
          open={popoverOpen}
          modal={false}
          onOpenChange={(nextOpen, details) => {
            if (!nextOpen && details.reason === 'escape-key') onClose?.()
          }}
        >
          <PopoverPortal>
            <PopoverPositioner anchor={rowRef} side="left" align="start" sideOffset={0}>
              <PopoverPopup
                role="presentation"
                tabIndex={undefined}
                initialFocus={false}
                finalFocus={false}
                className={VAR_REFERENCE_CHILD_POPUP_CLASS_NAME}
                onMouseEnter={onSubmenuPopupPointerEnter}
                onMouseLeave={onSubmenuPointerLeave}
                onMouseDown={(event) => event.preventDefault()}
              >
                <PickerStructurePanel
                  root={{
                    nodeId,
                    nodeName: title,
                    attrName: itemData.variable,
                    attrAlias: itemData.schemaType,
                  }}
                  payload={structuredOutput}
                  listboxId={childListboxId}
                  optionIdPrefix={childOptionIdPrefix}
                  activeKey={isSubmenuKeyboardActive ? activeChildKey : undefined}
                  isFieldDisabled={isChildFieldDisabled}
                  onHighlight={onHighlightChild}
                  onSelect={handleChildSelect}
                />
              </PopoverPopup>
            </PopoverPositioner>
          </PopoverPortal>
        </Popover>
      </>
    )
  }

  return (
    <Popover
      onOpenChange={(_nextOpen, details) => {
        if (details.reason === 'trigger-press') {
          details.cancel()
          return
        }
        if (!_nextOpen && details.reason === 'escape-key') onClose?.()
      }}
    >
      <PopoverTrigger
        openOnHover
        // oxlint-disable-next-line dify/no-overlay-delay-override -- Dense variable picker row opens nested object fields immediately on hover.
        delay={0}
        // oxlint-disable-next-line dify/no-overlay-delay-override -- Dense variable picker row keeps a brief close grace window when crossing to the child panel.
        closeDelay={100}
        render={itemButton}
      />
      <PopoverContent
        side="left"
        align="start"
        sideOffset={0}
        finalFocus={onClose ? false : undefined}
        aria-label={`${title}.${itemData.variable}`}
        className={cn(
          VAR_REFERENCE_CHILD_POPUP_CLASS_NAME,
          'border-none bg-transparent p-0 shadow-none backdrop-blur-none',
        )}
      >
        <PickerStructurePanel
          root={{
            nodeId,
            nodeName: title,
            attrName: itemData.variable,
            attrAlias: itemData.schemaType,
          }}
          payload={structuredOutput}
          isFieldDisabled={isChildFieldDisabled}
          onSelect={handleChildSelect}
        />
      </PopoverContent>
    </Popover>
  )
}

type Props = {
  searchText?: string
  searchBoxClassName?: string
  vars: NodeOutPutVar[]
  isSupportFileVar?: boolean
  onChange: (value: ValueSelector, item: Var) => void
  itemWidth?: number
  maxHeightClass?: string
  onClose?: () => void
  onBlur?: () => void
  isInCodeGeneratorInstructionEditor?: boolean
  showManageInputField?: boolean
  onManageInputField?: () => void
  searchInputRef?: RefObject<HTMLInputElement | null>
  preferSchemaType?: boolean
  filterVar?: (payload: Var, selector: ValueSelector) => boolean
  controlledSelection?: VarReferenceControlledSelection
  listboxId?: string
  listboxLabel?: string
  extraListboxContent?: ReactNode
  onListboxMouseMove?: (event: MouseEvent<HTMLDivElement>) => void
} & (
  | { hideSearch: true; keyboardTarget?: HTMLElement | RefObject<HTMLElement | null> | null }
  | {
      hideSearch?: false
      keyboardTarget?: HTMLElement | RefObject<HTMLElement | null> | null
    }
)
const VarReferenceVars = ({
  hideSearch,
  keyboardTarget,
  searchText,
  searchBoxClassName,
  vars,
  isSupportFileVar,
  onChange,
  itemWidth,
  maxHeightClass,
  onClose,
  onBlur,
  isInCodeGeneratorInstructionEditor,
  showManageInputField,
  onManageInputField,
  searchInputRef: externalSearchInputRef,
  preferSchemaType,
  filterVar,
  controlledSelection,
  listboxId,
  listboxLabel,
  extraListboxContent,
  onListboxMouseMove,
}: Props) => {
  const { t } = useTranslation(['common', 'workflow', 'workflowDebug'])
  const [internalSearchValue, setInternalSearchValue] = useState('')
  const listRef = useRef<HTMLDivElement>(null)
  const internalSearchInputRef = useRef<HTMLInputElement>(null)
  const searchInputRef = externalSearchInputRef ?? internalSearchInputRef
  const searchValue = searchText ?? internalSearchValue
  const searchLabel = t(($) => $['common.searchVar'], { ns: 'workflow' })
  const filteredVars = filterReferenceVars(vars, searchValue)
  const selectableItems = filteredVars.flatMap((node) =>
    node.vars.map((item) => ({
      nodeId: node.nodeId,
      isFlat: node.isFlat,
      itemData: item,
    })),
  )
  const indexedFilteredVars = indexFilteredVars(filteredVars)
  const [selectedIndex, setSelectedIndex] = useState(-1)
  const effectiveSelectedIndex = selectableItems.length
    ? Math.min(Math.max(selectedIndex, 0), selectableItems.length - 1)
    : -1

  const isControlled = Boolean(controlledSelection)

  useEffect(() => {
    if (isControlled || effectiveSelectedIndex < 0) return
    const listElement = listRef.current
    const selectedElement =
      listElement?.querySelectorAll<HTMLElement>('[data-selected]')[effectiveSelectedIndex]
    if (!listElement || !selectedElement) return

    const selectedTop = selectedElement.offsetTop
    const selectedBottom = selectedTop + selectedElement.offsetHeight
    const visibleTop = listElement.scrollTop
    const visibleBottom = visibleTop + listElement.clientHeight

    if (selectedTop < visibleTop) listElement.scrollTop = selectedTop
    else if (selectedBottom > visibleBottom)
      listElement.scrollTop = selectedBottom - listElement.clientHeight
  }, [effectiveSelectedIndex, isControlled])

  const selectItem = (index: number) => {
    const selectedItem = selectableItems[index]
    if (!selectedItem) return

    const { itemData, nodeId, isFlat } = selectedItem
    const valueSelector = resolveVariableValueSelector({
      itemData,
      isFlat,
      isSupportFileVar,
      nodeId,
      objPath: [],
      filterVar,
    })

    if (valueSelector) onChange(valueSelector, itemData)
  }

  const handleKeyboardEvent = (
    event: Pick<KeyboardEvent, 'key' | 'preventDefault' | 'stopPropagation'>,
  ) => {
    if (event.key === 'Escape' && onClose) {
      event.preventDefault()
      event.stopPropagation()
      onClose()
      return
    }

    if (!selectableItems.length) return

    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      event.stopPropagation()
      setSelectedIndex(
        event.key === 'ArrowDown'
          ? Math.min(effectiveSelectedIndex + 1, selectableItems.length - 1)
          : Math.max(effectiveSelectedIndex - 1, 0),
      )
      return
    }

    if (event.key === 'Enter') {
      event.preventDefault()
      event.stopPropagation()
      selectItem(effectiveSelectedIndex)
    }
  }

  const handleKeyDown = (e: ReactKeyboardEvent<HTMLInputElement>) => {
    if (e.defaultPrevented || e.nativeEvent.isComposing) return
    handleKeyboardEvent(e)
  }

  const onTargetKeyboardEvent = useEffectEvent(handleKeyboardEvent)

  useEffect(() => {
    if (isControlled || !keyboardTarget) return
    const target = 'current' in keyboardTarget ? keyboardTarget.current : keyboardTarget
    if (!target) return

    const handleTargetKeyDown = (event: KeyboardEvent) => {
      if (
        !(event.target instanceof Node) ||
        !target.contains(event.target) ||
        event.defaultPrevented ||
        event.isComposing ||
        event.altKey ||
        event.ctrlKey ||
        event.metaKey
      )
        return
      if (!['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(event.key)) return

      onTargetKeyboardEvent(event)
    }

    // Run before React's node-movement capture handler while claiming only the declared owner.
    const ownerDocument = target.ownerDocument
    ownerDocument.addEventListener('keydown', handleTargetKeyDown, true)
    return () => ownerDocument.removeEventListener('keydown', handleTargetKeyDown, true)
  }, [isControlled, keyboardTarget])

  return (
    <>
      {!hideSearch && (
        <>
          <InputGroup
            className={cn('m-2 w-auto', searchBoxClassName)}
            onClick={(event) => event.stopPropagation()}
            onBlur={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget)) onBlur?.()
            }}
          >
            <InputGroupInput
              ref={searchInputRef}
              type="search"
              aria-label={searchLabel}
              autoComplete="off"
              className="[&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
              value={searchValue}
              placeholder={searchLabel}
              onValueChange={setInternalSearchValue}
              onKeyDown={handleKeyDown}
            />
            <InputGroupAddon>
              <span
                aria-hidden="true"
                className="i-ri-search-line size-4 text-components-input-text-placeholder"
              />
            </InputGroupAddon>
            {!!searchValue && (
              <InputGroupAddon align="inline-end">
                <InputGroupButton
                  aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
                  className="text-text-quaternary hover:bg-transparent hover:text-text-tertiary focus-visible:bg-components-input-bg-hover focus-visible:-outline-offset-2"
                  onClick={() => {
                    setInternalSearchValue('')
                    searchInputRef.current?.focus()
                  }}
                >
                  <span aria-hidden="true" className="i-ri-close-circle-fill size-3.5" />
                </InputGroupButton>
              </InputGroupAddon>
            )}
          </InputGroup>
          <div
            className="relative -inset-s-1 h-[0.5px] bg-black/5"
            style={{
              width: 'calc(100% + 8px)',
            }}
          ></div>
        </>
      )}

      {isControlled || filteredVars.length > 0 ? (
        <div
          ref={listRef}
          id={isControlled ? listboxId : undefined}
          role={isControlled ? 'listbox' : undefined}
          tabIndex={isControlled ? -1 : undefined}
          aria-label={isControlled ? listboxLabel : undefined}
          className={cn(
            'overflow-x-hidden overflow-y-auto',
            isControlled ? 'max-h-[34vh]' : 'max-h-[85vh]',
            maxHeightClass,
          )}
          onMouseMove={isControlled ? onListboxMouseMove : undefined}
        >
          {filteredVars.length > 0 ? (
            indexedFilteredVars.map((item, i) => {
              const groupLabelId =
                controlledSelection && !item.isFlat
                  ? `${controlledSelection.optionIdPrefix}group-${i}`
                  : undefined
              return (
                <div
                  key={item.nodeId}
                  role={groupLabelId ? 'group' : undefined}
                  aria-labelledby={groupLabelId}
                  className={cn(
                    controlledSelection
                      ? !item.isFlat && i > 0 && 'mt-2'
                      : [!item.isFlat && 'mt-3', i === 0 && item.isFlat && 'mt-2'],
                  )}
                >
                  {!item.isFlat && (
                    <div
                      id={groupLabelId}
                      className="truncate px-3 system-xs-medium-uppercase leading-5.5 text-text-tertiary"
                      title={item.title}
                    >
                      {item.title}
                    </div>
                  )}
                  {item.vars.map(({ variable, optionIndex }) => {
                    const isItemSelected = controlledSelection
                      ? controlledSelection.activeIndex === optionIndex
                      : effectiveSelectedIndex === optionIndex
                    const isItemSubmenuOpen = controlledSelection
                      ? controlledSelection.openSubmenuIndex === optionIndex
                      : false
                    const isItemSubmenuKeyboardActive = Boolean(
                      isItemSubmenuOpen && controlledSelection?.isSubmenuKeyboardActive,
                    )
                    return (
                      <Item
                        key={`${item.nodeId}:${variable.variable}`}
                        id={
                          controlledSelection
                            ? `${controlledSelection.optionIdPrefix}${optionIndex}`
                            : undefined
                        }
                        optionIndex={controlledSelection ? optionIndex : undefined}
                        title={item.title}
                        nodeId={item.nodeId}
                        objPath={[]}
                        itemData={variable}
                        onChange={onChange}
                        onClose={onClose}
                        itemWidth={itemWidth}
                        isSupportFileVar={isSupportFileVar}
                        isException={variable.isException}
                        isLoopVar={item.isLoop}
                        isFlat={item.isFlat}
                        isInCodeGeneratorInstructionEditor={isInCodeGeneratorInstructionEditor}
                        preferSchemaType={preferSchemaType}
                        filterVar={filterVar}
                        isSelected={isItemSelected}
                        isSubmenuOpen={isItemSubmenuOpen}
                        isSubmenuKeyboardActive={isItemSubmenuKeyboardActive}
                        childListboxId={controlledSelection?.childListboxId}
                        childOptionIdPrefix={controlledSelection?.childOptionIdPrefix}
                        activeChildKey={
                          isItemSubmenuKeyboardActive
                            ? controlledSelection?.activeChildKey
                            : undefined
                        }
                        onActivate={
                          controlledSelection ? undefined : () => setSelectedIndex(optionIndex)
                        }
                        onSubmenuPointerEnter={
                          controlledSelection
                            ? () => controlledSelection.onSubmenuPointerEnter(optionIndex)
                            : undefined
                        }
                        onSubmenuPointerLeave={
                          controlledSelection
                            ? () => controlledSelection.onSubmenuPointerLeave(optionIndex)
                            : undefined
                        }
                        onSubmenuPopupPointerEnter={
                          controlledSelection
                            ? () => controlledSelection.onSubmenuPopupPointerEnter(optionIndex)
                            : undefined
                        }
                        onHighlightChild={controlledSelection?.onHighlightChild}
                      />
                    )
                  })}
                  {item.isFlat &&
                    !indexedFilteredVars[i + 1]?.isFlat &&
                    !!indexedFilteredVars.find((node) => !node.isFlat) && (
                      <div
                        aria-hidden="true"
                        className={cn(
                          'relative flex items-center space-x-1',
                          controlledSelection ? 'mt-2.5' : 'mt-3.5',
                        )}
                      >
                        <div className="h-0 w-3 shrink-0 border border-divider-subtle" />
                        <div className="system-2xs-semibold-uppercase text-text-tertiary">
                          {t(($) => $['debug.lastOutput'], { ns: 'workflowDebug' })}
                        </div>
                        <div className="h-0 shrink-0 grow border border-divider-subtle" />
                      </div>
                    )}
                </div>
              )
            })
          ) : (
            <div className="px-3 py-1.5 text-xs leading-4.5 font-medium text-text-tertiary uppercase">
              {t(($) => $['common.noVar'], { ns: 'workflow' })}
            </div>
          )}
          {isControlled && extraListboxContent}
        </div>
      ) : (
        <div className="mt-2 ps-3 text-xs leading-4.5 font-medium text-text-tertiary uppercase">
          {t(($) => $['common.noVar'], { ns: 'workflow' })}
        </div>
      )}
      {!isControlled && showManageInputField && (
        <ManageInputField onManage={onManageInputField || noop} />
      )}
    </>
  )
}

export default memo(VarReferenceVars)
