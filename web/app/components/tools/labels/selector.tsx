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
import { useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useTags } from '@/app/components/plugins/hooks'

type LabelSelectorProps = Readonly<{
  value: string[]
  onChange: (v: string[]) => void
  'aria-labelledby': string
}>

function LabelSelector({ value, onChange, 'aria-labelledby': ariaLabelledBy }: LabelSelectorProps) {
  const { t } = useTranslation(['common', 'tools'])
  const triggerTextId = useId()
  const { tags: labelList, getTagLabel } = useTags()

  const labelItems = useMemo(
    () =>
      createComboboxItems<Tag, string>(labelList, {
        getValue: (label) => label.name,
        getLabel: (label) => label.label,
      }),
    [labelList],
  )

  const triggerText = value.length
    ? value.map(getTagLabel).join(', ')
    : t(($) => $['createTool.toolInput.labelPlaceholder'], { ns: 'tools' })

  return (
    <Combobox<string, true, Tag>
      multiple
      items={labelItems}
      value={value}
      onValueChange={(nextValue) => onChange(nextValue)}
    >
      <ComboboxTrigger
        aria-labelledby={`${ariaLabelledBy} ${triggerTextId}`}
        className={cn(
          'flex h-10 w-full items-center gap-1 rounded-lg border-[0.5px] border-transparent bg-components-input-bg-normal px-3 text-start hover:bg-components-input-bg-hover',
          'data-popup-open:bg-components-input-bg-hover data-popup-open:hover:bg-components-input-bg-hover',
        )}
      >
        <div
          id={triggerTextId}
          title={triggerText}
          className={cn(
            'grow truncate text-[13px] leading-4.5 text-text-secondary',
            !value.length && 'text-text-quaternary!',
          )}
        >
          {triggerText}
        </div>
        <div className="ms-1 shrink-0 text-text-secondary opacity-60">
          <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4" />
        </div>
      </ComboboxTrigger>
      <ComboboxPortal>
        <ComboboxPositioner>
          <ComboboxPopup aria-label={t(($) => $['createTool.toolInput.label'], { ns: 'tools' })}>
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

export default LabelSelector
