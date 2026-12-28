import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { UseMutateFunction } from '@tanstack/react-query'
import type { TriggerSubscription } from '@/app/components/workflow/block-selector/types'
import {
  AlertDialog,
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
import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { toast } from '@/app/notifications'
import {
  deleteTriggerSubscriptionMutationOptions,
  triggerSubscriptionsQueryOptions,
} from '@/service/trigger-queries'
import { getErrorMessage } from '@/utils/error-message'

const tPrefix = 'subscription.list.item.actions.deleteConfirm'

type DeleteSubscriptionDialogProps = {
  /** Triggers open the dialog with the subscription to delete. */
  handle: AlertDialogHandle<TriggerSubscription>
  provider: string
  onDeleted?: (subscription: TriggerSubscription) => void
}

/** Belongs beside the list, since a read made while it is open can remove the subscription's row. */
export function DeleteSubscriptionDialog({
  handle,
  provider,
  onDeleted,
}: DeleteSubscriptionDialogProps) {
  const { refetch } = useQuery(triggerSubscriptionsQueryOptions(provider))
  const { mutate: deleteSubscription, isPending: isDeleting } = useMutation(
    deleteTriggerSubscriptionMutationOptions({ meta: { errorToast: false } }),
  )

  return (
    <AlertDialog
      handle={handle}
      onOpenChange={(open, details) => {
        // Replaces a read already under way, which may predate the latest published workflow.
        if (open) void refetch()
        else if (isDeleting && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      {({ payload }) =>
        payload && (
          <AlertDialogContent>
            <DeleteSubscriptionForm
              key={payload.id}
              subscription={payload}
              deleteSubscription={deleteSubscription}
              isDeleting={isDeleting}
              onDeleted={() => {
                handle.close()
                onDeleted?.(payload)
              }}
            />
          </AlertDialogContent>
        )
      }
    </AlertDialog>
  )
}

type DeleteSubscriptionFormProps = {
  subscription: TriggerSubscription
  deleteSubscription: UseMutateFunction<unknown, Error, string>
  isDeleting: boolean
  onDeleted: () => void
}

function DeleteSubscriptionForm({
  subscription,
  deleteSubscription,
  isDeleting,
  onDeleted,
}: DeleteSubscriptionFormProps) {
  const { id, name, provider } = subscription
  const { t } = useTranslation(['common', 'pluginTrigger'])
  const [inputName, setInputName] = useState('')
  const subscriptionsQuery = useQuery(triggerSubscriptionsQueryOptions(provider))
  // Deleting stops the published workflows that use the subscription, and anyone can publish one,
  // so the confirmation needs a read made after the dialog opened.
  const isFresh = subscriptionsQuery.isFetchedAfterMount && subscriptionsQuery.isSuccess
  const current = isFresh ? subscriptionsQuery.data.find((item) => item.id === id) : undefined
  // Follows later reads, and stays when a successful deletion takes the subscription off the list.
  const [workflowsInUse, setWorkflowsInUse] = useState<number>()
  if (current && current.workflows_in_use !== workflowsInUse)
    setWorkflowsInUse(current.workflows_in_use)
  const isUsageKnown = workflowsInUse !== undefined
  const isRemoved = isFresh && !current && !isUsageKnown
  const hasLoadError =
    !isUsageKnown && subscriptionsQuery.isFetchedAfterMount && subscriptionsQuery.isError

  const handleSubmit = () => {
    if (isDeleting || !isUsageKnown) return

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
        {isUsageKnown && (
          <AlertDialogDescription>
            {workflowsInUse > 0
              ? t(($) => $[`${tPrefix}.contentWithApps`], {
                  ns: 'pluginTrigger',
                  count: workflowsInUse,
                })
              : t(($) => $[`${tPrefix}.content`], { ns: 'pluginTrigger' })}
          </AlertDialogDescription>
        )}
        {isRemoved && (
          <AlertDialogDescription>
            {t(($) => $['subscription.subscriptionRemoved'], { ns: 'pluginTrigger' })}
          </AlertDialogDescription>
        )}
      </AlertDialogHeader>
      {!isUsageKnown && !isRemoved && (
        <AlertDialogBody>
          {hasLoadError ? (
            <LoadError
              variant="inline"
              isRetrying={subscriptionsQuery.isFetching}
              onRetry={() => void subscriptionsQuery.refetch()}
            />
          ) : (
            <LoadingPlaceholder />
          )}
        </AlertDialogBody>
      )}
      {isUsageKnown && workflowsInUse > 0 && (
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
        <AlertDialogConfirmButton type="submit" disabled={!isUsageKnown} loading={isDeleting}>
          {t(($) => $[`${tPrefix}.confirm`], { ns: 'pluginTrigger' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </form>
  )
}
