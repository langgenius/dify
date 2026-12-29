import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { toast } from '@/app/notifications'
import {
  currentWorkspaceAtom,
  currentWorkspaceLoadErrorAtom,
  currentWorkspaceLoadingAtom,
  isCurrentWorkspaceManagerAtom,
} from '@/context/workspace-state'
import { consoleQuery } from '@/service/console'

export default function UsageLimitsPage() {
  const { t } = useTranslation(['common'])
  const queryClient = useQueryClient()
  const loadError = useAtomValue(currentWorkspaceLoadErrorAtom)
  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const isCurrentWorkspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  const canEdit = useAtomValue(isCurrentWorkspaceManagerAtom)
  const updateSettings = useMutation(
    consoleQuery.workspaces.current.settings.post.mutationOptions({
      meta: { errorMessage: t(($) => $['actionMsg.modifiedUnsuccessfully']) },
    }),
  )
  const [draft, setDraft] = useState<string | null>(null)

  if (isCurrentWorkspaceLoading) return <LoadingPlaceholder className="py-10" />
  if (loadError) {
    return (
      <LoadError
        onRetry={() =>
          void queryClient.refetchQueries({
            queryKey: consoleQuery.workspaces.current.summary.get.queryKey(),
            exact: true,
          })
        }
      />
    )
  }

  const currentValue = String(currentWorkspace.max_active_requests)
  const inputValue = draft ?? currentValue
  const unchanged = Number(inputValue) === Number(currentValue) && inputValue !== ''

  const handleSave = () => {
    if (!canEdit || unchanged || updateSettings.isPending) return
    updateSettings.mutate(
      { body: { max_active_requests: Number(inputValue) } },
      {
        onSuccess: () => {
          setDraft(null)
          toast.success(t(($) => $['actionMsg.modifiedSuccessfully']))
        },
      },
    )
  }

  return (
    <Form className="max-w-2xl" validationMode="onChange" onFormSubmit={handleSave}>
      <div className="mb-6">
        <h4 className="system-md-semibold text-text-primary">
          {t(($) => $['usageLimits.requestConcurrency.title'])}
        </h4>
        <div className="mt-1 system-sm-regular text-text-tertiary">
          {t(($) => $['usageLimits.requestConcurrency.description'])}
        </div>
      </div>

      <Field name="max_active_requests">
        <FieldLabel>{t(($) => $['usageLimits.maxActiveRequests.label'])}</FieldLabel>
        <div className="max-w-xs">
          <Input
            type="number"
            required
            min={0}
            step={1}
            value={inputValue}
            disabled={!canEdit}
            readOnly={updateSettings.isPending}
            placeholder={t(($) => $['usageLimits.maxActiveRequests.placeholder'])}
            onChange={(event) => setDraft(event.target.value)}
          />
        </div>
        <FieldError>{t(($) => $['usageLimits.maxActiveRequests.invalid'])}</FieldError>
        <FieldDescription>{t(($) => $['usageLimits.maxActiveRequests.tip'])}</FieldDescription>
      </Field>

      <div className="mt-6 flex justify-end">
        <Button
          size="lg"
          variant="primary"
          type="submit"
          disabled={!canEdit || unchanged}
          focusableWhenDisabled={canEdit}
          loading={updateSettings.isPending}
        >
          {t(($) => $['operation.save'])}
        </Button>
      </div>
    </Form>
  )
}
