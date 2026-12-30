import type { CommandContext } from './types'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router'
import { canConfigureModelsAtom } from '@/app/components/header/account-setting/model-provider-page/atoms'
import { useWorkflowGeneratorStore } from '@/app/components/workflow/workflow-generator/store'
import { toast } from '@/app/notifications'
import { useDocLink } from '@/context/i18n'
import { useThemePreference } from '@/features/theme/hooks'
import { setLocaleOnClient } from '@/i18n/client'
import { consoleQuery } from '@/service/console'

const openExternal = (url: string) => {
  window.open(url, '_blank', 'noopener,noreferrer')
}
const openGenerator: CommandContext['openGenerator'] = (options) =>
  useWorkflowGeneratorStore.getState().openGenerator(options)

export function useCommandContext(
  agentsAvailable: boolean,
  skillsAvailable: boolean,
  isWorkflowPage: boolean,
): CommandContext {
  const { t, i18n } = useTranslation(['app', 'common', 'modelProvider', 'accountSettings'])
  const { setPreference: setThemePreference } = useThemePreference()
  const navigate = useNavigate()
  const getDocsHomeUrl = useDocLink()
  const canConfigureModels = useAtomValue(canConfigureModelsAtom)
  const { appId: routeAppId } = useParams<{ appId?: string }>()
  // Only the app workflow page has an app id param that names an app; other routes reuse the
  // `appId` segment for different resources (for example installed apps).
  const { data: appDetail } = useQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      // The detail layout handles errors and determines whether the editor is available.
      meta: { errorToast: false },
      input: isWorkflowPage && routeAppId ? { params: { app_id: routeAppId } } : skipToken,
    }),
  )
  const appId = appDetail?.id
  const appMode = appDetail?.mode

  return useMemo<CommandContext>(
    () => ({
      t,
      locale: i18n.language,
      agentsAvailable,
      canConfigureModels,
      skillsAvailable,
      currentApp:
        isWorkflowPage && appId && (appMode === 'workflow' || appMode === 'advanced-chat')
          ? { id: appId, mode: appMode }
          : null,
      setThemePreference,
      setLocale: setLocaleOnClient,
      getDocsHomeUrl,
      navigate: (path) => void navigate(path),
      onError: (error) => {
        console.error('Goto Anything command failed:', error)
        toast.error(t(($) => $['api.actionFailed'], { ns: 'common' }))
      },
      openExternal,
      openGenerator,
    }),
    [
      t,
      i18n.language,
      agentsAvailable,
      canConfigureModels,
      skillsAvailable,
      isWorkflowPage,
      appId,
      appMode,
      setThemePreference,
      getDocsHomeUrl,
      navigate,
    ],
  )
}
