import { useParams } from '@/next/navigation'
import Main from './layout-main'

const AppDetailLayout = ({ children }: { children: React.ReactNode }) => {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Main appId={appId}>{children}</Main>
}

export default AppDetailLayout
