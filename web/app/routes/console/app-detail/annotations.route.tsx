import { useSuspenseQuery } from '@tanstack/react-query'
import { useParams } from 'react-router'
import Annotation from '@/app/components/app/annotation'
import { consoleQuery } from '@/service/console'

export function Component() {
  const { appId = '' } = useParams<{ appId: string }>()
  const { data: appDetail } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: { params: { app_id: appId } },
    }),
  )

  return (
    <div className="flex h-full flex-col px-6 pt-3">
      <div className="h-0 grow">
        <Annotation appDetail={appDetail} />
      </div>
    </div>
  )
}
