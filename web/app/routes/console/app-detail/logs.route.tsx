import { Suspense } from 'react'
import { useParams } from 'react-router'
import { AppLogs } from '@/app/components/app/log/page'
import { WorkflowCallerSheet } from '@/features/logs/workflow-caller-sheet'

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()
  return (
    <>
      <AppLogs appId={appId} />
      <Suspense fallback={null}>
        <WorkflowCallerSheet appId={appId} />
      </Suspense>
    </>
  )
}
