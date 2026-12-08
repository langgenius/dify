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

export const ManualEditModal = ({ open = true, onClose, subscription, pluginDetail }: Props) => {
  return (
    <Dialog
      open={open}
      disablePointerDismissal
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onClose()
      }}
    >
      <DialogContent backdropProps={{ forceRender: true }}>
        <ManualEditModalContent
          onClose={onClose}
          subscription={subscription}
          pluginDetail={pluginDetail}
        />
      </DialogContent>
    </Dialog>
  )
}

function ManualEditModalContent({ onClose, subscription, pluginDetail }: Omit<Props, 'open'>) {
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const formId = useId()
  const detail = usePluginStore((state) => state.detail)
  const { refetch } = useSubscriptionList()

  const { mutate: updateSubscription, isPending: isUpdating } = useMutation({
    ...updateTriggerSubscriptionMutationOptions(),
    meta: { errorToast: false },
  })

  const propertiesSchema = useMemo<ParametersSchema[]>(
    () => detail?.declaration?.trigger?.subscription_schema || [],
    [detail?.declaration?.trigger?.subscription_schema],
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
      ...propertiesSchema.map((schema: ParametersSchema) => ({
        ...schema,
        type: normalizeFormType(schema.type),
        tooltip: schema.description,
        default: subscription.properties?.[schema.name] || schema.default,
      })),
    ],
    [t, subscription.name, subscription.endpoint, subscription.properties, propertiesSchema],
  )

  const { values, handleValueChange, getSubmitValues } = useSchemaFormValues(formSchemas)

  const handleConfirm = () => {
    const submitted = getSubmitValues({ maskPristineSecrets: true })
    const name = submitted.subscription_name as string

    // Extract properties (exclude subscription_name and callback_url)
    const newProperties = { ...submitted }
    delete newProperties.subscription_name
    delete newProperties.callback_url

    // Only send properties if changed
    const hasChanged = !isEqual(newProperties, subscription.properties || {})
    const properties = hasChanged ? newProperties : undefined

    updateSubscription(
      {
        subscriptionId: subscription.id,
        name,
        properties,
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
