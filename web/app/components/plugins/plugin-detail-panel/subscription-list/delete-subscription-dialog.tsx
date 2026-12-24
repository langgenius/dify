import type { UseMutateFunction } from '@tanstack/react-query'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import {
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Input } from '@langgenius/dify-ui/input'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { getErrorMessage } from '@/utils/error-message'

const tPrefix = 'subscription.list.item.actions.deleteConfirm'

type DeleteSubscriptionDialogContentProps = {
  subscription: TriggerSubscription
  deleteSubscription: UseMutateFunction<unknown, Error, string>
  isDeleting: boolean
  onDeleted: () => void
}

export function DeleteSubscriptionDialogContent(props: DeleteSubscriptionDialogContentProps) {
  return (
    <AlertDialogContent>
      <DeleteSubscriptionForm {...props} />
    </AlertDialogContent>
  )
}

function DeleteSubscriptionForm({
  subscription,
  deleteSubscription,
  isDeleting,
  onDeleted,
}: DeleteSubscriptionDialogContentProps) {
  const { id, name, workflows_in_use: workflowsInUse } = subscription
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const [inputName, setInputName] = useState('')

  const handleSubmit = () => {
    if (isDeleting) return

    if (workflowsInUse > 0 && inputName !== name) {
      toast.error(t(($) => $[`${tPrefix}.confirmInputWarning`], { ns: 'pluginTrigger' }))
      return
    }
    deleteSubscription(id, {
      onSuccess: onDeleted,
      onError: (error) => {
        toast.error(
          getErrorMessage(error) ?? t(($) => $[`${tPrefix}.error`], { ns: 'pluginTrigger', name }),
        )
      },
    })
  }

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        handleSubmit()
      }}
    >
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $[`${tPrefix}.title`], { ns: 'pluginTrigger', name })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {workflowsInUse > 0
            ? t(($) => $[`${tPrefix}.contentWithApps`], {
                ns: 'pluginTrigger',
                count: workflowsInUse,
              })
            : t(($) => $[`${tPrefix}.content`], { ns: 'pluginTrigger' })}
        </AlertDialogDescription>
      </AlertDialogHeader>
      {workflowsInUse > 0 && (
        <AlertDialogBody>
          <Field name="confirmation">
            <FieldLabel>
              {t(($) => $[`${tPrefix}.confirmInputTip`], { ns: 'pluginTrigger', name })}
            </FieldLabel>
            <Input
              value={inputName}
              onChange={(e) => setInputName(e.target.value)}
              placeholder={t(($) => $[`${tPrefix}.confirmInputPlaceholder`], {
                ns: 'pluginTrigger',
                name,
              })}
            />
          </Field>
        </AlertDialogBody>
      )}
      <AlertDialogFooter>
        <AlertDialogCancelButton disabled={isDeleting}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton type="submit" loading={isDeleting}>
          {t(($) => $[`${tPrefix}.confirm`], { ns: 'pluginTrigger' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </form>
  )
}
