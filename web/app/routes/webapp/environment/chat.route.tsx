import ChatWithHistoryWrap from '@/app/components/base/chat/chat-with-history'
import { ParamBoundary } from '../../helpers'
import AuthenticatedLayout from '../components/authenticated-layout'

export function Component() {
  return (
    <ParamBoundary>
      <AuthenticatedLayout>
        <ChatWithHistoryWrap />
      </AuthenticatedLayout>
    </ParamBoundary>
  )
}
