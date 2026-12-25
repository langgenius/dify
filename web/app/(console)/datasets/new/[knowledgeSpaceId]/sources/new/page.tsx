import { useParams, useSearchParams } from 'react-router'
import { singleSearchParam } from '@/features/new-rag/routes'
import { AddSourcePage } from '@/features/new-rag/sources/create/page'
import { searchParamsToRecord } from '@/utils/url-path'

export default function Page() {
  const { knowledgeSpaceId = '' } = useParams<{ knowledgeSpaceId: string }>()
  const [searchParams] = useSearchParams()
  const { draft, provider, type } = searchParamsToRecord(searchParams)

  return (
    <AddSourcePage
      initialSourceProvider={singleSearchParam(provider)}
      initialSourceType={singleSearchParam(type)}
      knowledgeSpaceId={knowledgeSpaceId}
      sourceDraftKey={singleSearchParam(draft)}
    />
  )
}
