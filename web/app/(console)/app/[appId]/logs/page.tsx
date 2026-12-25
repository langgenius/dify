import { Suspense } from 'react'
import { useParams } from 'react-router'
import Main from '@/app/components/app/log-annotation'
import { PageType } from '@/app/components/base/features/new-feature-panel/annotation-reply/type'
import { WorkflowCallerSheet } from '@/features/logs/workflow-caller-sheet'

export default function Page() {
  const { appId = '' } = useParams<{ appId: string }>()
  return (
    <>
      <Main appId={appId} pageType={PageType.log} />
      <Suspense fallback={null}>
        <WorkflowCallerSheet appId={appId} />
      </Suspense>
    </>
  )
}
