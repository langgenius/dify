import type { RefObject } from 'react'
import type { ModelParameterRule } from '../declarations'
import type { Node, NodeOutPutVar } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldItem, FieldLabel } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Radio, RadioGroup } from '@langgenius/dify-ui/radio-group'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
} from '@langgenius/dify-ui/slider'
import { Switch } from '@langgenius/dify-ui/switch'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import PromptEditor from '@/app/components/base/prompt-editor'
import TagInput from '@/app/components/base/tag-input'
import { BlockEnum } from '@/app/components/workflow/types'
import { useLanguage } from '../hooks'
import { isNullOrUndefined } from '../utils'

export type ParameterValue = number | string | string[] | boolean | undefined

type ParameterItemProps = {
  parameterRule: ModelParameterRule
  value?: ParameterValue
  onChange?: (value: ParameterValue) => void
  onSwitch?: (checked: boolean, assignValue: ParameterValue) => void
  isInWorkflow?: boolean
  nodesOutputVars?: NodeOutPutVar[]
  availableNodes?: Node[]
}

type WorkflowNodesMap = Record<string, Pick<Node['data'], 'title' | 'type'>>

type ParameterInputProps = {
  parameterRule: ModelParameterRule
  value: ParameterValue
  sliderLabel: string
  labelId: string
  language: ReturnType<typeof useLanguage>
  numberInputRef: RefObject<HTMLInputElement | null>
  isInWorkflow?: boolean
  nodesOutputVars?: NodeOutPutVar[]
  workflowNodesMap?: WorkflowNodesMap
  onInputChange: (newValue: ParameterValue) => void
}

const ParameterInput = ({
  parameterRule,
  value,
  sliderLabel,
  labelId,
  language,
  numberInputRef,
  isInWorkflow,
  nodesOutputVars,
  workflowNodesMap,
  onInputChange,
}: ParameterInputProps) => {
  const onNumberInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    let num = +e.target.value

    if (!isNullOrUndefined(parameterRule.max) && num > parameterRule.max) {
      num = parameterRule.max
      numberInputRef.current!.value = `${num}`
    }

    if (!isNullOrUndefined(parameterRule.min) && num < parameterRule.min) num = parameterRule.min

    onInputChange(num)
  }

  const onNumberInputBlur = () => {
    if (numberInputRef.current) numberInputRef.current.value = value as string
  }

  const onSlideChange = (num: number) => {
    if (!isNullOrUndefined(parameterRule.max) && num > parameterRule.max) {
      onInputChange(parameterRule.max)
      numberInputRef.current!.value = `${parameterRule.max}`
      return
    }

    if (!isNullOrUndefined(parameterRule.min) && num < parameterRule.min) {
      onInputChange(parameterRule.min)
      numberInputRef.current!.value = `${parameterRule.min}`
      return
    }

    onInputChange(num)
    numberInputRef.current!.value = `${num}`
  }

  const onRadioChange = (v: boolean) => {
    onInputChange(v)
  }

  const onStringInputChange = (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    onInputChange(e.target.value)
  }

  const onTagChange = (newSequences: string[]) => {
    onInputChange(newSequences)
  }

  const numberInputWithSlide =
    (parameterRule.type === 'int' || parameterRule.type === 'float') &&
    !isNullOrUndefined(parameterRule.min) &&
    !isNullOrUndefined(parameterRule.max)

  if (parameterRule.type === 'int') {
    let step = 100
    if (parameterRule.max) {
      if (parameterRule.max < 100) step = 1
      else if (parameterRule.max < 1000) step = 10
    }

    if (!numberInputWithSlide) {
      return (
        <input
          aria-label={sliderLabel}
          ref={numberInputRef}
          className="ms-4 block h-8 w-16 shrink-0 appearance-none rounded-lg bg-components-input-bg-normal ps-3 system-sm-regular text-components-input-text-filled outline-hidden"
          type="number"
          max={parameterRule.max}
          min={parameterRule.min}
          step={1}
          onChange={onNumberInputChange}
          onBlur={onNumberInputBlur}
        />
      )
    }

    return (
      <Fieldset className="flex items-center">
        <FieldsetLegend className="sr-only">{sliderLabel}</FieldsetLegend>
        <Slider
          className="w-30"
          value={value as number}
          min={parameterRule.min}
          max={parameterRule.max}
          step={step}
          onValueChange={onSlideChange}
        >
          <SliderLabel className="sr-only">{sliderLabel}</SliderLabel>
          <SliderControl>
            <SliderTrack>
              <SliderIndicator />
              <SliderThumb />
            </SliderTrack>
          </SliderControl>
        </Slider>
        <input
          aria-label={sliderLabel}
          ref={numberInputRef}
          className="ms-4 block h-8 w-16 shrink-0 appearance-none rounded-lg bg-components-input-bg-normal ps-3 system-sm-regular text-components-input-text-filled outline-hidden"
          type="number"
          max={parameterRule.max}
          min={parameterRule.min}
          step={step}
          onChange={onNumberInputChange}
          onBlur={onNumberInputBlur}
        />
      </Fieldset>
    )
  }

  if (parameterRule.type === 'float') {
    if (!numberInputWithSlide) {
      return (
        <input
          aria-label={sliderLabel}
          ref={numberInputRef}
          className="ms-4 block h-8 w-16 shrink-0 appearance-none rounded-lg bg-components-input-bg-normal ps-3 system-sm-regular text-components-input-text-filled outline-hidden"
          type="number"
          max={parameterRule.max}
          min={parameterRule.min}
          step={+`0.${parameterRule.precision || 0}`}
          onChange={onNumberInputChange}
          onBlur={onNumberInputBlur}
        />
      )
    }

    return (
      <Fieldset className="flex items-center">
        <FieldsetLegend className="sr-only">{sliderLabel}</FieldsetLegend>
        <Slider
          className="w-30"
          value={value as number}
          min={parameterRule.min}
          max={parameterRule.max}
          step={0.1}
          onValueChange={onSlideChange}
        >
          <SliderLabel className="sr-only">{sliderLabel}</SliderLabel>
          <SliderControl>
            <SliderTrack>
              <SliderIndicator />
              <SliderThumb />
            </SliderTrack>
          </SliderControl>
        </Slider>
        <input
          aria-label={sliderLabel}
          ref={numberInputRef}
          className="ms-4 block h-8 w-16 shrink-0 appearance-none rounded-lg bg-components-input-bg-normal ps-3 system-sm-regular text-components-input-text-filled outline-hidden"
          type="number"
          max={parameterRule.max}
          min={parameterRule.min}
          step={0.1}
          onChange={onNumberInputChange}
          onBlur={onNumberInputBlur}
        />
      </Fieldset>
    )
  }

  if (parameterRule.type === 'boolean') {
    const booleanValue = typeof value === 'boolean' ? value : undefined
    const translatedLabel = parameterRule.label[language] || parameterRule.label.en_US

    return (
      <Field name={parameterRule.name} className="contents">
        <Fieldset
          render={
            <RadioGroup<boolean>
              className="w-37.5 gap-3"
              value={booleanValue}
              onValueChange={onRadioChange}
            />
          }
        >
          <FieldsetLegend className="sr-only">{translatedLabel}</FieldsetLegend>
          <FieldItem>
            <FieldLabel className="flex w-17.5 cursor-pointer items-center gap-1.5 system-sm-regular text-text-secondary">
              <Radio<boolean> value={true} />
              True
            </FieldLabel>
          </FieldItem>
          <FieldItem>
            <FieldLabel className="flex w-17.5 cursor-pointer items-center gap-1.5 system-sm-regular text-text-secondary">
              <Radio<boolean> value={false} />
              False
            </FieldLabel>
          </FieldItem>
        </Fieldset>
      </Field>
    )
  }

  if (parameterRule.type === 'string' && !parameterRule.options?.length) {
    if (isInWorkflow && nodesOutputVars) {
      return (
        <div className="ms-4 w-50 rounded-lg bg-components-input-bg-normal px-2 py-1">
          <PromptEditor
            aria-labelledby={labelId}
            compact
            className="min-h-5.5 text-[13px]"
            placeholderClassName="truncate"
            value={value as string}
            onChange={(text) => {
              onInputChange(text)
            }}
            workflowVariableBlock={{
              show: true,
              variables: nodesOutputVars,
              workflowNodesMap,
            }}
            editable
          />
        </div>
      )
    }

    return (
      <input
        aria-labelledby={labelId}
        className={cn(
          isInWorkflow ? 'w-37.5' : 'w-full',
          'ms-4 flex h-8 appearance-none items-center rounded-lg bg-components-input-bg-normal px-3 system-sm-regular text-components-input-text-filled outline-hidden',
        )}
        value={value as string}
        onChange={onStringInputChange}
      />
    )
  }

  if (parameterRule.type === 'text') {
    if (isInWorkflow && nodesOutputVars) {
      return (
        <div className="ms-4 w-full rounded-lg bg-components-input-bg-normal px-2 py-1">
          <PromptEditor
            aria-labelledby={labelId}
            aria-multiline
            compact
            className="min-h-14 text-[13px]"
            placeholderClassName="line-clamp-2 h-auto"
            value={value as string}
            onChange={(text) => {
              onInputChange(text)
            }}
            workflowVariableBlock={{
              show: true,
              variables: nodesOutputVars,
              workflowNodesMap,
            }}
            editable
          />
        </div>
      )
    }

    return (
      <textarea
        aria-labelledby={labelId}
        className="ms-4 h-20 w-full rounded-lg bg-components-input-bg-normal px-1 system-sm-regular text-components-input-text-filled"
        value={value as string}
        onChange={onStringInputChange}
      />
    )
  }

  if (parameterRule.type === 'string' && !!parameterRule.options?.length) {
    return (
      <Select value={value as string} onValueChange={(v) => onInputChange(v ?? undefined)}>
        <SelectLabel className="sr-only">{sliderLabel}</SelectLabel>
        <SelectTrigger className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {parameterRule.options.map((option) => (
            <SelectItem key={option} value={option}>
              <SelectItemText>{option}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    )
  }

  if (parameterRule.type === 'tag') {
    return (
      <div className={cn('h-8! w-full')}>
        <TagInput
          items={value as string[]}
          onChange={onTagChange}
          customizedConfirmKey="Tab"
          isInWorkflow={isInWorkflow}
          required={parameterRule.required}
        />
      </div>
    )
  }

  return null
}

function ParameterItem({
  parameterRule,
  value,
  onChange,
  onSwitch,
  isInWorkflow,
  nodesOutputVars,
  availableNodes = [],
}: ParameterItemProps) {
  const { t } = useTranslation(['workflow'])
  const language = useLanguage()
  const labelId = useId()
  const [localValue, setLocalValue] = useState(value)
  const numberInputRef = useRef<HTMLInputElement>(null)

  const workflowNodesMap = useMemo(() => {
    if (!isInWorkflow || !availableNodes.length) return undefined

    return availableNodes.reduce<Record<string, Pick<Node['data'], 'title' | 'type'>>>(
      (acc, node) => {
        acc[node.id] = {
          title: node.data.title,
          type: node.data.type,
        }
        if (node.data.type === BlockEnum.Start) {
          acc.sys = {
            title: t(($) => $['blocks.start'], { ns: 'workflow' }),
            type: BlockEnum.Start,
          }
        }
        return acc
      },
      {},
    )
  }, [availableNodes, isInWorkflow, t])

  const getDefaultValue = () => {
    let defaultValue: ParameterValue

    if (parameterRule.type === 'int' || parameterRule.type === 'float')
      defaultValue = isNullOrUndefined(parameterRule.default)
        ? parameterRule.min || 0
        : parameterRule.default
    else if (parameterRule.type === 'string' || parameterRule.type === 'text')
      defaultValue = parameterRule.default || ''
    else if (parameterRule.type === 'boolean')
      defaultValue = !isNullOrUndefined(parameterRule.default) ? parameterRule.default : false
    else if (parameterRule.type === 'tag')
      defaultValue = !isNullOrUndefined(parameterRule.default) ? parameterRule.default : []

    return defaultValue
  }

  const renderValue = value ?? localValue ?? getDefaultValue()
  const sliderLabel = parameterRule.label[language] || parameterRule.label.en_US

  const handleInputChange = (newValue: ParameterValue) => {
    setLocalValue(newValue)

    if (
      onChange &&
      (parameterRule.name === 'stop' || !isNullOrUndefined(value) || parameterRule.required)
    )
      onChange(newValue)
  }

  const handleSwitch = (checked: boolean) => {
    if (onSwitch) {
      const assignValue: ParameterValue = localValue ?? getDefaultValue()

      onSwitch(checked, assignValue)
    }
  }

  useEffect(() => {
    if ((parameterRule.type === 'int' || parameterRule.type === 'float') && numberInputRef.current)
      numberInputRef.current.value =
        typeof renderValue === 'number' || typeof renderValue === 'string'
          ? String(renderValue)
          : ''
  }, [value, parameterRule.type, renderValue])

  return (
    <div className="mb-2 flex items-center justify-between">
      <div className="shrink-0 basis-1/2">
        <div className={cn('flex w-full shrink-0 items-center')}>
          {!parameterRule.required && parameterRule.name !== 'stop' && (
            <div className="me-2 w-7">
              <Switch
                aria-labelledby={labelId}
                checked={!isNullOrUndefined(value)}
                onCheckedChange={handleSwitch}
                size="md"
              />
            </div>
          )}
          <div
            id={labelId}
            className="me-0.5 truncate system-xs-regular text-text-secondary"
            title={sliderLabel}
          >
            {sliderLabel}
          </div>
          {parameterRule.help && (
            <Infotip>
              <InfotipTrigger aria-labelledby={labelId} className="me-1" />
              <InfotipContent aria-labelledby={labelId} className="w-37.5 whitespace-pre-wrap">
                {parameterRule.help[language] || parameterRule.help.en_US}
              </InfotipContent>
            </Infotip>
          )}
        </div>
        {parameterRule.type === 'tag' && (
          <div className={cn(!isInWorkflow && 'w-37.5', 'system-xs-regular text-text-tertiary')}>
            {parameterRule?.tagPlaceholder?.[language]}
          </div>
        )}
      </div>
      <ParameterInput
        parameterRule={parameterRule}
        value={renderValue}
        sliderLabel={sliderLabel}
        labelId={labelId}
        language={language}
        numberInputRef={numberInputRef}
        isInWorkflow={isInWorkflow}
        nodesOutputVars={nodesOutputVars}
        workflowNodesMap={workflowNodesMap}
        onInputChange={handleInputChange}
      />
    </div>
  )
}

export default ParameterItem
