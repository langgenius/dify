import { Alert, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { canViewWorkflowLogArchivesAtom } from '@/app/components/header/account-setting/workflow-log-archives-page/permissions'
import { consoleQuery } from '@/service/console'

export function ArchivedLogsNotice() {
  const { t } = useTranslation(['appLog'])
  const canViewWorkflowLogArchives = useAtomValue(canViewWorkflowLogArchivesAtom)
  const { data: plan } = useQuery(
    consoleQuery.features.get.queryOptions({
      enabled: canViewWorkflowLogArchives,
      select: (data) => data.billing.subscription.plan,
    }),
  )
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)

  if (!canViewWorkflowLogArchives || (plan !== 'professional' && plan !== 'team')) return null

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
