import type { MenuRadioGroupProps } from '@langgenius/dify-ui/menu'
import type { NodeOutPutVar, ValueSelector } from '@/app/components/workflow/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Menu,
  MenuContent,
  MenuRadioGroup,
  MenuRadioItem,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { capitalize } from 'es-toolkit/string'
import { memo, useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import VarReferenceVars from '@/app/components/workflow/nodes/_base/components/variable/var-reference-vars'
import { VarKindType } from '@/app/components/workflow/nodes/_base/types'
import { VarType } from '@/app/components/workflow/types'
import { variableTransformer } from '@/app/components/workflow/utils/variable'
import VariableTag from '../../_base/components/variable-tag'

const options = [VarKindType.variable, VarKindType.constant]

type ConditionNumberInputProps = {
  numberVarType?: VarKindType
  onNumberVarTypeChange: NonNullable<MenuRadioGroupProps<VarKindType>['onValueChange']>
  value: string
  onValueChange: (v: string) => void
  variables: NodeOutPutVar[]
  isShort?: boolean
  unit?: string
}
const ConditionNumberInput = ({
  numberVarType = VarKindType.constant,
  onNumberVarTypeChange,
  value,
  onValueChange,
  variables,
  isShort,
  unit,
}: ConditionNumberInputProps) => {
  const searchInputRef = useRef<HTMLInputElement>(null)
  const { t } = useTranslation(['workflowLogic'])
  const [variableSelectorVisible, setVariableSelectorVisible] = useState(false)
  const [isFocus, setIsFocus] = useState(false)

  const handleSelectVariable = useCallback(
    (valueSelector: ValueSelector) => {
      onValueChange(variableTransformer(valueSelector) as string)
      setVariableSelectorVisible(false)
    },
    [onValueChange],
  )

  return (
    <div className="flex cursor-pointer items-center">
      <Menu>
        <MenuTrigger render={<Button className="shrink-0" variant="ghost" size="sm" />}>
          {capitalize(numberVarType)}
          <span aria-hidden="true" className="i-ri-arrow-down-s-line size-3.5" />
        </MenuTrigger>
        <MenuContent
          align="start"
          sideOffset={2}
          className="w-28 rounded-xl border-[0.5px] bg-components-panel-bg-blur"
        >
          <MenuRadioGroup value={numberVarType} onValueChange={onNumberVarTypeChange}>
            {options.map((option) => (
              <MenuRadioItem
                key={option}
                value={option}
                closeOnClick
                className={cn(
                  'h-7 rounded-md px-3',
                  'text-[13px] font-medium text-text-secondary',
                  numberVarType === option && 'bg-state-base-hover',
                )}
              >
                {capitalize(option)}
              </MenuRadioItem>
            ))}
          </MenuRadioGroup>
        </MenuContent>
      </Menu>
      <div className="mx-1 h-4 w-px bg-divider-regular"></div>
      <div className="ms-0.5 w-0 grow">
        {numberVarType === VarKindType.variable && (
          <Popover open={variableSelectorVisible} onOpenChange={setVariableSelectorVisible}>
            <PopoverTrigger nativeButton={false} render={<div className="w-full" />}>
              {value && (
                <VariableTag
                  valueSelector={variableTransformer(value) as string[]}
                  varType={VarType.number}
                  isShort={isShort}
                />
              )}
              {!value && (
                <div className="flex h-6 items-center p-1 text-[13px] text-components-input-text-placeholder">
                  <span
                    aria-hidden
                    className="me-1 i-custom-vender-solid-development-variable-02 size-4 shrink-0"
                  />
                  <div className="w-0 grow truncate">
                    {t(($) => $['nodes.ifElse.selectVariable'], { ns: 'workflowLogic' })}
                  </div>
                </div>
              )}
            </PopoverTrigger>
            <PopoverContent
              initialFocus={searchInputRef}
              align="start"
              sideOffset={2}
              className="border-none bg-transparent shadow-none"
            >
              <div
                className={cn(
                  'w-74 rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg-blur pt-1 shadow-lg',
                  isShort && 'w-50',
                )}
              >
                <VarReferenceVars
                  searchInputRef={searchInputRef}
                  vars={variables}
                  onChange={handleSelectVariable}
                />
              </div>
            </PopoverContent>
          </Popover>
        )}
        {numberVarType === VarKindType.constant && (
          <div className="relative">
            <input
              className={cn(
                'block w-full appearance-none bg-transparent px-2 text-[13px] text-components-input-text-filled outline-hidden placeholder:text-components-input-text-placeholder',
                unit && 'pe-6',
              )}
              type="number"
              value={value}
              onChange={(e) => onValueChange(e.target.value)}
              placeholder={t(($) => $['nodes.ifElse.enterValue'], { ns: 'workflowLogic' })}
              onFocus={() => setIsFocus(true)}
              onBlur={() => setIsFocus(false)}
            />
            {!isFocus && unit && (
              <div className="absolute inset-e-2 top-[50%] translate-y-[-50%] system-sm-regular text-text-tertiary">
                {unit}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default memo(ConditionNumberInput)
