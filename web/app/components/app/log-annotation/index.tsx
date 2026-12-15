'use client'

import { useSuspenseQuery } from '@tanstack/react-query'
import { memo } from 'react'
import Annotation from '@/app/components/app/annotation'
import Log from '@/app/components/app/log'
import WorkflowLog from '@/app/components/app/workflow-log'
import { PageType } from '@/app/components/base/features/new-feature-panel/annotation-reply/type'
import { consoleQuery } from '@/service/console'

type Props = {
  appId: string
  pageType: PageType
}

const LogAnnotation = ({ appId, pageType }: Props) => {
  const { data: appDetail } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: { params: { app_id: appId } },
    }),
  )

  return (
    <div className="flex h-full flex-col px-6 pt-3">
      <div className="h-0 grow">
        {pageType === PageType.log && appDetail.mode !== 'workflow' && (
          <Log key={appDetail.id} appDetail={appDetail} />
        )}
        {pageType === PageType.annotation && <Annotation appDetail={appDetail} />}
        {pageType === PageType.log && appDetail.mode === 'workflow' && (
          <WorkflowLog key={appDetail.id} appDetail={appDetail} />
        )}
      </div>
    </div>
  )
}
export default memo(LogAnnotation)
