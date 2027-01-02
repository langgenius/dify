import type {
  ConsoleCallLogDetail,
  GetAgentByAgentIdLogsByConversationIdMessagesByMessageIdAgentCallsData,
} from '@dify/contracts/api/console/agent/types.gen'
import { useQuery } from '@tanstack/react-query'
import { AgentCallFiles } from '@/app/components/base/file-uploader/agent-call-files'
import { consoleQuery } from '@/service/console'

export type AgentMessageSource =
  GetAgentByAgentIdLogsByConversationIdMessagesByMessageIdAgentCallsData['path']

export default function AgentCallAttachments({
  source,
  call,
}: {
  source?: AgentMessageSource
  call: ConsoleCallLogDetail
}) {
  return source ? (
    <AgentMessageFiles source={source} call={call} />
  ) : (
    <AgentCallFiles files={call.files ?? []} compact />
  )
}

// The Agent App stream carries file metadata only. Resolve the viewer's access
// from the recorded message when the user expands the call.
function AgentMessageFiles({
  source,
  call,
}: {
  source: AgentMessageSource
  call: ConsoleCallLogDetail
}) {
  const { data: files } = useQuery(
    consoleQuery.agent.byAgentId.logs.byConversationId.messages.byMessageId.agentCalls.get.queryOptions(
      {
        input: { params: source, query: { call_id: call.call_id } },
        select: ({ detail }) => detail?.files,
        retry: false,
        staleTime: 0,
        gcTime: 0,
        meta: { errorToast: false },
      },
    ),
  )
  return <AgentCallFiles files={files ?? call.files ?? []} compact />
}
