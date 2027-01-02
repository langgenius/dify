import { useRequestErrorMessage } from '@/service/use-request-error-message'

/** Why the last submission was rejected. Goes after `DialogBody`, so a long form cannot hide it. */
export function CredentialSubmitError({ error }: { error: Error | null }) {
  const message = useRequestErrorMessage(error)
  if (!message) return null

  return (
    <p role="alert" className="shrink-0 px-6 pt-3 text-sm wrap-break-word text-text-destructive">
      {message}
    </p>
  )
}
