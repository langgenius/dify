'use client'
import type { TextareaProps } from '@langgenius/dify-ui/textarea'
import type { ValueSelector, Var } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { memo, useCallback, useEffect, useRef, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import VarReferencePicker from '@/app/components/workflow/nodes/_base/components/variable/var-reference-picker'
import { VarType } from '@/app/components/workflow/types'
import TagLabel from './tag-label'
import TypeSwitch from './type-switch'

type Props = {
  isVariable?: boolean
  onIsVariableChange?: (isVariable: boolean) => void
  nodeId: string
  valueSelector?: ValueSelector
  onValueSelectorChange?: (valueSelector: ValueSelector | string) => void
  value?: string
  onValueChange?: TextareaProps['onValueChange']
}

const i18nPrefix = 'nodes.humanInput.insertInputField'

type PlaceholderProps = {
  varPickerProps: {
    nodeId: string
    value: ValueSelector
    onChange: (valueSelector: ValueSelector | string) => void
    readonly: boolean
    filterVar: (varPayload: Var) => boolean
    isJustShowValue?: boolean
  }
  onTypeClick: (isVariable: boolean) => void
}
const Placeholder = ({ varPickerProps, onTypeClick }: PlaceholderProps) => {
  const { t } = useTranslation(['workflowHumanInput'])
  return (
    <div className="mt-1 h-20 rounded-lg bg-components-input-bg-normal px-3 pt-2 system-sm-regular text-text-tertiary">
      <div className="flex flex-wrap items-center leading-5">
        <Trans
          i18nKey={($) => $[`${i18nPrefix}.prePopulateFieldPlaceholder`]}
          ns="workflowHumanInput"
          components={{
            staticContent: (
              <TagLabel type="edit" className="mx-1" onClick={() => onTypeClick(false)}>
                {t(($) => $[`${i18nPrefix}.staticContent`], { ns: 'workflowHumanInput' })}
              </TagLabel>
            ),
            variable: (
              <VarReferencePicker
                {...varPickerProps}
                trigger={
                  <TagLabel type="variable" className="mx-1">
                    {t(($) => $[`${i18nPrefix}.variable`], { ns: 'workflowHumanInput' })}
                  </TagLabel>
                }
              />
            ),
          }}
        />
      </div>
    </div>
  )
}

const PrePopulate = ({
  isVariable = false,
  onIsVariableChange,
  nodeId,
  valueSelector,
  onValueSelectorChange,
  value,
  onValueChange,
}: Props) => {
  const { t } = useTranslation(['workflowHumanInput'])
  const [onPlaceholderClicked, setOnPlaceholderClicked] = useState(false)
  const handleTypeChange = useCallback(
    (isVar: boolean) => {
      setOnPlaceholderClicked(true)
      onIsVariableChange?.(isVar)
    },
    [onIsVariableChange],
  )

  const [isFocus, setIsFocus] = useState(false)
  const staticTextareaRef = useRef<HTMLTextAreaElement>(null)

  const varPickerProps = {
    nodeId,
    value: valueSelector || [],
    onChange: onValueSelectorChange!,
    readonly: false,
    filterVar: (varPayload: Var) => {
      const textVariableTypes: readonly VarType[] = [VarType.string, VarType.number, VarType.secret]
      return textVariableTypes.includes(varPayload.type)
    },
  }

  const isShowPlaceholder =
    !onPlaceholderClicked && (isVariable ? !valueSelector || valueSelector.length === 0 : !value)

  useEffect(() => {
    if (!isShowPlaceholder && !isVariable) staticTextareaRef.current?.focus()
  }, [isShowPlaceholder, isVariable])

  if (isShowPlaceholder)
    return <Placeholder varPickerProps={varPickerProps} onTypeClick={handleTypeChange} />

  if (isVariable) {
    return (
      <div className="relative h-20 rounded-lg border border-transparent bg-components-input-bg-normal px-3 pt-2">
        <VarReferencePicker {...varPickerProps} isJustShowValue />
        <TypeSwitch
          className="absolute inset-s-1.5 bottom-1"
          isVariable={isVariable}
          onIsVariableChange={handleTypeChange}
        />
      </div>
    )
  }
  return (
    <div
      className={cn(
        'relative min-h-20 rounded-lg border border-transparent bg-components-input-bg-normal pb-1',
        isFocus &&
          'bg-components-input-bg-active outline-2 outline-offset-0 outline-state-accent-solid outline-solid',
      )}
    >
      <Textarea
        ref={staticTextareaRef}
        aria-label={t(($) => $[`${i18nPrefix}.staticContent`], { ns: 'workflowHumanInput' })}
        value={value || ''}
        // oxlint-disable-next-line shadcn/no-restyle -- The enclosing pre-population surface paints the focus outline around the textarea and type switch.
        className="h-10.75 min-h-10.75 rounded-none border-none bg-transparent px-3 hover:bg-transparent focus:bg-transparent focus:outline-none"
        onValueChange={(nextValue, eventDetails) => onValueChange?.(nextValue, eventDetails)}
        onFocus={() => {
          setOnPlaceholderClicked(true)
          setIsFocus(true)
        }}
        onBlur={() => setIsFocus(false)}
      />
      <TypeSwitch
        className="absolute inset-s-1.5 bottom-1"
        isVariable={isVariable}
        onIsVariableChange={handleTypeChange}
      />
    </div>
  )
}
export default memo(PrePopulate)
