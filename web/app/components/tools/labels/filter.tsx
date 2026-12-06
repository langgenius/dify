import type { FC } from 'react'
import type { Tag } from '@/app/components/plugins/hooks'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Combobox,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxTrigger,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useTags } from '@/app/components/plugins/hooks'

type LabelFilterProps = {
  value: string[]
  onChange: (v: string[]) => void
}
const LabelFilter: FC<LabelFilterProps> = ({ value, onChange }) => {
  const { t } = useTranslation(['common'])
  const { tags: labelList, getTagLabel } = useTags()
  const triggerRef = useRef<HTMLButtonElement>(null)

  const labelItems = useMemo(
    () =>
      createComboboxItems<Tag, string>(labelList, {
        getValue: (label) => label.name,
        getLabel: (label) => label.label,
      }),
    [labelList],
  )

  const tagsLabel = t(($) => $['tag.tags'], { ns: 'common' })
  const [firstValue] = value
  const summary = firstValue ? getTagLabel(firstValue) : ''
  const overflow = value.length > 1 ? `+${value.length - 1}` : ''
  const triggerLabel = [summary, overflow, tagsLabel].filter(Boolean).join(' ')

  return (
    <Combobox<string, true, Tag>
      multiple
      items={labelItems}
      value={value}
      onValueChange={(nextValue) => onChange(nextValue)}
    >
      <div className="relative">
        <ComboboxTrigger
          ref={triggerRef}
          aria-label={triggerLabel}
          className={cn(
            'flex h-8 items-center gap-0 rounded-lg bg-components-input-bg-normal py-1 ps-3 pe-2 text-start select-none hover:bg-components-input-bg-hover',
            !!value.length && 'pe-7',
          )}
        >
          <div className="flex min-w-0 items-center p-1">
            <div className="min-w-0 truncate text-[13px] leading-4 text-text-tertiary">
              {summary || tagsLabel}
            </div>
          </div>
          {overflow && (
            <div className="shrink-0 text-[13px] leading-4 font-normal text-text-tertiary">
              {overflow}
            </div>
          )}
          {!value.length && (
            <span
              aria-hidden="true"
              className="i-ri-arrow-down-s-line size-4 shrink-0 text-text-tertiary"
            />
          )}
        </ComboboxTrigger>
        {!!value.length && (
          <IconButton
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
      <ComboboxPortal>
        <ComboboxPositioner>
          <ComboboxPopup
            aria-label={tagsLabel}
            className="min-w-[min(15rem,var(--available-width))]"
          >
            <ComboboxInputGroup>
              <span
                aria-hidden="true"
                className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
              />
              <ComboboxInput
                aria-label={t(($) => $['operation.search'], { ns: 'common' })}
                placeholder={t(($) => $['operation.search'], { ns: 'common' })}
              />
            </ComboboxInputGroup>
            <ComboboxEmpty>
              <div className="flex flex-col items-center gap-1 p-1">
                <span
                  aria-hidden
                  className="i-custom-vender-line-financeAndECommerce-tag-03 size-6 text-text-quaternary"
                />
                <div className="text-xs leading-3.5 text-text-tertiary">
                  {t(($) => $['tag.noTag'], { ns: 'common' })}
                </div>
              </div>
            </ComboboxEmpty>
            <ComboboxList<Tag>>
              {(label) => (
                <ComboboxItem<string> key={label.name} value={label.name}>
                  <ComboboxItemText>{label.label}</ComboboxItemText>
                  <ComboboxItemIndicator />
                </ComboboxItem>
              )}
            </ComboboxList>
          </ComboboxPopup>
        </ComboboxPositioner>
      </ComboboxPortal>
    </Combobox>
  )
}

export default LabelFilter
