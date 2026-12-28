import { singleSearchParam } from '@dify-ext/new-rag/routes'
import { AddSourcePage } from '@dify-ext/new-rag/sources/create/page'
import { searchParamsToRecord } from '@dify/web-sdk/utils'
import { useParams, useSearchParams } from 'react-router'

export function Component() {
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
