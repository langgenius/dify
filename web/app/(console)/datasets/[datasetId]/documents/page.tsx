import { useParams } from 'react-router'
import Main from '@/app/components/datasets/documents'

const Documents = () => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()

  return <Main datasetId={datasetId} />
}

export default Documents
