import EmbeddedChatbot from '@/app/components/base/chat/embedded-chatbot'
import { ParamBoundary } from '../helpers'
import AuthenticatedLayout from './components/authenticated-layout'

export function Component() {
  return (
    <ParamBoundary>
      <AuthenticatedLayout>
        <EmbeddedChatbot />
      </AuthenticatedLayout>
    </ParamBoundary>
  )
}
