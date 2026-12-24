import { useParams } from '@/next/navigation'
import Main from './layout-main'

const DatasetDetailLayout = ({ children }: { children: React.ReactNode }) => {
  const { datasetId = '' } = useParams<{ datasetId: string }>()
  return <Main datasetId={datasetId}>{children}</Main>
}

export default DatasetDetailLayout
