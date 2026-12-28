import type {
  CallLogMessage,
  ConsoleCallLogDetail,
} from '@dify/contracts/api/console/agent/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { readTextField, retainedPath } from './agent-call-presentation'

export function AgentCallAuthorization({
  message,
  call,
  className,
}: {
  message?: CallLogMessage
  call: ConsoleCallLogDetail
  className?: string
}) {
  const { t } = useTranslation(['agentV2'])
  if (call.target_kind !== 'external') return null
  const authorization = call.status_details.authorization
  // The summary survives pagination and a later stop. Prefer the message in its original position.
  if (
    !message &&
    ((!authorization && call.status !== 'authorization_required') ||
      call.messages?.some((item) => item.type === 'authorization_required'))
  )
    return null

  const payload = message?.payload
  const question = readTextField(payload, 'question') ?? authorization?.reason
  const path =
    payload && typeof payload === 'object' && 'path_available' in payload
      ? payload.path_available === true &&
        authorization?.path_available !== false &&
        retainedPath(readTextField(payload, 'authorization_url') ?? authorization?.path)
      : authorization?.path_available === true && retainedPath(authorization.path)

  return (
    <div
      className={cn(
        'flex flex-col gap-1 system-xs-regular wrap-break-word text-text-secondary',
        className,
      )}
    >
      {!!question && <p className="whitespace-pre-wrap">{question}</p>}
      <p>{t(($) => $['agentDetail.configure.answer.call.authorizationEnded'])}</p>
      <p className="system-xs-medium">
        {path ? (
          <>
            {t(($) => $['agentDetail.configure.answer.call.authorizeThenRetry'])}{' '}
            <TextLink href={path} target="_blank">
              {t(($) => $['agentDetail.configure.answer.call.authorize'])}
            </TextLink>
          </>
        ) : (
          t(($) => $['agentDetail.configure.answer.call.retryAfterAccess'])
        )}
      </p>
    </div>
  )
}
