import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useTags } from '@/app/components/plugins/hooks'

type LabelFilterProps = {
  value: string[]
  onChange: (v: string[]) => void
}

const LabelFilter = ({ value, onChange }: LabelFilterProps) => {
  const { t } = useTranslation(['common'])
  const { tags: labelList, getTagLabel } = useTags()
  const triggerRef = useRef<HTMLButtonElement>(null)

  const labelItems = useMemo(
    () => labelList.map((label) => ({ label: label.label, value: label.name })),
    [labelList],
  )

  const tagsLabel = t(($) => $['tag.tags'], { ns: 'common' })
  const searchLabel = t(($) => $['operation.search'], { ns: 'common' })
  const [firstValue] = value
  const summary = firstValue ? getTagLabel(firstValue) : ''
  const overflow = value.length > 1 ? `+${value.length - 1}` : ''
  const triggerLabel = [summary, overflow, tagsLabel].filter(Boolean).join(' ')

  return (
    <SelectFilterProvider>
      <Select<string, true>
        multiple
        items={labelItems}
        value={value}
        onValueChange={(nextValue) => onChange(nextValue)}
      >
        <div className="relative inline-flex max-w-full items-center">
          <SelectTrigger
            ref={triggerRef}
            aria-label={triggerLabel}
            className={cn(
              'w-auto max-w-full gap-1 text-text-tertiary data-placeholder:text-text-tertiary',
              !!value.length && 'pe-7',
            )}
          >
            <SelectValue<string, true>>
              {(selected) => (selected?.length ? getTagLabel(selected[0]!) : tagsLabel)}
            </SelectValue>
            {overflow && (
              <span className="shrink-0 font-normal text-text-tertiary">{overflow}</span>
            )}
            {!value.length && <SelectIcon />}
          </SelectTrigger>
          {!!value.length && (
            <IconButton
              type="button"
              size="xs"
              aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
              className="group/clear absolute inset-e-2 top-1/2 -translate-y-1/2"
              onClick={() => {
                onChange([])
                triggerRef.current?.focus()
              }}
            >
              <span
                aria-hidden="true"
                className="i-custom-vender-solid-general-x-circle size-3.5 text-text-tertiary group-hover/clear:text-text-secondary"
              />
            </IconButton>
          )}
        </div>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup aria-label={tagsLabel}>
              <SelectInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  aria-label={searchLabel}
                  placeholder={searchLabel}
                  spellCheck={false}
                  enterKeyHint="search"
                />
                <SelectClear />
              </SelectInputGroup>
              <SelectEmpty>
                <div className="flex flex-col items-center gap-1 p-1">
                  <span
                    aria-hidden="true"
                    className="i-custom-vender-line-financeAndECommerce-tag-03 size-6 text-text-quaternary"
                  />
                  <div className="text-xs leading-3.5 text-text-tertiary">
                    {t(($) => $['tag.noTag'], { ns: 'common' })}
                  </div>
                </div>
              </SelectEmpty>
              <SelectList>
                {labelList.map((label) => (
                  <SelectItem<string> key={label.name} value={label.name}>
                    <SelectItemText>{label.label}</SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}

export default LabelFilter
