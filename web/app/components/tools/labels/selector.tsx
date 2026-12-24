import type { ReactNode } from 'react'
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
  SelectLabel,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useTags } from '@/app/components/plugins/hooks'

type LabelSelectorProps = Readonly<{
  label?: ReactNode
  value: string[]
  onChange: (v: string[]) => void
}>

function LabelSelector({ label, value, onChange }: LabelSelectorProps) {
  const { t } = useTranslation(['common', 'tools'])
  const { tags: labelList, getTagLabel } = useTags()

  const labelItems = useMemo(
    () => labelList.map((item) => ({ label: item.label, value: item.name })),
    [labelList],
  )

  const placeholder = t(($) => $['createTool.toolInput.labelPlaceholder'], { ns: 'tools' })
  const searchLabel = t(($) => $['operation.search'], { ns: 'common' })

  return (
    <SelectFilterProvider>
      <Select<string, true>
        multiple
        items={labelItems}
        value={value}
        onValueChange={(nextValue) => onChange(nextValue)}
      >
        {label ? <SelectLabel className="py-2 text-text-primary">{label}</SelectLabel> : null}
        <SelectTrigger size="lg">
          <SelectValue<string, true>>
            {(selected) => (selected?.length ? selected.map(getTagLabel).join(', ') : placeholder)}
          </SelectValue>
          <SelectIcon />
        </SelectTrigger>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup>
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
                {labelList.map((item) => (
                  <SelectItem<string> key={item.name} value={item.name}>
                    <SelectItemText>{item.label}</SelectItemText>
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

export default LabelSelector
