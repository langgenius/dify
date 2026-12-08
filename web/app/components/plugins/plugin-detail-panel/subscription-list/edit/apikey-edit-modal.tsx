'use client'
import type { FormSchema, SchemaFormValues } from '@/app/components/base/schema-form/types'
import type { ParametersSchema, PluginDetail } from '@/app/components/plugins/types'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Form } from '@langgenius/dify-ui/form'
import { useMutation } from '@tanstack/react-query'
import { isEqual } from 'es-toolkit/predicate'
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { SchemaFormFields } from '@/app/components/base/schema-form/schema-fields'
import { FormTypeEnum } from '@/app/components/base/schema-form/types'
import { useSchemaFormValues } from '@/app/components/base/schema-form/use-schema-form-values'
import { HIDDEN_SECRET_VALUE } from '@/app/components/base/schema-form/utils'
import { ReadmeEntrance } from '@/app/components/plugins/readme-panel/entrance'
import { toast } from '@/app/notifications'
import {
  updateTriggerSubscriptionMutationOptions,
  verifyTriggerSubscriptionMutationOptions,
} from '@/service/trigger-queries'
import { parsePluginErrorMessage } from '@/utils/error-parser'
import { usePluginStore } from '../../store'
import { useSubscriptionList } from '../use-subscription-list'

type Props = {
  open?: boolean
  onClose: () => void
  subscription: TriggerSubscription
  pluginDetail?: PluginDetail
}

const EditStep = {
  EditCredentials: 'edit_credentials',
  EditConfiguration: 'edit_configuration',
} as const

type EditStep = (typeof EditStep)[keyof typeof EditStep]

const normalizeFormType = (type: string): FormTypeEnum => {
  switch (type) {
    case 'string':
    case 'text':
      return FormTypeEnum.textInput
    case 'password':
    case 'secret':
      return FormTypeEnum.secretInput
    case 'number':
    case 'integer':
      return FormTypeEnum.textNumber
    case 'boolean':
      return FormTypeEnum.boolean
    case 'select':
      return FormTypeEnum.select
    default:
      if (Object.values(FormTypeEnum).includes(type as FormTypeEnum)) return type as FormTypeEnum
      return FormTypeEnum.textInput
  }
}

const areAllCredentialsHidden = (credentials: Record<string, unknown>): boolean => {
  return Object.values(credentials).every((value) => value === HIDDEN_SECRET_VALUE)
}

const StatusStep = ({
  isActive,
  text,
  onClick,
  clickable,
}: {
  isActive: boolean
  text: string
  onClick?: () => void
  clickable?: boolean
}) => {
  const className = `flex items-center gap-1 system-2xs-semibold-uppercase ${
    isActive ? 'text-state-accent-solid' : 'text-text-tertiary'
  } ${clickable ? 'rounded bg-transparent p-0 text-start hover:text-text-secondary focus-visible:text-text-secondary focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-solid focus-visible:outline-components-input-border-hover' : ''}`

  const content = (
    <>
      {isActive ? <div className="size-1 rounded-full bg-state-accent-solid"></div> : null}
      {text}
    </>
  )

  if (clickable) {
    return (
      <button type="button" className={className} onClick={onClick}>
        {content}
      </button>
    )
  }

  return <div className={className}>{content}</div>
}

const MultiSteps = ({
  currentStep,
  onStepClick,
}: {
  currentStep: EditStep
  onStepClick?: (step: EditStep) => void
}) => {
  const { t } = useTranslation(['pluginTrigger'])
  return (
    <div className="mb-6 flex w-1/3 items-center gap-2">
      <StatusStep
        isActive={currentStep === EditStep.EditCredentials}
        text={t(($) => $['modal.steps.verify'], { ns: 'pluginTrigger' })}
        onClick={() => onStepClick?.(EditStep.EditCredentials)}
        clickable={currentStep === EditStep.EditConfiguration}
      />
      <div className="h-px w-3 shrink-0 bg-divider-deep"></div>
      <StatusStep
        isActive={currentStep === EditStep.EditConfiguration}
        text={t(($) => $['modal.steps.configuration'], { ns: 'pluginTrigger' })}
      />
    </div>
  )
}

function CredentialsStepForm({
  formId,
  schemas,
  onSubmit,
}: {
  formId: string
  schemas: FormSchema[]
  onSubmit: (values: SchemaFormValues) => void
}) {
  const { values, handleValueChange, getSubmitValues } = useSchemaFormValues(schemas)

  return (
    <div className="mb-4">
      <Form
        id={formId}
        className="space-y-4"
        onFormSubmit={() => {
          onSubmit(getSubmitValues({ maskPristineSecrets: true }))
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

function ConfigurationStepForm({
  formId,
  basicSchemas,
  parametersSchemas,
  onSubmit,
}: {
  formId: string
  basicSchemas: FormSchema[]
  parametersSchemas: FormSchema[]
  onSubmit: (values: { basicValues: SchemaFormValues; parameterValues: SchemaFormValues }) => void
}) {
  const { values: basicValues, handleValueChange: handleBasicChange } =
    useSchemaFormValues(basicSchemas)
  const {
    values: parameterValues,
    handleValueChange: handleParameterChange,
    getSubmitValues: getParameterSubmitValues,
  } = useSchemaFormValues(parametersSchemas)

  return (
    <Form
      id={formId}
      className="max-h-[70vh] space-y-4"
      onFormSubmit={() => {
        onSubmit({
          basicValues,
          parameterValues: getParameterSubmitValues({ maskPristineSecrets: true }),
        })
      }}
    >
      <div className="space-y-4">
        <SchemaFormFields
          schemas={basicSchemas}
          values={basicValues}
          onValueChange={handleBasicChange}
          labelClassName="mb-2 gap-1 text-text-primary"
        />
      </div>
      {parametersSchemas.length > 0 && (
        <div className="space-y-4">
          <SchemaFormFields
            schemas={parametersSchemas}
            values={parameterValues}
            onValueChange={handleParameterChange}
            labelClassName="mb-2 gap-1 text-text-primary"
          />
        </div>
      )}
    </Form>
  )
}

export const ApiKeyEditModal = ({ open = true, onClose, subscription, pluginDetail }: Props) => {
  return (
    <Dialog
      open={open}
      disablePointerDismissal
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose()
      }}
    >
      <DialogContent backdropProps={{ forceRender: true }}>
        <ApiKeyEditModalContent
          onClose={onClose}
          subscription={subscription}
          pluginDetail={pluginDetail}
        />
      </DialogContent>
    </Dialog>
  )
}

function ApiKeyEditModalContent({ onClose, subscription, pluginDetail }: Omit<Props, 'open'>) {
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const formId = useId()
  const detail = usePluginStore((state) => state.detail)
  const { refetch } = useSubscriptionList()

  const [currentStep, setCurrentStep] = useState<EditStep>(EditStep.EditCredentials)
  const [verifiedCredentials, setVerifiedCredentials] = useState<Record<string, unknown> | null>(
    null,
  )

  const { mutate: updateSubscription, isPending: isUpdating } = useMutation({
    ...updateTriggerSubscriptionMutationOptions(),
    meta: { errorToast: false },
  })
  const { mutate: verifyCredentials, isPending: isVerifying } = useMutation(
    verifyTriggerSubscriptionMutationOptions(),
  )

  const parametersSchema = useMemo<ParametersSchema[]>(
    () => detail?.declaration?.trigger?.subscription_constructor?.parameters || [],
    [detail?.declaration?.trigger?.subscription_constructor?.parameters],
  )

  const apiKeyCredentialsSchema = useMemo(() => {
    const rawSchema =
      detail?.declaration?.trigger?.subscription_constructor?.credentials_schema || []
    return rawSchema.map((schema) => ({
      ...schema,
      tooltip: schema.help,
    }))
  }, [detail?.declaration?.trigger?.subscription_constructor?.credentials_schema])

  const handleVerifyCredentials = (credentials: SchemaFormValues) => {
    verifyCredentials(
      {
        provider: subscription.provider,
        subscriptionId: subscription.id,
        credentials,
      },
      {
        onSuccess: () => {
          toast.success(t(($) => $['modal.apiKey.verify.success'], { ns: 'pluginTrigger' }))
          // Only save credentials if any field was modified (not all hidden)
          setVerifiedCredentials(areAllCredentialsHidden(credentials) ? null : credentials)
          setCurrentStep(EditStep.EditConfiguration)
        },
        onError: (error: unknown) => {
          const errorMessage =
            parsePluginErrorMessage(error) ||
            t(($) => $['modal.apiKey.verify.error'], { ns: 'pluginTrigger' })
          toast.error(errorMessage)
        },
      },
    )
  }

  const handleUpdate = ({
    basicValues,
    parameterValues,
  }: {
    basicValues: SchemaFormValues
    parameterValues: SchemaFormValues
  }) => {
    const name = basicValues.subscription_name as string
    let parameters: Record<string, unknown> | undefined

    if (parametersSchema.length > 0) {
      // Only send parameters if changed
      const hasChanged = !isEqual(parameterValues, subscription.parameters || {})
      parameters = hasChanged ? parameterValues : undefined
    }

    updateSubscription(
      {
        subscriptionId: subscription.id,
        name,
        parameters,
        credentials: verifiedCredentials || undefined,
      },
      {
        onSuccess: () => {
          refetch?.()
          onClose()
        },
        onError: (error: unknown) => {
          const errorMessage =
            parsePluginErrorMessage(error) ||
            t(($) => $['subscription.list.item.actions.edit.error'], { ns: 'pluginTrigger' })
          toast.error(errorMessage)
        },
      },
    )
  }

  const basicFormSchemas: FormSchema[] = useMemo(
    () => [
      {
        name: 'subscription_name',
        label: t(($) => $['modal.form.subscriptionName.label'], { ns: 'pluginTrigger' }),
        placeholder: t(($) => $['modal.form.subscriptionName.placeholder'], {
          ns: 'pluginTrigger',
        }),
        type: FormTypeEnum.textInput,
        required: true,
        default: subscription.name,
      },
      {
        name: 'callback_url',
        label: t(($) => $['modal.form.callbackUrl.label'], { ns: 'pluginTrigger' }),
        placeholder: t(($) => $['modal.form.callbackUrl.placeholder'], { ns: 'pluginTrigger' }),
        type: FormTypeEnum.textInput,
        required: false,
        default: subscription.endpoint || '',
        disabled: true,
        tooltip: t(($) => $['modal.form.callbackUrl.tooltip'], { ns: 'pluginTrigger' }),
        showCopy: true,
      },
    ],
    [t, subscription.name, subscription.endpoint],
  )

  const credentialsFormSchemas: FormSchema[] = useMemo(() => {
    return apiKeyCredentialsSchema.map((schema) => ({
      ...schema,
      type: normalizeFormType(schema.type),
      tooltip: schema.help,
      default: subscription.credentials?.[schema.name] || schema.default,
    }))
  }, [apiKeyCredentialsSchema, subscription.credentials])

  const parametersFormSchemas: FormSchema[] = useMemo(() => {
    return parametersSchema.map((schema: ParametersSchema) => {
      const normalizedType = normalizeFormType(schema.type)
      return {
        ...schema,
        type: normalizedType,
        tooltip: schema.description,
        default: subscription.parameters?.[schema.name] || schema.default,
        dynamicSelectParams:
          normalizedType === FormTypeEnum.dynamicSelect
            ? {
                plugin_id: detail?.plugin_id || '',
                provider: detail?.provider || '',
                action: 'provider',
                parameter: schema.name,
                credential_id: subscription.id,
                credentials: verifiedCredentials || undefined,
              }
            : undefined,
        fieldClassName:
          schema.type === FormTypeEnum.boolean ? 'flex items-center justify-between' : undefined,
        labelClassName: schema.type === FormTypeEnum.boolean ? 'mb-0' : undefined,
      }
    })
  }, [
    parametersSchema,
    subscription.parameters,
    subscription.id,
    detail?.plugin_id,
    detail?.provider,
    verifiedCredentials,
  ])

  const confirmButtonText = (() => {
    if (currentStep === EditStep.EditCredentials)
      return isVerifying
        ? t(($) => $['modal.common.verifying'], { ns: 'pluginTrigger' })
        : t(($) => $['modal.common.verify'], { ns: 'pluginTrigger' })

    return isUpdating
      ? t(($) => $['operation.saving'], { ns: 'common' })
      : t(($) => $['operation.save'], { ns: 'common' })
  })()

  const handleBack = () => {
    setCurrentStep(EditStep.EditCredentials)
    setVerifiedCredentials(null)
  }

  const isDisabled = isUpdating || isVerifying
  const title = t(($) => $['subscription.list.item.actions.edit.title'], { ns: 'pluginTrigger' })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody>
        {pluginDetail && <ReadmeEntrance pluginDetail={pluginDetail} presentation="dialog" />}

        <MultiSteps currentStep={currentStep} onStepClick={handleBack} />

        {currentStep === EditStep.EditCredentials ? (
          credentialsFormSchemas.length > 0 && (
            <CredentialsStepForm
              key="credentials"
              formId={formId}
              schemas={credentialsFormSchemas}
              onSubmit={handleVerifyCredentials}
            />
          )
        ) : (
          <ConfigurationStepForm
            key="configuration"
            formId={formId}
            basicSchemas={basicFormSchemas}
            parametersSchemas={parametersFormSchemas}
            onSubmit={handleUpdate}
          />
        )}
      </DialogBody>
      <DialogFooter>
        {currentStep === EditStep.EditConfiguration && (
          <>
            <Button variant="secondary" onClick={handleBack} disabled={isDisabled}>
              {t(($) => $['modal.common.back'], { ns: 'pluginTrigger' })}
            </Button>
            <div className="mx-1 h-4 w-px bg-divider-regular"></div>
          </>
        )}
        <Button onClick={onClose} disabled={isDisabled}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        <Button type="submit" form={formId} variant="primary" disabled={isDisabled}>
          {confirmButtonText}
        </Button>
      </DialogFooter>
      {currentStep === EditStep.EditCredentials && <EncryptedBottom />}
    </>
  )
}
