'use client'
import type { MouseEvent, KeyboardEvent as ReactKeyboardEvent, RefObject } from 'react'
import type { Field, StructuredOutput } from '../../../llm/types'
import type { NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { noop } from 'es-toolkit/function'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import PickerStructurePanel from '@/app/components/workflow/nodes/_base/components/variable/object-child-tree-panel/picker'
import VariableIconWithColor from '@/app/components/workflow/nodes/_base/components/variable/variable-label/variable-icon-with-color'
import { VarType } from '@/app/components/workflow/types'
import { Type } from '../../../llm/types'
import ManageInputField from './manage-input-field'
import { varTypeToStructType } from './utils'
import {
  filterReferenceVars,
  getValueSelector,
  getVariableCategory,
  getVariableDisplayName,
  normalizeSpecialVariableSelector,
} from './var-reference-vars.helpers'

const VAR_SEARCH_INPUT_CLASS_NAME = 'var-search-input'
export const VAR_REFERENCE_CHILD_POPUP_CLASS_NAME = 'var-reference-vars-child-popup'

const resolveValueSelector = ({
  itemData,
  isFlat,
  isSupportFileVar,
  nodeId,
  objPath,
  filterVar,
}: {
  itemData: Var
  isFlat?: boolean
  isSupportFileVar?: boolean
  nodeId: string
  objPath: string[]
  filterVar?: (payload: Var, selector: ValueSelector) => boolean
}) => {
  const isStructureOutput =
    itemData.type === VarType.object && (itemData.children as StructuredOutput)?.schema?.properties
  const isFile = itemData.type === VarType.file && !isStructureOutput
  const isSys = itemData.variable.startsWith('sys.')
  const isEnv = itemData.variable.startsWith('env.')
  const isChatVar = itemData.variable.startsWith('conversation.')
  const isRagVariable = itemData.isRagVariable

  return getValueSelector({
    itemData,
    isFlat,
    isSupportFileVar,
    isFile,
    isSys,
    isEnv,
    isChatVar,
    isRagVariable,
    nodeId,
    objPath,
    filterVar,
  })
}

type ItemProps = {
  nodeId: string
  title: string
  objPath: string[]
  itemData: Var
  onChange: (value: ValueSelector, item: Var) => void
  onHovering?: (value: boolean) => void
  itemWidth?: number
  isSupportFileVar?: boolean
  isException?: boolean
  isLoopVar?: boolean
  isFlat?: boolean
  isInCodeGeneratorInstructionEditor?: boolean
  className?: string
  preferSchemaType?: boolean
  isSelected?: boolean
  onActivate?: () => void
  filterVar?: (payload: Var, selector: ValueSelector) => boolean
}

const Item = ({
  nodeId,
  title,
  objPath,
  itemData,
  onChange,
  onHovering,
  isSupportFileVar,
  isException,
  isLoopVar,
  isFlat,
  isInCodeGeneratorInstructionEditor,
  className,
  preferSchemaType,
  isSelected,
  onActivate,
  filterVar,
}: ItemProps) => {
  const nestedVariableTypes: readonly VarType[] = [VarType.object, VarType.file]

  const isStructureOutput =
    itemData.type === VarType.object && (itemData.children as StructuredOutput)?.schema?.properties
  const isObj =
    nestedVariableTypes.includes(itemData.type) &&
    itemData.children &&
    (itemData.children as Var[]).length > 0
  const isEnv = itemData.variable.startsWith('env.')
  const isChatVar = itemData.variable.startsWith('conversation.')
  const isRagVariable = itemData.isRagVariable
  const flatVarIcon = useMemo(() => {
    if (!isFlat) return null
    const variable = itemData.variable
    switch (variable) {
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
  }, [isFlat, isInCodeGeneratorInstructionEditor, itemData.variable])

  const varName = useMemo(
    () => getVariableDisplayName(itemData.variable, !!isFlat, isInCodeGeneratorInstructionEditor),
    [isFlat, isInCodeGeneratorInstructionEditor, itemData.variable],
  )

  const objStructuredOutput: StructuredOutput | null = useMemo(() => {
    if (!isObj) return null
    const properties: Record<string, Field> = {}
    const childrenVars = (itemData.children as Var[]) || []
    childrenVars.forEach((c) => {
      properties[c.variable] = {
        type: varTypeToStructType(c.type),
      }
    })
    return {
      schema: {
        type: Type.object,
        properties,
        required: [],
        additionalProperties: false,
      },
    }
  }, [isObj, itemData.children])

  const structuredOutput = (() => {
    if (isStructureOutput) return itemData.children as StructuredOutput
    return objStructuredOutput
  })()

  const leaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [isItemHovering, setIsItemHovering] = useState(false)

  useEffect(() => {
    return () => {
      if (leaveTimerRef.current !== null) clearTimeout(leaveTimerRef.current)
    }
  }, [])

  const handleMouseEnter = () => {
    if (leaveTimerRef.current !== null) {
      clearTimeout(leaveTimerRef.current)
      leaveTimerRef.current = null
    }
    setIsItemHovering(true)
    onActivate?.()
  }

  const handleMouseLeave = () => {
    if (leaveTimerRef.current !== null) {
      clearTimeout(leaveTimerRef.current)
      leaveTimerRef.current = null
    }
    if (isObj || isStructureOutput) {
      leaveTimerRef.current = setTimeout(() => {
        leaveTimerRef.current = null
        setIsItemHovering(false)
      }, 100)
    } else {
      setIsItemHovering(false)
    }
  }
  const [isChildrenHovering, setIsChildrenHovering] = useState(false)
  const isHovering = isItemHovering || isChildrenHovering
  const open = (isObj || isStructureOutput) && isHovering
  useEffect(() => {
    onHovering?.(isHovering)
  }, [isHovering, onHovering])
  const handleChosen = (e: MouseEvent) => {
    e.stopPropagation()
    e.nativeEvent.stopImmediatePropagation()
    const valueSelector = resolveValueSelector({
      itemData,
      isFlat,
      isSupportFileVar,
      nodeId,
      objPath,
      filterVar,
    })

    if (valueSelector) onChange(valueSelector, itemData)
  }
  const variableCategory = useMemo(
    () => getVariableCategory({ isEnv, isChatVar, isLoopVar, isRagVariable }),
    [isEnv, isChatVar, isLoopVar, isRagVariable],
  )

  const itemTrigger = (
    <button
      type="button"
      className={cn(
        isObj || isStructureOutput ? 'pe-1' : 'pe-4.5',
        isHovering || isSelected
          ? isObj || isStructureOutput
            ? 'bg-components-panel-on-panel-item-bg-hover'
            : 'bg-state-base-hover'
          : 'bg-transparent',
        'relative flex h-6 w-full items-center rounded-md border-0 ps-3 text-start outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        className,
      )}
      data-selected={isSelected ? 'true' : 'false'}
      onClick={handleChosen}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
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
      {(isObj || isStructureOutput) && (
        <span
          aria-hidden
          className={cn(
            'ms-0.5 i-custom-vender-line-arrows-chevron-right size-3 text-text-quaternary',
            isHovering && 'text-text-tertiary',
          )}
        />
      )}
    </button>
  )

  return (
    <Popover open={open} onOpenChange={noop}>
      <PopoverTrigger render={itemTrigger} />
      <PopoverContent
        side="left"
        align="start"
        sideOffset={0}
        className={cn(
          VAR_REFERENCE_CHILD_POPUP_CLASS_NAME,
          'border-none bg-transparent p-0 shadow-none backdrop-blur-none',
        )}
      >
        {(isStructureOutput || isObj) && (
          <PickerStructurePanel
            root={{
              nodeId,
              nodeName: title,
              attrName: itemData.variable,
              attrAlias: itemData.schemaType,
            }}
            payload={structuredOutput!}
            onHovering={setIsChildrenHovering}
            onSelect={(valueSelector) => {
              const selector = filterVar
                ? normalizeSpecialVariableSelector(valueSelector)
                : valueSelector
              if (filterVar && !filterVar(itemData, selector)) return
              onChange(selector, itemData)
            }}
          />
        )}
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
} & (
  | { hideSearch: true; keyboardTarget: HTMLElement | RefObject<HTMLElement | null> | null }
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
}: Props) => {
  const { t } = useTranslation(['common', 'workflow', 'workflowDebug'])
  const [internalSearchValue, setInternalSearchValue] = useState('')
  const listRef = useRef<HTMLDivElement>(null)
  const internalSearchInputRef = useRef<HTMLInputElement>(null)
  const searchInputRef = externalSearchInputRef ?? internalSearchInputRef
  const searchValue = searchText ?? internalSearchValue
  const searchLabel = t(($) => $['common.searchVar'], { ns: 'workflow' })
  const filteredVars = useMemo(() => filterReferenceVars(vars, searchValue), [vars, searchValue])
  const selectableItems = useMemo(() => {
    return filteredVars.flatMap((node) =>
      node.vars.map((item) => ({
        nodeId: node.nodeId,
        isFlat: node.isFlat,
        itemData: item,
      })),
    )
  }, [filteredVars])
  const indexedFilteredVars = useMemo(() => {
    let optionIndex = 0

    return filteredVars.map((node) => ({
      ...node,
      vars: node.vars.map((variable) => ({
        variable,
        optionIndex: optionIndex++,
      })),
    }))
  }, [filteredVars])
  const [selectedIndex, setSelectedIndex] = useState(-1)
  const effectiveSelectedIndex = selectableItems.length
    ? Math.min(Math.max(selectedIndex, 0), selectableItems.length - 1)
    : -1

  useEffect(() => {
    const listElement = listRef.current
    const selectedElement = listElement?.querySelector(
      '[data-selected="true"]',
    ) as HTMLElement | null
    if (!listElement || !selectedElement) return

    const selectedTop = selectedElement.offsetTop
    const selectedBottom = selectedTop + selectedElement.offsetHeight
    const visibleTop = listElement.scrollTop
    const visibleBottom = visibleTop + listElement.clientHeight

    if (selectedTop < visibleTop) listElement.scrollTop = selectedTop
    else if (selectedBottom > visibleBottom)
      listElement.scrollTop = selectedBottom - listElement.clientHeight
  }, [effectiveSelectedIndex])

  const selectItem = useCallback(
    (index: number) => {
      const selectedItem = selectableItems[index]
      if (!selectedItem) return

      const { itemData, nodeId, isFlat } = selectedItem
      const valueSelector = resolveValueSelector({
        itemData,
        isFlat,
        isSupportFileVar,
        nodeId,
        objPath: [],
        filterVar,
      })

      if (valueSelector) onChange(valueSelector, itemData)
    },
    [isSupportFileVar, filterVar, onChange, selectableItems],
  )

  const handleKeyboardEvent = useCallback(
    (event: Pick<KeyboardEvent, 'key' | 'preventDefault' | 'stopPropagation'>) => {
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
    },
    [effectiveSelectedIndex, onClose, selectableItems.length, selectItem],
  )

  const handleKeyDown = useCallback(
    (e: ReactKeyboardEvent<HTMLInputElement>) => {
      if (e.defaultPrevented || e.nativeEvent.isComposing) return
      handleKeyboardEvent(e)
    },
    [handleKeyboardEvent],
  )

  useEffect(() => {
    if (!keyboardTarget) return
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

      handleKeyboardEvent(event)
    }

    // Run before React's node-movement capture handler while claiming only the declared owner.
    const ownerDocument = target.ownerDocument
    ownerDocument.addEventListener('keydown', handleTargetKeyDown, true)
    return () => ownerDocument.removeEventListener('keydown', handleTargetKeyDown, true)
  }, [handleKeyboardEvent, keyboardTarget])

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
              className={cn(
                VAR_SEARCH_INPUT_CLASS_NAME,
                '[&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none',
              )}
              value={searchValue}
              placeholder={searchLabel}
              onValueChange={setInternalSearchValue}
              onKeyDown={handleKeyDown}
            />
            <InputGroupAddon className="ps-2 pe-0.5">
              <span
                aria-hidden="true"
                className="i-ri-search-line size-4 text-components-input-text-placeholder"
              />
            </InputGroupAddon>
            {!!searchValue && (
              <InputGroupAddon align="inline-end" className="ps-0.5 pe-2">
                <IconButton
                  size="xs"
                  aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
                  className="text-text-quaternary hover:bg-transparent hover:text-text-tertiary focus-visible:bg-components-input-bg-hover focus-visible:-outline-offset-2"
                  onClick={() => {
                    setInternalSearchValue('')
                    searchInputRef.current?.focus()
                  }}
                >
                  <span aria-hidden="true" className="i-ri-close-circle-fill size-3.5" />
                </IconButton>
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

      {filteredVars.length > 0 ? (
        <div
          ref={listRef}
          className={cn('max-h-[85vh] overflow-x-hidden overflow-y-auto', maxHeightClass)}
        >
          {indexedFilteredVars.map((item, i) => (
            <div
              key={item.nodeId}
              className={cn(!item.isFlat && 'mt-3', i === 0 && item.isFlat && 'mt-2')}
            >
              {!item.isFlat && (
                <div
                  className="truncate px-3 system-xs-medium-uppercase leading-5.5 text-text-tertiary"
                  title={item.title}
                >
                  {item.title}
                </div>
              )}
              {item.vars.map(({ variable, optionIndex }) => (
                <Item
                  key={optionIndex}
                  title={item.title}
                  nodeId={item.nodeId}
                  objPath={[]}
                  itemData={variable}
                  onChange={onChange}
                  itemWidth={itemWidth}
                  isSupportFileVar={isSupportFileVar}
                  isException={variable.isException}
                  isLoopVar={item.isLoop}
                  isFlat={item.isFlat}
                  isInCodeGeneratorInstructionEditor={isInCodeGeneratorInstructionEditor}
                  preferSchemaType={preferSchemaType}
                  filterVar={filterVar}
                  isSelected={effectiveSelectedIndex === optionIndex}
                  onActivate={() => setSelectedIndex(optionIndex)}
                />
              ))}
              {item.isFlat &&
                !indexedFilteredVars[i + 1]?.isFlat &&
                !!indexedFilteredVars.find((item) => !item.isFlat) && (
                  <div className="relative mt-3.5 flex items-center space-x-1">
                    <div className="h-0 w-3 shrink-0 border border-divider-subtle"></div>
                    <div className="system-2xs-semibold-uppercase text-text-tertiary">
                      {t(($) => $['debug.lastOutput'], { ns: 'workflowDebug' })}
                    </div>
                    <div className="h-0 shrink-0 grow border border-divider-subtle"></div>
                  </div>
                )}
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-2 ps-3 text-xs leading-4.5 font-medium text-text-tertiary uppercase">
          {t(($) => $['common.noVar'], { ns: 'workflow' })}
        </div>
      )}
      {showManageInputField && <ManageInputField onManage={onManageInputField || noop} />}
    </>
  )
}

export default memo(VarReferenceVars)
