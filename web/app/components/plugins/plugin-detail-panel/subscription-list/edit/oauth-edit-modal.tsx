'use client'
import type { FormSchema } from '@/app/components/base/schema-form/types'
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
import { useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { SchemaFormFields } from '@/app/components/base/schema-form/schema-fields'
import { FormTypeEnum } from '@/app/components/base/schema-form/types'
import { useSchemaFormValues } from '@/app/components/base/schema-form/use-schema-form-values'
import { ReadmeEntrance } from '@/app/components/plugins/readme-panel/entrance'
import { toast } from '@/app/notifications'
import { updateTriggerSubscriptionMutationOptions } from '@/service/trigger-queries'
import { getErrorMessage } from '@/utils/error-message'
import { usePluginStore } from '../../store'
import { useSubscriptionList } from '../use-subscription-list'

type Props = {
  open?: boolean
  onClose: () => void
  subscription: TriggerSubscription
  pluginDetail?: PluginDetail
}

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

export const OAuthEditModal = ({ open = true, onClose, subscription, pluginDetail }: Props) => {
  return (
    <Dialog
      open={open}
      disablePointerDismissal
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose()
      }}
    >
      <DialogContent backdropProps={{ forceRender: true }}>
        <OAuthEditModalContent
          onClose={onClose}
          subscription={subscription}
          pluginDetail={pluginDetail}
        />
      </DialogContent>
    </Dialog>
  )
}

function OAuthEditModalContent({ onClose, subscription, pluginDetail }: Omit<Props, 'open'>) {
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const formId = useId()
  const detail = usePluginStore((state) => state.detail)
  const { refetch } = useSubscriptionList()

  const { mutate: updateSubscription, isPending: isUpdating } = useMutation({
    ...updateTriggerSubscriptionMutationOptions(),
    meta: { errorToast: false },
  })

  const parametersSchema = useMemo<ParametersSchema[]>(
    () => detail?.declaration?.trigger?.subscription_constructor?.parameters || [],
    [detail?.declaration?.trigger?.subscription_constructor?.parameters],
  )

  const formSchemas: FormSchema[] = useMemo(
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
      ...parametersSchema.map((schema: ParametersSchema) => {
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
                }
              : undefined,
          fieldClassName:
            schema.type === FormTypeEnum.boolean ? 'flex items-center justify-between' : undefined,
          labelClassName: schema.type === FormTypeEnum.boolean ? 'mb-0' : undefined,
        }
      }),
    ],
    [
      t,
      subscription.name,
      subscription.endpoint,
      subscription.parameters,
      subscription.id,
      parametersSchema,
      detail?.plugin_id,
      detail?.provider,
    ],
  )

  const { values, handleValueChange, getSubmitValues } = useSchemaFormValues(formSchemas)

  const handleConfirm = () => {
    const submitted = getSubmitValues({ maskPristineSecrets: true })
    const name = submitted.subscription_name as string

    // Extract parameters (exclude subscription_name and callback_url)
    const newParameters = { ...submitted }
    delete newParameters.subscription_name
    delete newParameters.callback_url

    // Only send parameters if changed
    const hasChanged = !isEqual(newParameters, subscription.parameters || {})
    const parameters = hasChanged ? newParameters : undefined

    updateSubscription(
      {
        subscriptionId: subscription.id,
        name,
        parameters,
      },
      {
        onSuccess: () => {
          refetch?.()
          onClose()
        },
        onError: (error: unknown) => {
          toast.error(
            getErrorMessage(error) ??
              t(($) => $['subscription.list.item.actions.edit.error'], { ns: 'pluginTrigger' }),
          )
        },
      },
    )
  }

  const title = t(($) => $['subscription.list.item.actions.edit.title'], { ns: 'pluginTrigger' })
  const confirmButtonText = isUpdating
    ? t(($) => $['operation.saving'], { ns: 'common' })
    : t(($) => $['operation.save'], { ns: 'common' })

  return (
    <>
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </DialogHeader>
      <DialogBody>
        {pluginDetail && <ReadmeEntrance pluginDetail={pluginDetail} presentation="dialog" />}
        <Form id={formId} className="space-y-4" onFormSubmit={handleConfirm}>
          <SchemaFormFields
            schemas={formSchemas}
            values={values}
            onValueChange={handleValueChange}
            labelClassName="mb-2 gap-1 text-text-primary"
          />
        </Form>
      </DialogBody>
      <DialogFooter>
        <Button onClick={onClose} disabled={isUpdating}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        <Button type="submit" form={formId} variant="primary" disabled={isUpdating}>
          {confirmButtonText}
        </Button>
      </DialogFooter>
    </>
  )
}
