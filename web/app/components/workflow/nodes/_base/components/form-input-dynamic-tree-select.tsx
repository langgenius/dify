import type { FormOption } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverClose, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'

type Props = {
  disabled?: boolean
  isLoading?: boolean
  isError?: boolean
  labelId?: string
  language: string
  multiple?: boolean
  onChange: (value: string[]) => void
  /** Called when the popover opens or closes (after mount); use for lazy-loaded options. */
  onPanelOpenChange?: (open: boolean) => void
  options: FormOption[]
  placeholder?: string
  value?: string[]
}

const getOptionLabel = (option: FormOption, language: string) =>
  option.label?.[language] || option.label?.en_US || option.value

const indexOptions = (options: FormOption[]) => {
  const byValue = new Map<string, FormOption>()
  const expandable: string[] = []
  const visit = (nodes: FormOption[]) => {
    for (const node of nodes) {
      if (!byValue.has(node.value)) byValue.set(node.value, node)
      if (node.children?.length) {
        expandable.push(node.value)
        visit(node.children)
      }
    }
  }
  visit(options)
  return { byValue, expandable }
}

const normalizeValues = (value?: string[]) => {
  if (!value?.length) return []
  return [...new Set(value.filter((item) => typeof item === 'string' && item))]
}

type TreeNodeProps = {
  expandedValues: Set<string>
  language: string
  level: number
  onSelect: (value: string) => void
  option: FormOption
  selectedValues: Set<string>
  toggleExpand: (value: string) => void
}

const TreeNode = ({
  expandedValues,
  language,
  level,
  onSelect,
  option,
  selectedValues,
  toggleExpand,
}: TreeNodeProps) => {
  const { t } = useTranslation(['share'])
  const nodeLabelId = useId()
  const hasChildren = !!option.children?.length
  const isExpanded = expandedValues.has(option.value)
  const isSelected = selectedValues.has(option.value)
  const label = getOptionLabel(option, language)

  return (
    <div>
      <div
        className={cn(
          'group flex w-full items-center gap-1 rounded-lg py-1.5 pe-2 hover:bg-state-base-hover',
          isSelected ? 'text-text-accent' : 'text-text-secondary',
        )}
        style={{ paddingInlineStart: `${8 + level * 16}px` }}
      >
        {hasChildren ? (
          <button
            type="button"
            aria-label={[t(($) => $[isExpanded ? 'chat.collapse' : 'chat.expand']), label].join(
              ' ',
            )}
            aria-expanded={isExpanded}
            className="inline-flex h-4 w-4 shrink-0 items-center justify-center rounded text-text-tertiary hover:text-text-secondary"
            onClick={() => toggleExpand(option.value)}
          >
            <span
              aria-hidden
              className={cn(
                'size-4',
                isExpanded ? 'i-ri-arrow-down-s-line' : 'i-ri-arrow-right-s-line',
              )}
            />
          </button>
        ) : (
          <span aria-hidden className="inline-block h-4 w-4 shrink-0" />
        )}
        <button
          type="button"
          aria-pressed={isSelected}
          className="flex min-w-0 grow items-center gap-2 text-start"
          onClick={() => onSelect(option.value)}
        >
          {option.icon && <img src={option.icon} alt="" className="h-4 w-4 shrink-0" />}
          <span id={nodeLabelId} className="min-w-0 grow truncate system-sm-regular">
            {label}
          </span>
          {isSelected && (
            <span aria-hidden className="i-ri-check-line size-4 shrink-0 text-text-accent" />
          )}
        </button>
      </div>
      {hasChildren && isExpanded && (
        <div role="group" aria-labelledby={nodeLabelId}>
          {option.children?.map((child) => (
            <TreeNode
              key={child.value}
              expandedValues={expandedValues}
              language={language}
              level={level + 1}
              onSelect={onSelect}
              option={child}
              selectedValues={selectedValues}
              toggleExpand={toggleExpand}
            />
          ))}
        </div>
      )}
    </div>
  )
}

const FormInputDynamicTreeSelect = ({
  disabled = false,
  isLoading = false,
  isError = false,
  labelId,
  language,
  multiple = false,
  onChange,
  onPanelOpenChange,
  options,
  placeholder,
  value,
}: Props) => {
  const { t } = useTranslation(['common'])
  const triggerLabelId = useId()
  const [isOpen, setIsOpen] = useState(false)
  const [collapsedValues, setCollapsedValues] = useState<Set<string>>(() => new Set())
  const selectedValues = useMemo(() => normalizeValues(value), [value])
  const selectedValueSet = useMemo(() => new Set(selectedValues), [selectedValues])
  const { byValue, expandable } = useMemo(() => indexOptions(options), [options])
  const expandedValues = useMemo(
    () => new Set(expandable.filter((value) => !collapsedValues.has(value))),
    [collapsedValues, expandable],
  )
  const missingValues = isLoading ? [] : selectedValues.filter((value) => !byValue.has(value))

  const fallbackPlaceholder = placeholder || t(($) => $['placeholder.select'])

  const triggerLabel = useMemo(() => {
    if (isLoading) return t(($) => $['dynamicSelect.loading'])

    if (!selectedValues.length) return fallbackPlaceholder

    if (selectedValues.length > 2)
      return t(($) => $['dynamicSelect.selected'], { count: selectedValues.length })

    return selectedValues
      .map((value) => {
        const node = byValue.get(value)
        return node ? getOptionLabel(node, language) : value
      })
      .join(', ')
  }, [byValue, fallbackPlaceholder, isLoading, language, selectedValues, t])

  const toggleExpand = (optionValue: string) => {
    setCollapsedValues((prev) => {
      const next = new Set(prev)
      if (next.has(optionValue)) next.delete(optionValue)
      else next.add(optionValue)
      return next
    })
  }

  const removeValue = (value: string) => onChange(selectedValues.filter((item) => item !== value))

  const handleSelect = (nextValue: string) => {
    if (multiple) {
      if (selectedValueSet.has(nextValue)) removeValue(nextValue)
      else onChange([...selectedValues, nextValue])
      return
    }

    onChange([nextValue])
    setIsOpen(false)
    onPanelOpenChange?.(false)
  }

  const hasSelection = selectedValues.length > 0
  const status = isLoading
    ? t(($) => $['dynamicSelect.loading'])
    : isError
      ? t(($) => $['dynamicSelect.error'])
      : options.length
        ? t(($) => $['dynamicSelect.loaded'])
        : t(($) => $['dynamicSelect.noData'])

  return (
    <Popover
      open={isOpen}
      onOpenChange={(nextOpen) => {
        setIsOpen(nextOpen)
        onPanelOpenChange?.(nextOpen)
      }}
    >
      <PopoverTrigger
        disabled={disabled}
        aria-busy={isLoading}
        aria-labelledby={labelId ? [labelId, triggerLabelId].join(' ') : undefined}
        render={
          <button
            type="button"
            className={cn(
              'group/dynamic-tree relative flex h-8 w-full grow items-center rounded-lg border-0 bg-components-input-bg-normal ps-3 pe-10 text-start',
              'hover:bg-state-base-hover-alt focus-visible:bg-state-base-hover-alt',
              'disabled:cursor-not-allowed disabled:bg-components-input-bg-disabled disabled:hover:bg-components-input-bg-disabled',
              'system-sm-regular',
              hasSelection
                ? 'text-components-input-text-filled'
                : 'text-components-input-text-placeholder',
            )}
          >
            <span id={triggerLabelId} className="block min-w-0 grow truncate">
              {triggerLabel}
            </span>
            <span className="absolute inset-y-0 inset-e-0 flex items-center pe-2">
              {isLoading ? (
                <span
                  aria-hidden
                  className="i-ri-loader-4-line size-3.5 animate-spin text-text-secondary motion-reduce:animate-none"
                />
              ) : (
                <span
                  aria-hidden
                  className="i-ri-arrow-down-s-line size-4 text-text-quaternary group-hover/dynamic-tree:text-text-secondary"
                />
              )}
            </span>
          </button>
        }
      />
      <PopoverContent
        aria-labelledby={labelId}
        aria-label={labelId ? undefined : fallbackPlaceholder}
        sideOffset={4}
        className="max-h-80 w-(--anchor-width) overflow-auto p-1"
      >
        <div
          role="status"
          className={
            options.length && !isError && !isLoading
              ? 'sr-only'
              : 'px-2 py-1.5 system-sm-regular text-text-tertiary'
          }
        >
          {status}
        </div>
        {missingValues.map((value) => (
          <PopoverClose
            key={value}
            disabled={disabled}
            render={<Button variant="ghost" size="sm" className="w-full justify-start" />}
            onClick={() => removeValue(value)}
          >
            <span aria-hidden className="i-ri-close-line size-4 shrink-0" />
            <span className="shrink-0">{t(($) => $['operation.remove'])}</span>
            <span className="truncate">{value}</span>
          </PopoverClose>
        ))}
        {options.length > 0 && (
          <div
            role="group"
            aria-labelledby={labelId}
            aria-label={labelId ? undefined : fallbackPlaceholder}
          >
            {options.map((option) => (
              <TreeNode
                key={option.value}
                expandedValues={expandedValues}
                language={language}
                level={0}
                onSelect={handleSelect}
                option={option}
                selectedValues={selectedValueSet}
                toggleExpand={toggleExpand}
              />
            ))}
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}

export default FormInputDynamicTreeSelect
