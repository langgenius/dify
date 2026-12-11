'use client'
import type { TFunction } from 'i18next'
import type { ChangeEvent } from 'react'
import type { Item as SelectOptionItem } from './type-select'
import type { ConfigModalValidationError } from './utils'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { InputVar, UploadFileSetting } from '@/app/components/workflow/types'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldError } from '@langgenius/dify-ui/field'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Input } from '@langgenius/dify-ui/input'
import { NumberField, NumberFieldGroup, NumberFieldInput } from '@langgenius/dify-ui/number-field'
import {
  Select,
  SelectIcon,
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
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useQuery } from '@tanstack/react-query'
import { memo, useId } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import FileUploaderInAttachmentWrapper from '@/app/components/base/file-uploader/file-uploader-in-attachment'
import { TextLink } from '@/app/components/base/text-link'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import FileUploadSetting from '@/app/components/workflow/nodes/_base/components/file-upload-setting'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { InputVarType, SupportUploadFileTypes } from '@/app/components/workflow/types'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import { TransferMethod } from '@/types/app'
import ConfigSelect from '../config-select'
import ConfigString from '../config-string'
import { jsonConfigPlaceHolder } from './config'
import ConfigField from './field'
import TypeSelector from './type-select'
import { CHECKBOX_DEFAULT_FALSE_VALUE, CHECKBOX_DEFAULT_TRUE_VALUE, TEXT_MAX_LENGTH } from './utils'

const EMPTY_SELECT_VALUE = '__empty__' as const

type ConfigModalFormFieldsProps = {
  checkboxDefaultSelectValue: string
  isStringInput: boolean
  jsonSchemaStr: string
  maxLength?: number
  modelId: string
  onFilePayloadChange: (payload: UploadFileSetting) => void
  onJSONSchemaChange: (value: string) => void
  onPayloadChange: (key: string) => (value: unknown) => void
  onTypeChange: (item: SelectOptionItem) => void
  onVarKeyBlur: (event: ChangeEvent<HTMLInputElement>) => void
  onVarNameChange: (event: ChangeEvent<HTMLInputElement>) => void
  options?: string[]
  selectOptions: SelectOptionItem[]
  showHiddenField?: boolean
  tempPayload: InputVar
  validationError?: ConfigModalValidationError
  t: TFunction<['appDebug']>
}

const ConfigModalFormFields = ({
  checkboxDefaultSelectValue,
  isStringInput,
  jsonSchemaStr,
  maxLength,
  modelId,
  onFilePayloadChange,
  onJSONSchemaChange,
  onPayloadChange,
  onTypeChange,
  onVarKeyBlur,
  onVarNameChange,
  options,
  selectOptions,
  showHiddenField = true,
  tempPayload,
  validationError,
  t,
}: ConfigModalFormFieldsProps) => {
  const hiddenLabelId = useId()

  const fileInputTypes: readonly InputVarType[] = [InputVarType.singleFile, InputVarType.multiFiles]

  const { type, label, variable } = tempPayload
  const numberDefault =
    typeof tempPayload.default === 'number' ||
    (typeof tempPayload.default === 'string' && tempPayload.default.trim() !== '')
      ? Number(tempPayload.default)
      : Number.NaN
  const isFileInput = fileInputTypes.includes(type)
  const { data: fileUploadConfig } = useQuery(
    consoleQuery.files.upload.get.queryOptions({ enabled: isFileInput }),
  )
  const { t: tCommon } = useTranslation(['common'])
  const docLink = useDocLink()
  const fieldId = useId()
  const errorId = `${fieldId}-error`
  const getError = (field: ConfigModalValidationError['field']) =>
    validationError?.field === field ? validationError.message : undefined
  const getErrorProps = (field: ConfigModalValidationError['field']) => ({
    'aria-invalid': !!getError(field) || undefined,
    'aria-describedby': getError(field) ? errorId : undefined,
  })

  return (
    <div className="space-y-2">
      <div>
        <TypeSelector
          label={t(($) => $['variableConfig.fieldType'], { ns: 'appDebug' })}
          value={type}
          items={selectOptions}
          onSelect={onTypeChange}
        />
      </div>

      <Field name="variable" invalid={!!getError('variable')}>
        <label
          htmlFor={`${fieldId}-variable`}
          className="block system-sm-semibold leading-8! text-text-secondary"
        >
          {t(($) => $['variableConfig.varName'], { ns: 'appDebug' })}
        </label>
        <Input
          id={`${fieldId}-variable`}
          value={variable}
          onChange={onVarNameChange}
          onBlur={onVarKeyBlur}
          placeholder={t(($) => $['variableConfig.inputPlaceholder'], { ns: 'appDebug' })}
        />
        <FieldError match={!!getError('variable')}>{getError('variable')}</FieldError>
      </Field>
      <Field name="label" invalid={!!getError('label')}>
        <label
          htmlFor={`${fieldId}-label`}
          className="block system-sm-semibold leading-8! text-text-secondary"
        >
          {t(($) => $['variableConfig.labelName'], { ns: 'appDebug' })}
        </label>
        <Input
          id={`${fieldId}-label`}
          value={label as string}
          onValueChange={(value) => onPayloadChange('label')(value)}
          placeholder={t(($) => $['variableConfig.inputPlaceholder'], { ns: 'appDebug' })}
        />
        <FieldError match={!!getError('label')}>{getError('label')}</FieldError>
      </Field>

      {isStringInput && (
        <ConfigField
          htmlFor={`${fieldId}-max-length`}
          title={t(($) => $['variableConfig.maxLength'], { ns: 'appDebug' })}
        >
          <ConfigString
            id={`${fieldId}-max-length`}
            maxLength={type === InputVarType.textInput ? TEXT_MAX_LENGTH : Infinity}
            modelId={modelId}
            value={maxLength}
            onChange={onPayloadChange('max_length')}
          />
        </ConfigField>
      )}

      {type === InputVarType.textInput && (
        <ConfigField
          htmlFor={`${fieldId}-default`}
          title={t(($) => $['variableConfig.defaultValue'], { ns: 'appDebug' })}
        >
          <Input
            id={`${fieldId}-default`}
            name="default"
            value={typeof tempPayload.default === 'string' ? tempPayload.default : ''}
            onValueChange={(value) => onPayloadChange('default')(value || undefined)}
            placeholder={t(($) => $['variableConfig.inputPlaceholder'], { ns: 'appDebug' })}
          />
        </ConfigField>
      )}

      {type === InputVarType.paragraph && (
        <ConfigField
          htmlFor={`${fieldId}-default`}
          title={t(($) => $['variableConfig.defaultValue'], { ns: 'appDebug' })}
        >
          <Textarea
            id={`${fieldId}-default`}
            value={
              typeof tempPayload.default === 'string' ||
              typeof tempPayload.default === 'number' ||
              typeof tempPayload.default === 'boolean'
                ? String(tempPayload.default)
                : ''
            }
            onValueChange={(value) => onPayloadChange('default')(value || undefined)}
            placeholder={t(($) => $['variableConfig.inputPlaceholder'], { ns: 'appDebug' })}
          />
        </ConfigField>
      )}

      {type === InputVarType.number && (
        <ConfigField
          htmlFor={`${fieldId}-default`}
          title={t(($) => $['variableConfig.defaultValue'], { ns: 'appDebug' })}
        >
          <NumberField
            id={`${fieldId}-default`}
            name="default"
            value={Number.isFinite(numberDefault) ? numberDefault : null}
            format={{ maximumSignificantDigits: 21, useGrouping: false }}
            onValueChange={(value) => onPayloadChange('default')(value ?? undefined)}
          >
            <NumberFieldGroup>
              <NumberFieldInput
                inputMode="decimal"
                placeholder={t(($) => $['variableConfig.inputPlaceholder'], { ns: 'appDebug' })}
              />
            </NumberFieldGroup>
          </NumberField>
        </ConfigField>
      )}

      {type === InputVarType.checkbox && (
        <div>
          <Select
            value={checkboxDefaultSelectValue}
            onValueChange={(value) =>
              onPayloadChange('default')(value === CHECKBOX_DEFAULT_TRUE_VALUE)
            }
          >
            <SelectLabel className="block w-full py-0 system-sm-semibold leading-8! text-text-secondary">
              {t(($) => $['variableConfig.defaultValue'], { ns: 'appDebug' })}
            </SelectLabel>
            <SelectTrigger size="large">
              <SelectValue
                placeholder={t(($) => $['variableConfig.selectDefaultValue'], { ns: 'appDebug' })}
              />
              <SelectIcon />
            </SelectTrigger>
            <SelectPortal>
              <SelectPositioner>
                <SelectPopup>
                  <SelectList className="max-h-35 overflow-y-auto">
                    <SelectItem value={CHECKBOX_DEFAULT_TRUE_VALUE}>
                      <SelectItemText>
                        {t(($) => $['variableConfig.startChecked'], { ns: 'appDebug' })}
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                    <SelectItem value={CHECKBOX_DEFAULT_FALSE_VALUE}>
                      <SelectItemText>
                        {t(($) => $['variableConfig.noDefaultSelected'], { ns: 'appDebug' })}
                      </SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  </SelectList>
                </SelectPopup>
              </SelectPositioner>
            </SelectPortal>
          </Select>
        </div>
      )}

      {type === InputVarType.select && (
        <>
          <ConfigField
            title={t(($) => $['variableConfig.options'], { ns: 'appDebug' })}
            errorMessage={getError('options')}
            errorId={errorId}
          >
            <ConfigSelect
              options={options || []}
              onChange={onPayloadChange('options')}
              errorMessage={getError('options')}
              errorId={errorId}
            />
          </ConfigField>
          {options && options.length > 0 && (
            <div>
              <Select<string>
                key={`default-select-${options.join('-')}`}
                value={
                  typeof tempPayload.default === 'string' ? tempPayload.default : EMPTY_SELECT_VALUE
                }
                onValueChange={(value) => {
                  if (value == null) return
                  onPayloadChange('default')(value === EMPTY_SELECT_VALUE ? undefined : value)
                }}
              >
                <SelectLabel className="block w-full py-0 system-sm-semibold leading-8! text-text-secondary">
                  {t(($) => $['variableConfig.defaultValue'], { ns: 'appDebug' })}
                </SelectLabel>
                <SelectTrigger size="large">
                  <SelectValue
                    placeholder={t(($) => $['variableConfig.selectDefaultValue'], {
                      ns: 'appDebug',
                    })}
                  />
                  <SelectIcon />
                </SelectTrigger>
                <SelectPortal>
                  <SelectPositioner>
                    <SelectPopup>
                      <SelectList className="max-h-35 overflow-y-auto">
                        <SelectItem value={EMPTY_SELECT_VALUE}>
                          <SelectItemText>
                            {t(($) => $['variableConfig.noDefaultValue'], { ns: 'appDebug' })}
                          </SelectItemText>
                          <SelectItemIndicator />
                        </SelectItem>
                        {options
                          .filter((option) => option.trim() !== '')
                          .map((option) => (
                            <SelectItem key={option} value={option}>
                              <SelectItemText>{option}</SelectItemText>
                              <SelectItemIndicator />
                            </SelectItem>
                          ))}
                      </SelectList>
                    </SelectPopup>
                  </SelectPositioner>
                </SelectPortal>
              </Select>
            </div>
          )}
        </>
      )}

      {isFileInput && (
        <>
          <FileUploadSetting
            payload={tempPayload as UploadFileSetting}
            onChange={onFilePayloadChange}
            isMultiple={type === InputVarType.multiFiles}
            validationError={
              validationError &&
              (validationError.field === 'allowed_file_types' ||
                validationError.field === 'allowed_file_extensions')
                ? { field: validationError.field, message: validationError.message }
                : undefined
            }
          />
          <ConfigField title={t(($) => $['variableConfig.defaultValue'], { ns: 'appDebug' })}>
            <FileUploaderInAttachmentWrapper
              value={
                (type === InputVarType.singleFile
                  ? tempPayload.default
                    ? [tempPayload.default]
                    : []
                  : tempPayload.default || []) as unknown as FileEntity[]
              }
              onChange={(files) => {
                if (type === InputVarType.singleFile)
                  onPayloadChange('default')(files?.[0] || undefined)
                else onPayloadChange('default')(files || undefined)
              }}
              fileConfig={{
                allowed_file_types: tempPayload.allowed_file_types || [
                  SupportUploadFileTypes.document,
                ],
                allowed_file_extensions: tempPayload.allowed_file_extensions || [],
                allowed_file_upload_methods: tempPayload.allowed_file_upload_methods || [
                  TransferMethod.remote_url,
                ],
                fileUploadConfig,
                number_limits: type === InputVarType.singleFile ? 1 : tempPayload.max_length || 5,
              }}
            />
          </ConfigField>
        </>
      )}

      {type === InputVarType.jsonObject && (
        <ConfigField
          title={t(($) => $['variableConfig.jsonSchema'], { ns: 'appDebug' })}
          titleId={`${fieldId}-json-schema`}
          isOptional
          errorMessage={getError('json_schema')}
          errorId={errorId}
        >
          <div
            role="group"
            tabIndex={-1}
            aria-labelledby={`${fieldId}-json-schema`}
            {...getErrorProps('json_schema')}
            className="rounded-[10px] focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          >
            <CodeEditor
              language={CodeLanguage.json}
              value={jsonSchemaStr}
              onChange={onJSONSchemaChange}
              noWrapper
              className="h-20 overflow-y-auto rounded-[10px] bg-components-input-bg-normal p-1"
              placeholder={<div className="whitespace-pre">{jsonConfigPlaceHolder}</div>}
            />
          </div>
        </ConfigField>
      )}

      <label className="mt-5! flex h-6 cursor-pointer items-center space-x-2 has-data-disabled:cursor-not-allowed">
        <Checkbox
          checked={tempPayload.required}
          disabled={!isFileInput && tempPayload.hide}
          onCheckedChange={(checked) => onPayloadChange('required')(checked)}
        />
        <span className="system-sm-semibold text-text-secondary">
          {t(($) => $['variableConfig.required'], { ns: 'appDebug' })}
        </span>
      </label>

      {showHiddenField && !isFileInput && (
        <div className="mt-5! flex h-6 items-center gap-2">
          <label className="flex cursor-pointer items-center gap-2 has-data-disabled:cursor-not-allowed">
            <Checkbox
              checked={tempPayload.hide}
              disabled={tempPayload.required}
              onCheckedChange={(checked) => onPayloadChange('hide')(checked)}
            />
            <span id={hiddenLabelId} className="system-sm-semibold text-text-secondary">
              {t(($) => $['variableConfig.hidden'], { ns: 'appDebug' })}
            </span>
          </label>
          <div className="flex items-center gap-1">
            <Infotip>
              <InfotipTrigger aria-labelledby={hiddenLabelId} />
              <InfotipContent aria-labelledby={hiddenLabelId}>
                <Trans
                  i18nKey={($) => $['variableConfig.hiddenDescription']}
                  ns="appDebug"
                  components={{
                    docLink: (
                      <TextLink
                        href={docLink('/use-dify/nodes/user-input#hide-and-pre-fill-input-fields')}
                        target="_blank"
                      >
                        {tCommon(($) => $['operation.learnMore'], { ns: 'common' })}
                      </TextLink>
                    ),
                  }}
                />
              </InfotipContent>
            </Infotip>
          </div>
        </div>
      )}
    </div>
  )
}

export default memo(ConfigModalFormFields)
