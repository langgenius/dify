import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'

export function ArchivedLogsNotice() {
  const { t } = useTranslation(['appLog'])
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const deploymentEdition = systemFeatures.deployment_edition
  const isRbacEnabled = systemFeatures.rbac_enabled
  const isCurrentWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canViewWorkflowLogArchives = isRbacEnabled
    ? hasPermission(workspacePermissionKeys, 'workspace.role.manage')
    : isCurrentWorkspaceManager
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.billing.subscription.plan,
    }),
  )
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)

  if (
    deploymentEdition !== 'CLOUD' ||
    !canViewWorkflowLogArchives ||
    (plan !== 'professional' && plan !== 'team')
  )
    return null

  return (
    <Alert type="info" className="mb-3 shrink-0 items-center">
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3">
        <AlertTitle>{t(($) => $['archives.notice.description'], { ns: 'appLog' })}</AlertTitle>
        <Button
          size="sm"
          variant="primary"
          onClick={() => setSettingsDestination('workflow-log-archives')}
        >
          {t(($) => $['archives.notice.action'], { ns: 'appLog' })}
        </Button>
      </div>
    </Alert>
  )
}
