'use client'
import type { FC } from 'react'
import type { IInputTypeIconProps } from '@/app/components/app/configuration/config-var/input-type-icon'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import * as React from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import IconTypeIcon from '@/app/components/app/configuration/config-var/input-type-icon'

type Option = { name: string; value: string; type: string }
export type Props = Readonly<{
  triggerClassName?: string
  className?: string
  value: string | undefined
  options: Option[]
  onChange: (value: string) => void
  notSelectedVarTip?: string | null
}>

const VarItem: FC<{ item: Option }> = ({ item }) => (
  <div className="flex h-4.5 items-center space-x-1 rounded-sm bg-[#EFF8FF] px-1">
    <IconTypeIcon type={item.type as IInputTypeIconProps['type']} className="text-[#1570EF]" />
    <div className="flex text-xs font-medium text-[#1570EF]">
      <span className="opacity-60">{'{{'}</span>
      <span className="max-w-37.5 truncate">{item.value}</span>
      <span className="opacity-60">{'}}'}</span>
    </div>
  </div>
)

const VarPicker: FC<Props> = ({
  triggerClassName,
  className,
  value,
  options,
  onChange,
  notSelectedVarTip,
}) => {
  const { t } = useTranslation(['appDebug'])
  const [open, setOpen] = useState(false)
  const currItem = options.find((item) => item.value === value)
  const notSetVar = !currItem

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        nativeButton={false}
        render={
          <div className={cn('group', triggerClassName)}>
            <div
              className={cn(
                className,
                notSetVar
                  ? 'border-[#FEDF89] bg-[#FFFCF5] text-[#DC6803]'
                  : 'border-components-button-secondary-border text-text-accent hover:bg-components-button-secondary-bg',
                'bg-transparent group-data-popup-open:bg-components-button-secondary-bg',
                `flex h-8 cursor-pointer items-center justify-center space-x-1 rounded-lg border px-2 text-[13px] font-medium shadow-xs`,
              )}
            >
              <div>
                {currItem ? (
                  <VarItem item={currItem} />
                ) : (
                  <div>
                    {notSelectedVarTip ||
                      t(($) => $['feature.dataSet.queryVariable.choosePlaceholder'], {
                        ns: 'appDebug',
                      })}
                  </div>
                )}
              </div>
              <span
                aria-hidden="true"
                className="i-ri-arrow-down-s-line size-3.5 group-data-popup-open:rotate-180 group-data-popup-open:text-text-tertiary"
              />
            </div>
          </div>
        }
      />
      <PopoverContent
        align="end"
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        {options.length > 0 ? (
          <div className="max-h-[50vh] w-60 overflow-y-auto rounded-lg border border-components-panel-border bg-components-panel-bg p-1 shadow-lg">
            {options.map(({ name, value, type }) => (
              <button
                type="button"
                key={value}
                className="flex w-full rounded-lg px-3 py-1 text-start hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                onClick={() => {
                  onChange(value)
                  setOpen(false)
                }}
              >
                <VarItem item={{ name, value, type }} />
              </button>
            ))}
          </div>
        ) : (
          <div className="w-60 rounded-lg border border-components-panel-border bg-components-panel-bg p-6 shadow-lg">
            <div className="mb-1 text-sm font-medium text-text-secondary">
              {t(($) => $['feature.dataSet.queryVariable.noVar'], { ns: 'appDebug' })}
            </div>
            <div className="text-xs/normal text-text-tertiary">
              {t(($) => $['feature.dataSet.queryVariable.noVarTip'], { ns: 'appDebug' })}
            </div>
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}

export default React.memo(VarPicker)
