import DatasetAccessConfigPage from '@/app/components/datasets/access-config'
import { useParams } from '@/next/navigation'

const AccessConfig = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <DatasetAccessConfigPage datasetId={datasetId} />
}

export default AccessConfig
