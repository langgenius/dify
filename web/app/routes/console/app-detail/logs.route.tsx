import { useQueryState } from 'nuqs'
import { lazy, Suspense } from 'react'
import { useParams } from 'react-router'
import { AppLogs } from '@/app/components/app/log/page'

const WorkflowCallerSheet = lazy(async () => ({
  default: (await import('@/features/logs/workflow-caller-sheet')).WorkflowCallerSheet,
}))

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()
  const [callId] = useQueryState('call_id')
  return (
    <>
      <AppLogs appId={appId} />
      <Suspense fallback={null}>
        {callId !== null && <WorkflowCallerSheet appId={appId} />}
      </Suspense>
    </>
  )
}
