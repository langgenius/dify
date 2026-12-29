import type { SelectProps } from '@langgenius/dify-ui/select'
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
import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CheckboxList } from '@/app/components/base/checkbox-list'
import { useLanguage } from '@/app/components/header/account-setting/model-provider-page/hooks'
import { AppSelector } from '@/app/components/plugins/plugin-detail-panel/app-selector'
import ModelParameterModal from '@/app/components/plugins/plugin-detail-panel/model-selector'
import { isToolSettingShowOnSatisfied } from '@/app/components/plugins/plugin-detail-panel/tool-selector/utils/show-on'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { ToolDatePicker } from '@/app/components/tools/parameters/tool-date-picker'
import { ToolDateRangePicker } from '@/app/components/tools/parameters/tool-date-range-picker'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import MixedVariableTextInput from '@/app/components/workflow/nodes/tool/components/mixed-variable-text-input'
import { VarType } from '@/app/components/workflow/types'
import { toolDynamicOptionsQueryOptions } from '@/service/plugin-list-queries'
import { triggerPluginDynamicOptionsQueryOptions } from '@/service/trigger-queries'
import { VarKindType } from '../types'
import FormInputBoolean from './form-input-boolean'
import FormInputDynamicTreeSelect from './form-input-dynamic-tree-select'
import {
  filterVisibleOptions,
  getCheckboxListOptions,
  getCheckboxListValue,
  getFilterVar,
  getFormInputState,
  getSelectedLabels,
  getTargetVarType,
  getVarKindType,
  mapSelectItems,
  normalizeVariableSelectorValue,
  serializeResourceVarInputsForDynamicOptions,
} from './form-input-item.helpers'
import { DynamicOptionsError, JsonEditorField, MultiSelectField } from './form-input-item.sections'
import FormInputTypeSwitch from './form-input-type-switch'
import VarReferencePicker from './variable/var-reference-picker'

type Props = {
  readOnly: boolean
  labelId?: string
  nodeId: string
  schema: FormInputSchema
  value: ResourceVarInputs
  dynamicOptionInputs?: ResourceVarInputs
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

const normalizeDynamicTreeSelectValue = (rawValue: unknown): string[] => {
  if (Array.isArray(rawValue)) return rawValue.filter((item) => typeof item === 'string')

  if (typeof rawValue === 'string' && rawValue) return [rawValue]

  return []
}

const filterVisibleTreeOptions = (
  options: FormOption[],
  values: ResourceVarInputs,
): FormOption[] => {
  return options.reduce<FormOption[]>((acc, option) => {
    if (!isToolSettingShowOnSatisfied(option.show_on, values)) return acc

    const children = option.children?.length
      ? filterVisibleTreeOptions(option.children, values)
      : undefined
    acc.push({ ...option, children })
    return acc
  }, [])
}

const FormInputItem = ({
  readOnly,
  labelId,
  nodeId,
  schema,
  value,
  dynamicOptionInputs = value,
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
  const { t } = useTranslation(['common'])
  const [optionsOpen, setOptionsOpen] = useState(false)
  const flatActionsRef: SelectProps<string>['actionsRef'] = useRef(null)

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
    isDynamicTreeSelect,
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

  const isToolSelect =
    providerType === PluginCategoryEnum.tool && (isDynamicSelect || isDynamicTreeSelect)
  const lazy = isToolSelect && schema.dynamic_select_lazy_load === true
  const toolQuery = useQuery(
    toolDynamicOptionsQueryOptions(
      isToolSelect && isConstant && !staticSchema && currentProvider && currentTool
        ? {
            plugin_id: currentProvider.plugin_id || '',
            provider: currentProvider.name || '',
            action: currentTool.name || '',
            parameter: variable,
            credential_id: currentProvider.credential_id,
            parameter_values: {
              ...serializeResourceVarInputsForDynamicOptions(dynamicOptionInputs, variable),
              ...extraParams,
            },
          }
        : undefined,
      isDynamicTreeSelect,
      !lazy || optionsOpen,
    ),
  )

  const { availableVars, availableNodesWithParent } = useAvailableVarList(nodeId, {
    onlyLeafNodeVar: false,
    filterVar: (varPayload: Var) => {
      const textVariableTypes: readonly VarType[] = [VarType.string, VarType.number, VarType.secret]

      return textVariableTypes.includes(varPayload.type)
    },
  })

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
    // Trigger options still report server errors through the query cache.
    meta: undefined,
  })

  const isTrigger = providerType === PluginCategoryEnum.trigger
  const dynamicOptions = isTrigger ? triggerDynamicOptions?.options : toolQuery.data
  const isLoadingOptions = isTrigger ? isTriggerOptionsLoading : toolQuery.isLoading
  const handleOptionsOpenChange = (open: boolean) => {
    if (lazy) setOptionsOpen(open)
    else if (open && toolQuery.isError && toolQuery.isEnabled && !toolQuery.isFetching)
      void toolQuery.refetch()
  }
  const lockDynamicSelectWhileLoading = isLoadingOptions && !lazy
  const flatLookupFailed = isToolSelect && isDynamicSelect && isConstant && toolQuery.isError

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
    () => filterVisibleOptions(dynamicOptions || options || [], dynamicOptionInputs),
    [dynamicOptions, options, dynamicOptionInputs],
  )
  const visibleDynamicTreeOptions = useMemo(
    () => filterVisibleTreeOptions(toolQuery.data || options || [], dynamicOptionInputs),
    [toolQuery.data, options, dynamicOptionInputs],
  )
  const staticSelectItems = useMemo(
    () => mapSelectItems(visibleSelectOptions, language),
    [language, visibleSelectOptions],
  )
  const dynamicSelectItems = useMemo(
    () => mapSelectItems(visibleDynamicOptions, language),
    [language, visibleDynamicOptions],
  )
  const closeEmptySelect = flatLookupFailed && !toolQuery.isFetching && !dynamicSelectItems.length
  // An empty popup would keep keyboard users from reaching the inline retry.
  useEffect(() => {
    if (closeEmptySelect) flatActionsRef.current?.close()
  }, [closeEmptySelect])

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
    <div
      className={cn(
        'gap-1',
        !(isShowJSONEditor && isConstant) && 'flex',
        flatLookupFailed && 'flex-wrap',
      )}
      tabIndex={isToolSelect && isDynamicSelect ? -1 : undefined}
    >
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
      {isDynamicSelect && isConstant && !isMultipleSelect && (
        <Select
          actionsRef={flatActionsRef}
          value={selectedDynamicOption?.value ?? null}
          disabled={readOnly || lockDynamicSelectWhileLoading}
          onValueChange={(value) => value && handleValueChange(value)}
          onOpenChange={handleOptionsOpenChange}
        >
          <SelectTrigger className="min-w-0 grow">
            <SelectValue>
              {selectedDynamicOption?.name ??
                (isLoadingOptions
                  ? t(($) => $['dynamicSelect.loading'])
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
      {isDynamicSelect && isConstant && isMultipleSelect && (
        <MultiSelectField
          disabled={readOnly || lockDynamicSelectWhileLoading}
          actionsRef={flatActionsRef}
          isLoading={isLoadingOptions}
          value={(varInput?.value as string[] | undefined) || []}
          items={dynamicSelectItems}
          onChange={handleValueChange}
          onOpenChange={handleOptionsOpenChange}
          placeholder={placeholder?.[language] || placeholder?.en_US}
          selectedLabel={selectedLabels}
        />
      )}
      {flatLookupFailed && (
        <DynamicOptionsError
          error={toolQuery.error}
          isRetrying={toolQuery.isFetching}
          onRetry={readOnly ? undefined : () => void toolQuery.refetch()}
        />
      )}
      {isDynamicTreeSelect && isConstant && (
        <FormInputDynamicTreeSelect
          disabled={readOnly}
          isLoading={isLoadingOptions}
          multiple={isMultipleSelect}
          value={normalizeDynamicTreeSelectValue(varInput?.value)}
          options={visibleDynamicTreeOptions}
          labelId={labelId}
          isError={toolQuery.isError}
          onChange={(selected) =>
            handleValueChange(isMultipleSelect ? selected : (selected[0] ?? ''))
          }
          onPanelOpenChange={handleOptionsOpenChange}
          placeholder={
            placeholder?.[language] || placeholder?.en_US || t(($) => $['placeholder.select'])
          }
          language={language}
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
          currentTool={isToolSelect ? undefined : currentTool}
          currentProvider={currentProvider}
          isFilterFileVar={isBoolean}
        />
      )}
    </div>
  )
}
export default FormInputItem
