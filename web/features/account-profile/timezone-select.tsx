import type { SelectChangeEventDetails, SelectProps } from '@langgenius/dify-ui/select'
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
import { useTranslation } from 'react-i18next'
import { timezones } from '@/utils/timezone'

type TimezoneOption = (typeof timezones)[number]
type TimezoneValue = TimezoneOption['value']

const timezoneItems = timezones.map((item) => ({
  value: item.value,
  label: item.name,
}))

type TimezoneSelectProps = Pick<SelectProps<TimezoneValue>, 'readOnly'> & {
  label: string
  value: string | null | undefined
  onValueChange: (value: TimezoneValue, eventDetails: SelectChangeEventDetails) => void
}

export function TimezoneSelect({ label, value, onValueChange, readOnly }: TimezoneSelectProps) {
  const { t } = useTranslation(['common', 'accountSettings'])
  const selectedValue = timezones.find((item) => item.value === value)?.value ?? null
  const searchLabel = t(($) => $['account.timezoneSearchPlaceholder'], {
    ns: 'accountSettings',
  })

  return (
    <div className="grid min-w-0 gap-1">
      <SelectFilterProvider>
        <Select<TimezoneValue>
          items={timezoneItems}
          value={selectedValue}
          readOnly={readOnly}
          onValueChange={(nextValue, eventDetails) => {
            if (nextValue !== null && nextValue !== selectedValue)
              onValueChange(nextValue, eventDetails)
          }}
        >
          <SelectLabel>{label}</SelectLabel>
          <SelectTrigger>
            <SelectValue<TimezoneValue>
              placeholder={t(($) => $['placeholder.select'], { ns: 'common' })}
            />
            <SelectIcon />
          </SelectTrigger>
          <SelectPortal>
            <SelectPositioner>
              <SelectPopup className="w-(--anchor-width)">
                <SelectInputGroup>
                  <span
                    className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                    aria-hidden="true"
                  />
                  <SelectInput
                    spellCheck={false}
                    enterKeyHint="search"
                    aria-label={searchLabel}
                    placeholder={searchLabel}
                  />
                  <SelectClear />
                </SelectInputGroup>
                <SelectEmpty>
                  {t(($) => $['account.timezoneNoResults'], { ns: 'accountSettings' })}
                </SelectEmpty>
                <SelectList>
                  {timezones.map((item) => (
                    <SelectItem<TimezoneValue>
                      key={item.value}
                      value={item.value}
                      label={`${item.name} ${item.value}`}
                      className="h-auto min-h-8 py-1.5"
                    >
                      <SelectItemText className="wrap-anywhere text-clip whitespace-normal">
                        {item.name}
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectList>
              </SelectPopup>
            </SelectPositioner>
          </SelectPortal>
        </Select>
      </SelectFilterProvider>
    </div>
  )
}
