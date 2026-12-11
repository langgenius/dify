'use client'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Select,
  SelectItem,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { memo, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { SUB_VARIABLES } from '../../constants'

type Props = {
  value: string
  onChange: (value: string) => void
  disabled?: boolean
  className?: string
}

type SubVariableOption = {
  value: string
  name: string
}

const SubVariablePicker = ({ value, onChange, className, disabled }: Props) => {
  const { t } = useTranslation(['common', 'workflow'])
  const subVarOptions = useMemo<SubVariableOption[]>(
    () =>
      SUB_VARIABLES.map((item) => ({
        value: item,
        name: item,
      })),
    [],
  )
  const selectedOption = useMemo(() => {
    return subVarOptions.find((option) => option.value === value) ?? null
  }, [subVarOptions, value])

  return (
    <div className={cn(className)}>
      <Select
        disabled={disabled}
        value={selectedOption?.value ?? null}
        onValueChange={(nextValue) => nextValue && onChange(nextValue)}
      >
        <SelectTrigger
          aria-label={t(($) => $['nodes.listFilter.filterConditionKey'], { ns: 'workflow' })}
          className="bg-transparent p-0 hover:bg-transparent focus-visible:bg-transparent"
        >
          <SelectValue className="group/sub-variable-picker flex h-8 items-center rounded-lg bg-components-input-bg-normal ps-1 hover:bg-state-base-hover-alt">
            {selectedOption ? (
              <span className="flex min-w-0 justify-start">
                <span className="inline-flex h-6 max-w-full items-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-components-badge-white-to-dark px-1.5 text-text-accent shadow-xs">
                  <span
                    aria-hidden
                    className="i-custom-vender-solid-development-variable-02 size-3.5 shrink-0 text-text-accent"
                  />
                  <span className="ms-0.5 truncate system-xs-medium">{selectedOption.name}</span>
                </span>
              </span>
            ) : (
              <span className="flex min-w-0 items-center ps-1 system-sm-regular text-components-input-text-placeholder group-hover/sub-variable-picker:text-text-tertiary">
                <span
                  aria-hidden
                  className="me-1 i-custom-vender-solid-development-variable-02 size-4 shrink-0"
                />
                <span className="truncate">
                  {t(($) => $['placeholder.select'], { ns: 'common' })}
                </span>
              </span>
            )}
          </SelectValue>
        </SelectTrigger>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup className="w-41.25">
              <SelectList className="max-h-none p-1">
                {subVarOptions.map((option) => (
                  <SelectItem
                    key={option.value}
                    value={option.value}
                    className="h-8 py-0 ps-1 pe-5"
                  >
                    <div className="flex h-6 items-center justify-between">
                      <div className="flex h-full items-center">
                        <span
                          aria-hidden
                          className="me-1.25 i-custom-vender-solid-development-variable-02 h-3.5 w-3.5 text-text-accent"
                        />
                        <SelectItemText className="me-0 system-sm-medium text-text-secondary">
                          {option.name}
                        </SelectItemText>
                      </div>
                    </div>
                  </SelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </div>
  )
}
export default memo(SubVariablePicker)
