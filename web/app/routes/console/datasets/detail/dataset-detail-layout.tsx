import { useParams } from 'react-router'
import { RouteOutlet } from '@/app/routes/helpers'
import Main from './dataset-detail-shell'

export function Component() {
  const { datasetId = '' } = useParams<{ datasetId: string }>()
  return (
    <Main key={datasetId} datasetId={datasetId}>
      <RouteOutlet />
    </Main>
  )
}
