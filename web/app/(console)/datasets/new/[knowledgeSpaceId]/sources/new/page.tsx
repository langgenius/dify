import { singleSearchParam } from '@/features/new-rag/routes'
import { AddSourcePage } from '@/features/new-rag/sources/create/page'
import { useParams, useSearchParams } from '@/next/navigation'
import { searchParamsToRecord } from '@/utils/url-path'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()
  const { draft, provider, type } = searchParamsToRecord(useSearchParams())

  return (
    <AddSourcePage
      initialSourceProvider={singleSearchParam(provider)}
      initialSourceType={singleSearchParam(type)}
      knowledgeSpaceId={knowledgeSpaceId}
      sourceDraftKey={singleSearchParam(draft)}
    />
  )
}
