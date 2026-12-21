import { Suspense } from 'react'
import Main from '@/app/components/app/log-annotation'
import { PageType } from '@/app/components/base/features/new-feature-panel/annotation-reply/type'
import { WorkflowCallerSheet } from '@/features/logs/workflow-caller-sheet'

export default async function Page({ params }: { params: Promise<{ appId: string }> }) {
  const { appId } = await params
  return (
    <>
      <Main appId={appId} pageType={PageType.log} />
      <Suspense fallback={null}>
        <WorkflowCallerSheet appId={appId} />
      </Suspense>
    </>
  )
}
