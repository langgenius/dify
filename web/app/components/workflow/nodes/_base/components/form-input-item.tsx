import type { ResourceVarInputs } from '../types'
import type { FormInputSchema } from './form-input-item.helpers'
import type { FormOption } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { Event, Tool } from '@/app/components/tools/types'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import type { ToolWithProvider, ValueSelector, Var } from '@/app/components/workflow/types'
import { cn } from '@langgenius/dify-ui/cn'
import { NumberField, NumberFieldGroup, NumberFieldInput } from '@langgenius/dify-ui/number-field'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { CheckboxList } from '@/app/components/base/checkbox-list'
import { useLanguage } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { AppSelector } from '@/app/components/plugins/plugin-detail-panel/app-selector'
import ModelParameterModal from '@/app/components/plugins/plugin-detail-panel/model-selector'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { ToolDatePicker } from '@/app/components/tools/parameters/tool-date-picker'
import { ToolDateRangePicker } from '@/app/components/tools/parameters/tool-date-range-picker'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import MixedVariableTextInput from '@/app/components/workflow/nodes/tool/components/mixed-variable-text-input'
import { VarType } from '@/app/components/workflow/types'
import { pluginDynamicOptionsMutationOptions } from '@/service/plugin-list-queries'
import { triggerPluginDynamicOptionsQueryOptions } from '@/service/trigger-queries'
import { VarKindType } from '../types'
import FormInputBoolean from './form-input-boolean'
import {
  filterVisibleOptions,
  getCheckboxListOptions,
  getCheckboxListValue,
  getDynamicOptionsResetKey,
  getFilterVar,
  getFormInputState,
  getSelectedLabels,
  getTargetVarType,
  getVarKindType,
  mapSelectItems,
  normalizeVariableSelectorValue,
} from './form-input-item.helpers'
import { JsonEditorField, MultiSelectField } from './form-input-item.sections'
import FormInputTypeSwitch from './form-input-type-switch'
import VarReferencePicker from './variable/var-reference-picker'

type Props = {
  readOnly: boolean
  labelId?: string
  nodeId: string
  schema: FormInputSchema
  value: ResourceVarInputs
  onChange: (value: ResourceVarInputs) => void
  currentTool?: Tool | Event
  currentProvider?: ToolWithProvider | TriggerWithProvider
  showManageInputField?: boolean
  onManageInputField?: () => void
  extraParams?: Record<string, unknown>
  providerType?: 'tool' | 'trigger'
  staticSchema?: boolean
  disableVariableInsertion?: boolean
}

type FormInputValue =
  | string
  | number
  | boolean
  | string[]
  | Record<string, unknown>
  | null
  | undefined

const FormInputItem = ({
  readOnly,
  labelId,
  nodeId,
  schema,
  value,
  onChange,
  currentTool,
  currentProvider,
  showManageInputField,
  onManageInputField,
  extraParams,
  providerType,
  staticSchema = false,
  disableVariableInsertion = false,
}: Props) => {
  const language = useLanguage()
  const [toolOptionsResult, setToolOptionsResult] = useState<{
    resetKey: string
    options: FormOption[]
  } | null>(null)
  const [isLoadingToolsOptions, setIsLoadingToolsOptions] = useState(false)

  const formState = getFormInputState(schema, value[schema.variable])

  const {
    defaultValue,
    isAppSelector,
    isBoolean,
    isCheckbox,
    isConstant,
    isDate,
    isDateRange,
    isDynamicSelect,
    isModelSelector,
    isMultipleSelect,
    isNumber,
    isSelect,
    isShowJSONEditor,
    isString,
    options,
    placeholder,
    scope,
    showTypeSwitch,
    showVariableSelector,
    variable,
  } = formState
  const varInput = value[variable]
  const dynamicOptionsResetKey = useMemo(
    () => getDynamicOptionsResetKey(value, schema.reset_on_change),
    [schema.reset_on_change, value],
  )

  const { availableVars, availableNodesWithParent } = useAvailableVarList(nodeId, {
    onlyLeafNodeVar: false,
    filterVar: (varPayload: Var) => {
      const textVariableTypes: readonly VarType[] = [VarType.string, VarType.number, VarType.secret]

      return textVariableTypes.includes(varPayload.type)
    },
  })

  // Fetch dynamic options hook for tools
  const { mutateAsync: fetchDynamicOptions } = useMutation(pluginDynamicOptionsMutationOptions())

  // Fetch dynamic options hook for triggers
  const { data: triggerDynamicOptions, isLoading: isTriggerOptionsLoading } = useQuery({
    ...triggerPluginDynamicOptionsQueryOptions(
      {
        plugin_id: currentProvider?.plugin_id || '',
        provider: currentProvider?.name || '',
        action: currentTool?.name || '',
        parameter: variable || '',
        extra: extraParams,
        credential_id: currentProvider?.credential_id || '',
      },
      !staticSchema &&
        isDynamicSelect &&
        providerType === PluginCategoryEnum.trigger &&
        !!currentTool &&
        !!currentProvider,
    ),
    // This select has no error slot, so the query cache reports a failure, as it does for the
    // tool options mutation above.
    meta: undefined,
  })

  // Computed values for dynamic options (unified for triggers and tools)
  const triggerOptions = triggerDynamicOptions?.options
  const toolsOptions =
    toolOptionsResult?.resetKey === dynamicOptionsResetKey ? toolOptionsResult.options : null
  const dynamicOptions =
    providerType === PluginCategoryEnum.trigger ? (triggerOptions ?? toolsOptions) : toolsOptions
  const isLoadingOptions =
    providerType === PluginCategoryEnum.trigger
      ? isTriggerOptionsLoading || isLoadingToolsOptions
      : isLoadingToolsOptions

  const pluginId = currentProvider?.plugin_id || ''
  const providerName = currentProvider?.name || ''
  const toolName = currentTool?.name || ''
  const hasCurrentTool = Boolean(currentTool)
  const hasCurrentProvider = Boolean(currentProvider)

  // Fetch dynamic options for tools only (triggers use hook directly)
  useEffect(() => {
    let ignoreResult = false

    const fetchPanelDynamicOptions = async () => {
      if (
        !staticSchema &&
        isDynamicSelect &&
        hasCurrentTool &&
        hasCurrentProvider &&
        providerType === PluginCategoryEnum.tool
      ) {
        setToolOptionsResult(null)
        setIsLoadingToolsOptions(true)
        try {
          const data = await fetchDynamicOptions({
            plugin_id: pluginId,
            provider: providerName,
            action: toolName,
            parameter: variable || '',
            provider_type: providerType,
            extra: extraParams,
          })
          if (!ignoreResult)
            setToolOptionsResult({ resetKey: dynamicOptionsResetKey, options: data.options })
        } catch (error) {
          if (!ignoreResult) {
            console.error('Failed to fetch dynamic options:', error)
            setToolOptionsResult({ resetKey: dynamicOptionsResetKey, options: [] })
          }
        } finally {
          if (!ignoreResult) setIsLoadingToolsOptions(false)
        }
      }
    }

    void fetchPanelDynamicOptions()

    return () => {
      ignoreResult = true
    }
  }, [
    staticSchema,
    isDynamicSelect,
    hasCurrentTool,
    hasCurrentProvider,
    pluginId,
    providerName,
    toolName,
    variable,
    extraParams,
    providerType,
    dynamicOptionsResetKey,
    fetchDynamicOptions,
  ])

  const handleTypeChange = (newType: string) => {
    if (newType === VarKindType.variable) {
      onChange({
        ...value,
        [variable]: {
          ...varInput,
          type: VarKindType.variable,
          value: '',
        },
      })
    } else {
      onChange({
        ...value,
        [variable]: {
          ...varInput,
          type: VarKindType.constant,
          value: defaultValue,
        },
      })
    }
  }

  const handleValueChange = (newValue: FormInputValue) => {
    const nextType = getVarKindType(formState) ?? varInput?.type ?? VarKindType.constant
    onChange({
      ...value,
      [variable]: {
        ...varInput,
        type: nextType,
        value: newValue,
      },
    })
  }

  const handleAppOrModelSelect = (newValue: Record<string, unknown>) => {
    const nextType = getVarKindType(formState) ?? varInput?.type ?? VarKindType.constant
    onChange({
      ...value,
      [variable]: {
        ...varInput,
        type: nextType,
        value: newValue,
      },
    })
  }

  const handleVariableSelectorChange = (newValue: ValueSelector | string, variable: string) => {
    onChange({
      ...value,
      [variable]: {
        ...varInput,
        type: VarKindType.variable,
        value: normalizeVariableSelectorValue(newValue),
      },
    })
  }

  const availableCheckboxOptions = useMemo(
    () => filterVisibleOptions(options, value),
    [options, value],
  )
  const checkboxListOptions = useMemo(
    () => getCheckboxListOptions(availableCheckboxOptions, language),
    [availableCheckboxOptions, language],
  )
  const checkboxListValue = useMemo(
    () => getCheckboxListValue(varInput?.value, defaultValue, availableCheckboxOptions),
    [availableCheckboxOptions, defaultValue, varInput?.value],
  )

  const visibleSelectOptions = useMemo(() => filterVisibleOptions(options, value), [options, value])
  const visibleDynamicOptions = useMemo(
    () => filterVisibleOptions(dynamicOptions || options || [], value),
    [dynamicOptions, options, value],
  )
  const staticSelectItems = useMemo(
    () => mapSelectItems(visibleSelectOptions, language),
    [language, visibleSelectOptions],
  )
  const dynamicSelectItems = useMemo(
    () => mapSelectItems(visibleDynamicOptions, language),
    [language, visibleDynamicOptions],
  )
  const selectedLabels = useMemo(
    () =>
      getSelectedLabels(
        varInput?.value as string[] | undefined,
        isDynamicSelect ? visibleDynamicOptions : visibleSelectOptions,
        language,
      ),
    [isDynamicSelect, language, varInput?.value, visibleDynamicOptions, visibleSelectOptions],
  )

  const handleCheckboxListChange = (selected: string[]) => {
    onChange({
      ...value,
      [variable]: {
        ...varInput,
        type: VarKindType.constant,
        value: selected,
      },
    })
  }
  const selectedStaticOption =
    staticSelectItems.find((item) => item.value === (varInput?.value as string | undefined)) ?? null
  const selectedDynamicOption =
    dynamicSelectItems.find((item) => item.value === (varInput?.value as string | undefined)) ??
    null

  return (
    <div className={cn('gap-1', !(isShowJSONEditor && isConstant) && 'flex')}>
      {showTypeSwitch && (
        <FormInputTypeSwitch
          readonly={readOnly}
          value={varInput?.type || VarKindType.constant}
          onChange={handleTypeChange}
        />
      )}
      {isString && (
        <MixedVariableTextInput
          readOnly={readOnly}
          value={(varInput?.value as string) || ''}
          onChange={handleValueChange}
          nodesOutputVars={availableVars}
          availableNodes={availableNodesWithParent}
          showManageInputField={showManageInputField}
          onManageInputField={onManageInputField}
          disableVariableInsertion={disableVariableInsertion}
        />
      )}
      {isNumber && isConstant && (
        <NumberField
          step="any"
          min={staticSchema ? schema.min : undefined}
          max={staticSchema ? schema.max : undefined}
          className="min-w-0 grow"
          value={varInput?.value == null || varInput.value === '' ? null : Number(varInput.value)}
          readOnly={readOnly}
          onValueChange={(value) => handleValueChange(value)}
        >
          <NumberFieldGroup>
            <NumberFieldInput
              aria-labelledby={labelId}
              placeholder={placeholder?.[language] || placeholder?.en_US}
            />
          </NumberFieldGroup>
        </NumberField>
      )}
      {isDate && isConstant && (
        <div className="min-w-0 grow">
          <ToolDatePicker
            aria-labelledby={labelId}
            value={varInput?.value}
            onChange={handleValueChange}
            readOnly={readOnly}
            placeholder={placeholder?.[language] || placeholder?.en_US}
          />
        </div>
      )}
      {isDateRange && varInput?.type !== VarKindType.variable && (
        <div className="min-w-0 grow">
          <ToolDateRangePicker
            label={schema.label?.[language] || schema.label?.en_US || variable}
            value={varInput?.value}
            onChange={handleValueChange}
            readOnly={readOnly}
          />
        </div>
      )}
      {isCheckbox && isConstant && (
        <CheckboxList
          name={variable}
          title={schema.label?.[language] || schema.label?.en_US || variable}
          value={checkboxListValue}
          onChange={handleCheckboxListChange}
          options={checkboxListOptions}
          disabled={readOnly}
          maxHeight="200px"
        />
      )}
      {isBoolean && isConstant && (
        <FormInputBoolean
          readOnly={readOnly}
          value={varInput?.value as boolean}
          onChange={handleValueChange}
        />
      )}
      {isSelect && isConstant && !isMultipleSelect && (
        <Select
          value={selectedStaticOption?.value ?? null}
          disabled={readOnly}
          onValueChange={(value) => value && handleValueChange(value)}
        >
          <SelectTrigger className="min-w-0 grow">
            <SelectValue>
              {selectedStaticOption?.name ?? placeholder?.[language] ?? placeholder?.en_US ?? ''}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            {staticSelectItems.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                {item.icon && <img src={item.icon} alt="" className="me-2 size-4 shrink-0" />}
                <SelectItemText>{item.name}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {isSelect && isConstant && isMultipleSelect && (
        <MultiSelectField
          disabled={readOnly}
          value={(varInput?.value as string[] | undefined) || []}
          items={staticSelectItems}
          onChange={handleValueChange}
          placeholder={placeholder?.[language] || placeholder?.en_US}
          selectedLabel={selectedLabels}
        />
      )}
      {isDynamicSelect && !isMultipleSelect && (
        <Select
          value={selectedDynamicOption?.value ?? null}
          disabled={readOnly || isLoadingOptions}
          onValueChange={(value) => value && handleValueChange(value)}
        >
          <SelectTrigger className="min-w-0 grow">
            <SelectValue>
              {selectedDynamicOption?.name ??
                (isLoadingOptions
                  ? 'Loading...'
                  : (placeholder?.[language] ?? placeholder?.en_US ?? ''))}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            {dynamicSelectItems.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                {item.icon && <img src={item.icon} alt="" className="me-2 size-4 shrink-0" />}
                <SelectItemText>{item.name}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {isDynamicSelect && isMultipleSelect && (
        <MultiSelectField
          disabled={readOnly || isLoadingOptions}
          isLoading={isLoadingOptions}
          value={(varInput?.value as string[] | undefined) || []}
          items={dynamicSelectItems}
          onChange={handleValueChange}
          placeholder={placeholder?.[language] || placeholder?.en_US}
          selectedLabel={selectedLabels}
        />
      )}
      {isShowJSONEditor && isConstant && (
        <JsonEditorField
          readOnly={readOnly}
          value={(varInput?.value as string) || ''}
          onChange={handleValueChange}
          placeholder={
            <div className="whitespace-pre">{placeholder?.[language] || placeholder?.en_US}</div>
          }
        />
      )}
      {isAppSelector && (
        <AppSelector
          disabled={readOnly}
          value={varInput?.value}
          onSelect={handleAppOrModelSelect}
        />
      )}
      {isModelSelector && isConstant && (
        <ModelParameterModal
          popupClassName="w-[387px]!"
          isAdvancedMode
          isInWorkflow
          value={varInput?.value}
          setModel={handleAppOrModelSelect}
          readonly={readOnly}
          scope={scope}
        />
      )}
      {showVariableSelector && (
        <VarReferencePicker
          className="h-8 grow"
          readonly={readOnly}
          isShowNodeName
          nodeId={nodeId}
          value={varInput?.value || []}
          onChange={(value) => handleVariableSelectorChange(value, variable)}
          filterVar={getFilterVar(formState)}
          schema={schema}
          valueTypePlaceHolder={getTargetVarType(formState)}
          currentTool={currentTool}
          currentProvider={currentProvider}
          isFilterFileVar={isBoolean}
        />
      )}
    </div>
  )
}
export default FormInputItem
