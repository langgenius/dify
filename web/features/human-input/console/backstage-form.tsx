import { useMutation, useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import ConsoleApprovalForm from './approval-form'
import { normalizeBackstageFormDefinition } from './backstage-definition'

/** Administrative handling of a classic form, linked from run logs and pause details. */
export default function BackstageHumanInputForm({ formToken }: { formToken: string }) {
  const form = useQuery(
    consoleQuery.form.humanInput.byFormToken.get.queryOptions({
      input: { params: { form_token: formToken } },
      meta: { errorToast: false },
      select: normalizeBackstageFormDefinition,
      retry: false,
      refetchOnWindowFocus: false,
    }),
  )
  const submission = useMutation(
    consoleQuery.form.humanInput.byFormToken.post.mutationOptions({ meta: { errorToast: false } }),
  )

  return (
    <ConsoleApprovalForm
      formToken={formToken}
      routePath="/human-input/backstage"
      form={form}
      submission={submission}
    />
  )
}
