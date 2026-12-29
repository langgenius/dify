import { useSuspenseQuery } from '@tanstack/react-query'
import WorkflowLog from '@/app/components/app/workflow-log'
import { consoleQuery } from '@/service/console'
import Log from './index'

export function AppLogs({ appId }: { appId: string }) {
  const { data: appDetail } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: { params: { app_id: appId } },
    }),
  )

  const Logs = appDetail.mode === 'workflow' ? WorkflowLog : Log
  return <Logs key={appDetail.id} appDetail={appDetail} />
}
