import { useParams } from 'react-router'
import Main from '@/app/components/app/log-annotation'
import { PageType } from '@/app/components/base/features/new-feature-panel/annotation-reply/type'

export default function Page() {
  const { appId = '' } = useParams<{ appId: string }>()
  return <Main appId={appId} pageType={PageType.annotation} />
}
