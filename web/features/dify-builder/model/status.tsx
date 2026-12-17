import type { ReactNode } from 'react'
import type { BuilderModelError } from '../session/errors'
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
import { difyBuilderCanRetryPromptAtom } from '../state'

type ModelStatusProps = Pick<
  ReturnType<typeof useDifyBuilderModel>,
  'isLoading' | 'isError' | 'hasAvailableModels' | 'retry'
> & {
  id: string
  code?: BuilderModelError['code']
  retryFormId?: string
  modelSelector?: ReactNode
}

export const DifyBuilderModelStatus = ({
  id,
  isLoading,
  isError,
  hasAvailableModels,
  retry,
  code,
  retryFormId,
  modelSelector,
}: ModelStatusProps) => {
  const locale = useDifyBuilderLocale()
  const { t } = useTranslation(['common', 'difyBuilder', 'requestErrors'], {
    lng: locale,
  })
  const permissions = useAtomValue(workspacePermissionKeysAtom)
  const canConfigure = hasPermission(permissions, 'plugin.model_config')
  const [_settings, setSettings] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const canRetryPrompt = useAtomValue(difyBuilderCanRetryPromptAtom)
  const showConfigure =
    canConfigure && (code === 'builder_model_unavailable' || (!code && !hasAvailableModels))
  const showRetry = canRetryPrompt && Boolean(retryFormId)
  const hasActions = isError || showRetry || showConfigure || Boolean(modelSelector)
  const getMessage = () => {
    if (isLoading) return t(($) => $.modelLoading, { ns: 'difyBuilder' })
    if (isError) return t(($) => $.modelLoadFailed, { ns: 'difyBuilder' })
    if (code) return t(($) => $[`code.${code}`], { ns: 'requestErrors' })
    if (hasAvailableModels) return t(($) => $.modelRequired, { ns: 'difyBuilder' })
    return canConfigure
      ? t(($) => $.modelNoneConfigured, { ns: 'difyBuilder' })
      : t(($) => $.modelContactAdmin, { ns: 'difyBuilder' })
  }

  return (
    <div className="mx-4 mb-2 flex flex-col gap-2 rounded-lg bg-state-warning-hover p-2 text-text-secondary">
      <p id={id} role={isError || code ? 'alert' : 'status'} className="system-xs-regular">
        {getMessage()}
      </p>
      {!isLoading && hasActions && (
        <div className="flex flex-wrap items-center gap-2">
          {isError && (
            <Button size="sm" onClick={() => void retry()}>
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          )}
          {!isError && showRetry && (
            <Button size="sm" type="submit" form={retryFormId}>
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          )}
          {modelSelector}
          {!isError && showConfigure && (
            <Button size="sm" onClick={() => void setSettings('provider')}>
              {t(($) => $.configureModel, { ns: 'difyBuilder' })}
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
