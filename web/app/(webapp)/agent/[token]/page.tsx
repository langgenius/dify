'use client'

import { memo } from 'react'
import ChatWithHistoryWrap from '@/app/components/base/chat/chat-with-history'
import { AgentRosterResponseContent } from '@/app/components/base/chat/chat/answer/agent-roster-response-content'
import AuthenticatedLayout from '../../_components/authenticated-layout'

function Agent() {
  return (
    <AuthenticatedLayout>
      <ChatWithHistoryWrap isNewAgent renderAgentContent={AgentRosterResponseContent} />
    </AuthenticatedLayout>
  )
}

export default memo(Agent)
