import { useRequestErrorMessage } from '@/service/use-request-error-message'

/** Why the last submission was rejected, next to the draft it kept. */
export function CredentialSubmitError({ error }: { error: Error | null }) {
  const message = useRequestErrorMessage(error)
  if (!message) return null

  return (
    <p role="alert" className="mt-4 text-sm wrap-break-word text-text-destructive">
      {message}
    </p>
  )
}
