import type { BuilderErrorCode } from '@dify/contracts/api/console/dify-builder/types.gen'
import type { useDifyBuilderModel } from './use-model'
import { Button } from '@langgenius/dify-ui/button'
import { useAtomValue } from 'jotai'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { hasPermission } from '@/utils/permission'
import { useDifyBuilderLocale } from '../i18n/use-builder-locale'
import { isModelStatusErrorCode } from '../session/errors'

type ModelStatusProps = Pick<
  ReturnType<typeof useDifyBuilderModel>,
  'isLoading' | 'isError' | 'hasAvailableModels' | 'retry'
> & {
  id: string
  errorCode?: BuilderErrorCode | null
  onRetryPrompt?: () => Promise<unknown> | void
  retryPromptBusy?: boolean
}

export const DifyBuilderModelStatus = ({
  id,
  isLoading,
  isError,
  hasAvailableModels,
  retry,
  errorCode = null,
  onRetryPrompt,
  retryPromptBusy = false,
}: ModelStatusProps) => {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['common', 'difyBuilder'], {
    lng: locale,
  })
  const permissions = useAtomValue(workspacePermissionKeysAtom)
  const canConfigure = hasPermission(permissions, 'plugin.model_config')
  const [_settings, setSettings] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const hasModelError = isModelStatusErrorCode(errorCode)

  let message: string
  if (isLoading) message = t(($) => $.modelLoading, { ns: 'difyBuilder' })
  else if (isError) message = t(($) => $.modelLoadFailed, { ns: 'difyBuilder' })
  else if (errorCode === 'model_invocation_failed')
    message = t(($) => $.modelInvocationFailed, { ns: 'difyBuilder' })
  else if (errorCode === 'model_not_allowed')
    message = t(($) => $.modelNotAllowed, { ns: 'difyBuilder' })
  else if (errorCode === 'model_availability_unknown')
    message = t(($) => $.modelAvailabilityUnknown, { ns: 'difyBuilder' })
  else if (errorCode === 'feature_unavailable')
    message = t(($) => $.featureUnavailable, { ns: 'difyBuilder' })
  else if (errorCode === 'model_unavailable')
    message = t(($) => $.modelUnavailable, { ns: 'difyBuilder' })
  else if (hasAvailableModels) message = t(($) => $.modelRequired, { ns: 'difyBuilder' })
  else if (canConfigure) message = t(($) => $.modelNoneConfigured, { ns: 'difyBuilder' })
  else message = t(($) => $.modelContactAdmin, { ns: 'difyBuilder' })

  const canRetryModelCheck =
    isError || errorCode === 'model_unavailable' || errorCode === 'model_availability_unknown'
  const canRetryInvocation = errorCode === 'model_invocation_failed' && Boolean(onRetryPrompt)
  const showConfigure =
    !isError &&
    canConfigure &&
    errorCode !== 'feature_unavailable' &&
    (!hasAvailableModels || hasModelError)

  return (
    <div className="mx-4 mb-2 flex flex-col gap-2 rounded-lg bg-state-warning-hover p-2 text-text-secondary">
      <p id={id} role={isError || hasModelError ? 'alert' : 'status'} className="system-xs-regular">
        {message}
      </p>
      {!isLoading && (canRetryInvocation || canRetryModelCheck || showConfigure) && (
        <div className="flex gap-2">
          {canRetryInvocation && onRetryPrompt && (
            <Button
              size="sm"
              loading={retryPromptBusy}
              disabled={retryPromptBusy}
              onClick={() => void onRetryPrompt()}
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          )}
          {canRetryModelCheck && (
            <Button size="sm" onClick={() => void retry()}>
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          )}
          {showConfigure && (
            <Button size="sm" onClick={() => void setSettings('provider')}>
              {t(($) => $.configureModel, { ns: 'difyBuilder' })}
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
