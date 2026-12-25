import ChatWithHistoryWrap from '@/app/components/base/chat/chat-with-history'
import { AgentRosterResponseContent } from '@/app/components/base/chat/chat/answer/agent-roster-response-content'
import { ParamBoundary } from '../helpers'
import AuthenticatedLayout from './components/authenticated-layout'

export function Component() {
  return (
    <ParamBoundary>
      <AuthenticatedLayout>
        <ChatWithHistoryWrap isNewAgent renderAgentContent={AgentRosterResponseContent} />
      </AuthenticatedLayout>
    </ParamBoundary>
  )
}
