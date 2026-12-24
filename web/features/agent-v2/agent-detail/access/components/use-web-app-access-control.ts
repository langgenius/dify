import type { AgentAppDetailWithSite } from '@dify/contracts/api/console/agent/types.gen'
import type { SelectorParam } from 'i18next'
import { skipToken, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { hasWhitelistSubjects } from '@/app/components/app/app-access-control/whitelist-subjects'
import { getAgentACLCapabilities } from '@/features/agent-v2/acl'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { resourceAccessConfigAvailableAtom } from '@/features/system-features/state'
import { AccessMode, isAccessMode } from '@/models/access-control'
import { consoleQuery } from '@/service/console'
import { useWebAppAccessPermission } from '../../web-app-access'

const ACCESS_MODE_ICON_MAP: Record<AccessMode, string> = {
  [AccessMode.ORGANIZATION]: 'i-ri-building-line',
  [AccessMode.SPECIFIC_GROUPS_MEMBERS]: 'i-ri-lock-line',
  [AccessMode.PUBLIC]: 'i-ri-global-line',
  [AccessMode.EXTERNAL_MEMBERS]: 'i-ri-verified-badge-line',
}

const ACCESS_MODE_LABEL_MAP: Record<AccessMode, SelectorParam<'app'>> = {
  [AccessMode.ORGANIZATION]: ($) => $['accessControlDialog.accessItems.organization'],
  [AccessMode.SPECIFIC_GROUPS_MEMBERS]: ($) => $['accessControlDialog.accessItems.specific'],
  [AccessMode.PUBLIC]: ($) => $['accessControlDialog.accessItems.anyone'],
  [AccessMode.EXTERNAL_MEMBERS]: ($) => $['accessControlDialog.accessItems.external'],
}

export function useWebAppAccessControl(
  agent: AgentAppDetailWithSite | undefined,
  isLoading: boolean,
) {
  const { t } = useTranslation(['app'])
  const appId = agent?.backing_app_id ?? undefined
  const accessMode = isAccessMode(agent?.access_mode) ? agent.access_mode : undefined
  const { data: webAppAuthEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (systemFeatures) => systemFeatures.webapp_auth.enabled,
  })
  const resourceAccessConfigAvailable = useAtomValue(resourceAccessConfigAvailableAtom)
  const { canManageAccessPoint: canManage } = getAgentACLCapabilities(agent?.permission_keys, {
    resourceAccessConfigAvailable,
  })
  const hasAccessControl = Boolean(webAppAuthEnabled && appId && accessMode)
  const accessPermission = useWebAppAccessPermission(agent)
  const { data: hasAccessSubjects } = useQuery(
    consoleQuery.apps.byAppId.webappAccess.subjects.get.queryOptions({
      input:
        appId && hasAccessControl && canManage && accessMode === AccessMode.SPECIFIC_GROUPS_MEMBERS
          ? { params: { app_id: appId } }
          : skipToken,
      select: hasWhitelistSubjects,
    }),
  )
  const accessConfigured =
    accessMode !== AccessMode.SPECIFIC_GROUPS_MEMBERS || hasAccessSubjects !== false

  if (!webAppAuthEnabled) return { ...accessPermission, state: 'hidden' as const }
  if (isLoading) return { ...accessPermission, state: 'loading' as const }
  if (!appId || !accessMode) return { ...accessPermission, state: 'hidden' as const }

  return {
    ...accessPermission,
    state: 'ready' as const,
    app: { id: appId, access_mode: accessMode },
    entryProps: {
      accessConfigured,
      accessIcon: ACCESS_MODE_ICON_MAP[accessMode],
      accessLabel: t(ACCESS_MODE_LABEL_MAP[accessMode], { ns: 'app' }),
      disabled: !canManage,
    },
  }
}
