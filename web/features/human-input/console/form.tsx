import { useMutation, useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import ConsoleApprovalForm from './approval-form'
import { normalizeConsoleFormDefinition } from './definition'

export default function ConsoleHumanInputForm({ formToken }: { formToken: string }) {
  const form = useQuery(
    consoleQuery.form.humanInput.v2.byFormToken.get.queryOptions({
      input: { params: { form_token: formToken } },
      meta: { errorToast: false },
      select: normalizeConsoleFormDefinition,
      retry: false,
      refetchOnWindowFocus: false,
    }),
  )
  const submission = useMutation(
    consoleQuery.form.humanInput.v2.byFormToken.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  return (
    <ConsoleApprovalForm
      formToken={formToken}
      routePath="/human-input"
      form={form}
      submission={submission}
    />
  )
}
