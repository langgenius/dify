import { useParams } from 'react-router'
import DatasetAccessConfigPage from '@/app/components/datasets/access-config'

const AccessConfig = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <DatasetAccessConfigPage datasetId={datasetId} />
}

export default AccessConfig
