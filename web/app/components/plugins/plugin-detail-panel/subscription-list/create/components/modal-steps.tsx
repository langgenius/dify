'use client'
import type { FormSchema, SchemaFormValues } from '@/app/components/base/schema-form/types'
import type {
  TriggerLogEntity,
  TriggerSubscriptionBuilder,
} from '@/app/components/workflow/block-selector/types'
import { Form } from '@langgenius/dify-ui/form'
import { useCallback, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { SchemaFormFields } from '@/app/components/base/schema-form/schema-fields'
import { FormTypeEnum } from '@/app/components/base/schema-form/types'
import { useSchemaFormValues } from '@/app/components/base/schema-form/use-schema-form-values'
import { SupportedCreationMethods } from '@/app/components/plugins/types'
import { isPrivateOrLocalAddress } from '@/utils/urlValidation'
import LogViewer from '../../log-viewer'
import { ApiKeyStep } from '../hooks/use-common-modal-state'

export type SchemaItem = Partial<FormSchema> &
  Record<string, unknown> & {
    name: string
  }

type StatusStepProps = {
  isActive: boolean
  text: string
}

const StatusStep = ({ isActive, text }: StatusStepProps) => {
  return (
    <div
      className={`flex items-center gap-1 system-2xs-semibold-uppercase ${
        isActive ? 'text-state-accent-solid' : 'text-text-tertiary'
      }`}
    >
      {isActive && <div className="size-1 rounded-full bg-state-accent-solid"></div>}
      {text}
    </div>
  )
}

type MultiStepsProps = {
  currentStep: ApiKeyStep
}

export const MultiSteps = ({ currentStep }: MultiStepsProps) => {
  const { t } = useTranslation(['pluginTrigger'])
  return (
    <div className="mb-6 flex w-1/3 items-center gap-2">
      <StatusStep
        isActive={currentStep === ApiKeyStep.Verify}
        text={t(($) => $['modal.steps.verify'], { ns: 'pluginTrigger' })}
      />
      <div className="h-px w-3 shrink-0 bg-divider-deep"></div>
      <StatusStep
        isActive={currentStep === ApiKeyStep.Configuration}
        text={t(($) => $['modal.steps.configuration'], { ns: 'pluginTrigger' })}
      />
    </div>
  )
}

type VerifyStepContentProps = {
  formId: string
  apiKeyCredentialsSchema: SchemaItem[]
  errors: Record<string, string>
  onVerify: (credentials: SchemaFormValues) => void
}

export const VerifyStepContent = ({
  formId,
  apiKeyCredentialsSchema,
  errors,
  onVerify,
}: VerifyStepContentProps) => {
  const schemas = apiKeyCredentialsSchema as FormSchema[]
  const { values, handleValueChange } = useSchemaFormValues(schemas)

  if (!schemas.length) return null

  return (
    <div className="mb-4">
      <Form
        id={formId}
        errors={errors}
        className="space-y-4"
        onFormSubmit={() => {
          onVerify(values)
        }}
      >
        <SchemaFormFields
          schemas={schemas}
          values={values}
          onValueChange={handleValueChange}
          labelClassName="mb-2 gap-1 text-text-primary"
        />
      </Form>
    </div>
  )
}

const normalizeFormType = (type: string): FormTypeEnum => {
  if (Object.values(FormTypeEnum).includes(type as FormTypeEnum)) return type as FormTypeEnum

  const TYPE_MAP: Record<string, FormTypeEnum> = {
    string: FormTypeEnum.textInput,
    text: FormTypeEnum.textInput,
    password: FormTypeEnum.secretInput,
    secret: FormTypeEnum.secretInput,
    number: FormTypeEnum.textNumber,
    integer: FormTypeEnum.textNumber,
    boolean: FormTypeEnum.boolean,
  }

  return TYPE_MAP[type] || FormTypeEnum.textInput
}

type ConfigurationStepContentProps = {
  formId: string
  createType: SupportedCreationMethods
  subscriptionBuilder?: TriggerSubscriptionBuilder
  autoCommonParametersSchema: SchemaItem[]
  manualPropertiesSchema: SchemaItem[]
  onManualPropertiesChange: (properties: SchemaFormValues) => void
  onCreate: (values: { subscriptionName: string; parameters?: SchemaFormValues }) => void
  logs: TriggerLogEntity[]
  pluginId: string
  pluginName: string
  provider: string
}

export const ConfigurationStepContent = ({
  formId,
  createType,
  subscriptionBuilder,
  autoCommonParametersSchema,
  manualPropertiesSchema,
  onManualPropertiesChange,
  onCreate,
  logs,
  pluginId,
  pluginName,
  provider,
}: ConfigurationStepContentProps) => {
  const { t } = useTranslation(['pluginTrigger'])
  const isManualType = createType === SupportedCreationMethods.MANUAL
  const endpoint = subscriptionBuilder?.endpoint || ''

  const subscriptionSchemas = useMemo<FormSchema[]>(
    () => [
      {
        name: 'subscription_name',
        label: t(($) => $['modal.form.subscriptionName.label'], { ns: 'pluginTrigger' }),
        placeholder: t(($) => $['modal.form.subscriptionName.placeholder'], {
          ns: 'pluginTrigger',
        }),
        type: FormTypeEnum.textInput,
        required: true,
      },
      {
        name: 'callback_url',
        label: t(($) => $['modal.form.callbackUrl.label'], { ns: 'pluginTrigger' }),
        placeholder: t(($) => $['modal.form.callbackUrl.placeholder'], { ns: 'pluginTrigger' }),
        type: FormTypeEnum.textInput,
        required: false,
        default: endpoint,
        disabled: true,
        tooltip: t(($) => $['modal.form.callbackUrl.tooltip'], { ns: 'pluginTrigger' }),
        showCopy: true,
      },
    ],
    [endpoint, t],
  )

  const autoParametersSchemas = useMemo<FormSchema[]>(
    () =>
      autoCommonParametersSchema.map((schema) => {
        const normalizedType = normalizeFormType(schema.type || FormTypeEnum.textInput)
        return {
          ...schema,
          tooltip: schema.description,
          type: normalizedType,
          dynamicSelectParams:
            normalizedType === FormTypeEnum.dynamicSelect
              ? {
                  plugin_id: pluginId,
                  provider,
                  action: 'provider',
                  parameter: schema.name,
                  credential_id: subscriptionBuilder?.id || '',
                }
              : undefined,
          fieldClassName:
            normalizedType === FormTypeEnum.boolean
              ? 'flex items-center justify-between'
              : undefined,
          labelClassName: normalizedType === FormTypeEnum.boolean ? 'mb-0' : undefined,
        }
      }) as FormSchema[],
    [autoCommonParametersSchema, pluginId, provider, subscriptionBuilder?.id],
  )

  const manualSchemas = useMemo<FormSchema[]>(
    () =>
      manualPropertiesSchema.map((schema) => ({
        ...schema,
        tooltip: schema.description,
      })) as FormSchema[],
    [manualPropertiesSchema],
  )

  const { values: subscriptionValues, handleValueChange: handleSubscriptionChange } =
    useSchemaFormValues(subscriptionSchemas)
  const { values: autoParameterValues, handleValueChange: handleAutoParameterChange } =
    useSchemaFormValues(autoParametersSchemas)
  const { values: manualValues, handleValueChange: setManualField } =
    useSchemaFormValues(manualSchemas)

  const handleManualChange = useCallback(
    (name: string, value: unknown) => {
      setManualField(name, value)
      onManualPropertiesChange({ ...manualValues, [name]: value })
    },
    [manualValues, onManualPropertiesChange, setManualField],
  )

  const callbackUrlWarning =
    endpoint && isPrivateOrLocalAddress(endpoint)
      ? t(($) => $['modal.form.callbackUrl.privateAddressWarning'], { ns: 'pluginTrigger' })
      : undefined

  return (
    <Form
      id={formId}
      className="max-h-[70vh]"
      onFormSubmit={() => {
        onCreate({
          subscriptionName: (subscriptionValues.subscription_name as string) || '',
          parameters:
            !isManualType && autoParametersSchemas.length > 0 ? autoParameterValues : undefined,
        })
      }}
    >
      <div className="mb-4 space-y-4">
        <SchemaFormFields
          schemas={subscriptionSchemas}
          values={{ ...subscriptionValues, callback_url: endpoint }}
          onValueChange={handleSubscriptionChange}
          labelClassName="mb-2 gap-1 text-text-primary"
          fieldWarnings={callbackUrlWarning ? { callback_url: callbackUrlWarning } : undefined}
        />
      </div>

      {!isManualType && autoParametersSchemas.length > 0 && (
        <div className="space-y-4">
          <SchemaFormFields
            schemas={autoParametersSchemas}
            values={autoParameterValues}
            onValueChange={handleAutoParameterChange}
            labelClassName="mb-2 gap-1 text-text-primary"
          />
        </div>
      )}

      {isManualType && (
        <>
          {manualSchemas.length > 0 && (
            <div className="mb-6 space-y-4">
              <SchemaFormFields
                schemas={manualSchemas}
                values={manualValues}
                onValueChange={handleManualChange}
                labelClassName="mb-2 gap-1 text-text-primary"
              />
            </div>
          )}
          <div className="mb-6">
            <div className="mb-3 flex items-center gap-2">
              <div className="system-xs-medium-uppercase text-text-tertiary">
                {t(($) => $['modal.manual.logs.title'], { ns: 'pluginTrigger' })}
              </div>
              <div className="h-px flex-1 bg-linear-to-r from-divider-regular to-transparent" />
            </div>

            <div className="mb-1 flex items-center justify-center gap-1 rounded-lg bg-background-section p-3">
              <div className="size-3.5">
                <span aria-hidden="true" className="i-ri-loader-2-line size-full animate-spin" />
              </div>
              <div className="system-xs-regular text-text-tertiary">
                {t(($) => $['modal.manual.logs.loading'], { ns: 'pluginTrigger', pluginName })}
              </div>
            </div>
            <LogViewer logs={logs} />
          </div>
        </>
      )}
    </Form>
  )
}
