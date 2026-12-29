import type {
  AgentLogConversationItemResponse,
  AgentLogMessageItemResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { IChatItem } from '@/app/components/base/chat/chat/type'
import type { ChatConfig, OnFeedback } from '@/app/components/base/chat/types'
import type { ExternalTraceSource } from '@/app/components/workflow/run/external-trace-row'
import { Button } from '@langgenius/dify-ui/button'
import { SheetHeader, SheetHeaderCloseButton, SheetTitle } from '@langgenius/dify-ui/sheet'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation } from '@tanstack/react-query'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { validate as isUuid } from 'uuid'
import { toAgentThoughtItem } from '@/app/components/base/chat/agent-thought'
import Chat from '@/app/components/base/chat/chat'
import { AgentRosterResponseContent } from '@/app/components/base/chat/chat/answer/agent-roster-response-content'
import CopyIcon from '@/app/components/base/copy-icon'
import { getProcessedFilesFromResponse } from '@/app/components/base/file-uploader/utils'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { addFileInfos, sortAgentSorts } from '@/app/components/tools/utils'
import { ExternalTraceRow } from '@/app/components/workflow/run/external-trace-row'
import { useCallList } from '@/app/components/workflow/run/subagent-calls/use-call-logs'
import { toast } from '@/app/notifications'
import { matchesAgentLogTarget } from '@/features/logs/agent-log-location'
import { useVisibleAnswer } from '@/features/logs/use-visible-answer'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { getErrorMessage } from '@/utils/error-message'
import { toAgentMessageFileResponse } from '../../agent-thoughts'
import { getAgentLogTitle } from '../log-title'
import { useLinkedAgentLog } from '../use-linked-agent-log'
import { useLogMessages } from '../use-log-messages'
import { AgentLogAnswer } from './log-answer'
import { AgentLogCaller } from './log-caller'

// Jumping to a later page should not start trace requests for every skipped turn.
function VisibleTrace({ source }: { source: ExternalTraceSource }) {
  const { visible, observe } = useVisibleAnswer()
  return (
    <div ref={observe}>
      {visible && (
        <dl>
          <ExternalTraceRow source={source} />
        </dl>
      )}
    </div>
  )
}

export function AgentLogDetailPanel({
  agentId,
  log,
  targetMessageId,
  linkedPage,
}: {
  agentId: string
  log: Pick<
    AgentLogConversationItemResponse,
    'conversation_id' | 'is_sub_agent' | 'source' | 'title' | 'caller_agent_name'
  >
  targetMessageId?: string
  linkedPage?: { log?: AgentLogConversationItemResponse; timezone?: string; ready: boolean }
}) {
  const { t } = useTranslation(['agentV2', 'appLog', 'common'])
  const { t: tAgentV2 } = useTranslation(['agentV2', 'agentRoster'])
  const { formatTime } = useTimestamp()
  const feedbackMutation = useMutation(
    consoleQuery.agent.byAgentId.feedbacks.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const targetRef = useRef<HTMLDivElement>(null)
  const observeConversation = (content: HTMLDivElement | null) => {
    const viewport = content?.parentElement
    if (!content || !viewport) return

    // Earlier turns can expand after the bookmarked answer mounts as Markdown loads.
    // Follow that layout until the reader takes control of the conversation.
    const observer = new ResizeObserver(() =>
      targetRef.current?.scrollIntoView({ block: 'center' }),
    )
    observer.observe(content)
    const stop = () => observer.disconnect()
    viewport.addEventListener('wheel', stop, { passive: true })
    viewport.addEventListener('pointerdown', stop)
    viewport.addEventListener('keydown', stop)
    return () => {
      stop()
      viewport.removeEventListener('wheel', stop)
      viewport.removeEventListener('pointerdown', stop)
      viewport.removeEventListener('keydown', stop)
    }
  }
  const linked = targetMessageId !== undefined
  const invalid =
    linked &&
    ((!log.is_sub_agent && !isUuid(agentId)) ||
      !isUuid(log.conversation_id) ||
      !isUuid(targetMessageId))
  const params = { agent_id: agentId, conversation_id: log.conversation_id }
  const regular = useLogMessages(
    invalid ? undefined : params,
    log.source ? [log.source.id] : linked ? ['webapp'] : undefined,
    targetMessageId,
    linkedPage?.timezone,
  )
  // The location identifies an Agent App message, but not its invocation source.
  // Only try Preview after an exhaustive, successful regular lookup. The message
  // calls endpoint checks all three IDs and read access independently of the URL.
  const checkPreview =
    linked &&
    !log.is_sub_agent &&
    !invalid &&
    regular.messagesQuery.isSuccess &&
    !regular.messagesQuery.hasNextPage &&
    !regular.found
  const previewCalls = useCallList(
    checkPreview
      ? { kind: 'message', params: { ...params, message_id: targetMessageId } }
      : undefined,
  )
  const hasPreviewHandoff =
    checkPreview &&
    previewCalls.isSuccess &&
    !previewCalls.isRefetching &&
    !!previewCalls.data.pages[0]?.page?.items?.length
  const preview = useLogMessages(
    hasPreviewHandoff ? params : undefined,
    ['debugger'],
    targetMessageId,
    linkedPage?.timezone,
  )
  const { messagesQuery, messages, targetMessage, found, searching } = hasPreviewHandoff
    ? preview
    : regular
  const { fetchNextPage, hasNextPage } = messagesQuery
  const callerMessageId =
    log.is_sub_agent && messagesQuery.isSuccess && found
      ? (targetMessageId ?? messages[0]?.message_id)
      : undefined
  // Resolve the incoming delegation separately from message access. A direct
  // link cannot prove the selected message belongs to that target execution.
  const handoff = useCallList(
    callerMessageId
      ? {
          kind: 'native',
          params: { agent_id: agentId, source_call_id: callerMessageId },
        }
      : undefined,
  )
  const response = handoff.isSuccess ? handoff.data.pages[0] : undefined
  const verified =
    callerMessageId &&
    matchesAgentLogTarget(response?.target_execution, agentId, log.conversation_id, callerMessageId)
  const lookup = useLinkedAgentLog(
    verified ? response?.target_execution : undefined,
    targetMessage?.created_at,
    linkedPage?.ready && !linkedPage.log ? linkedPage.timezone : undefined,
  )
  const checkTarget = linked && !!callerMessageId
  const pending =
    !invalid &&
    (messagesQuery.isPending ||
      searching ||
      (checkTarget && handoff.isPending) ||
      (checkPreview && (previewCalls.isPending || previewCalls.isRefetching)))
  const error =
    (checkPreview ? previewCalls.error : null) ??
    messagesQuery.error ??
    (checkTarget ? handoff.error : null)
  const status = getHttpErrorStatus(error)
  const available = messagesQuery.isSuccess && found && (!checkTarget || verified)

  const chatList = formatAgentLogMessages({
    conversationId: log.conversation_id,
    formatLogTime: (value) =>
      formatTime(
        value,
        tAgentV2(($) => $['roster.dateTimeFormat'], { ns: 'agentRoster' }),
      ),
    messages: !available ? [] : checkPreview && targetMessage ? [targetMessage] : messages,
  })
  const handleFeedback: OnFeedback = async (messageId, feedback) => {
    try {
      await feedbackMutation.mutateAsync({
        params: { agent_id: agentId },
        body: {
          message_id: messageId,
          rating: feedback.rating,
          content: feedback.content,
        },
      })
    } catch (error) {
      toast.error(
        getErrorMessage(error) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
      )
      throw error
    }
  }

  const metadata = linkedPage?.log ?? lookup.row ?? log
  const canLinkCaller = verified && (!linked || (linkedPage?.ready && !lookup.unavailable))
  const panelTitle =
    getAgentLogTitle(metadata, tAgentV2) ||
    (!checkPreview && log.conversation_id) ||
    tAgentV2(($) => $['agentDetail.logs.title'])

  return (
    <>
      <SheetHeader>
        <SheetTitle className="sr-only">{panelTitle}</SheetTitle>
        <div className="system-xs-semibold-uppercase text-text-primary">
          {log.source?.type === 'workflow'
            ? tAgentV2(($) => $['agentDetail.logs.executionId'])
            : t(($) => $['detail.conversationId'], { ns: 'appLog' })}
        </div>
        <div className="flex min-w-0 items-center system-2xs-regular-uppercase text-text-secondary">
          <Tooltip>
            <TooltipTrigger render={<span className="truncate">{log.conversation_id}</span>} />
            <TooltipContent>{log.conversation_id}</TooltipContent>
          </Tooltip>
          <CopyIcon content={log.conversation_id} />
        </div>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      {available && callerMessageId && (
        <AgentLogCaller
          response={canLinkCaller ? response : undefined}
          messageId={callerMessageId}
          name={metadata.is_sub_agent ? metadata.caller_agent_name : undefined}
        />
      )}
      <div className="shrink-0 px-1 pt-1">
        <div className="rounded-t-xl bg-background-section-burn p-3 pb-2" />
      </div>
      <div className="mx-1 mb-1 min-h-0 flex-1 overflow-auto overscroll-contain rounded-b-xl bg-background-section-burn">
        {pending && <LoadingPlaceholder className="h-full" />}
        {error && (
          <div className="flex h-full items-center justify-center text-center system-sm-regular text-text-tertiary">
            {status === 403
              ? tAgentV2(($) => $['subagentCalls.permissionDenied'])
              : status === 404 || status === 410
                ? tAgentV2(($) => $['agentDetail.logs.empty'])
                : tAgentV2(($) => $['agentDetail.logs.loadFailed'])}
          </div>
        )}
        {!pending && !error && chatList.length === 0 && (
          <div className="flex h-full items-center justify-center text-center system-sm-regular text-text-tertiary">
            {t(($) => $['agentDetail.logs.empty'], { ns: 'agentV2' })}
          </div>
        )}
        {chatList.length > 0 && (
          <div ref={linked ? observeConversation : undefined} className="mb-4 pt-4">
            {!checkPreview && messagesQuery.hasPreviousPage && (
              <Button
                variant="ghost"
                size="sm"
                loading={messagesQuery.isFetchingPreviousPage}
                onClick={() => void messagesQuery.fetchPreviousPage()}
              >
                {t(($) => $['pagination.previous'], { ns: 'common' })}
              </Button>
            )}
            <Chat
              config={
                {
                  questionEditEnable: false,
                  show_thoughts: { enabled: true },
                  supportAnnotation: true,
                  supportFeedback: log.source?.type === 'webapp',
                } as ChatConfig
              }
              chatList={chatList}
              renderMessageFooter={(item) => {
                const source: ExternalTraceSource =
                  log.source?.type === 'workflow'
                    ? { kind: 'node', appId: log.source.app_id, nodeExecutionId: item.id }
                    : { kind: 'agent', agentId, messageId: item.id }
                return linked || messagesQuery.data?.pages.length !== 1 ? (
                  <VisibleTrace source={source} />
                ) : (
                  <dl>
                    <ExternalTraceRow source={source} />
                  </dl>
                )
              }}
              renderAgentContent={AgentRosterResponseContent}
              renderLogAnswer={
                log.source?.type === 'workflow'
                  ? undefined
                  : (item) => (
                      <AgentLogAnswer
                        agentId={agentId}
                        conversationId={log.conversation_id}
                        item={item}
                        delegated={log.is_sub_agent}
                        targetRef={item.id === targetMessageId ? targetRef : undefined}
                        previewCalls={checkPreview ? previewCalls : undefined}
                      />
                    )
              }
              noChatInput
              hideProcessDetail
              chatContainerInnerClassName="px-3"
              onFeedback={handleFeedback}
            />
            {!checkPreview && hasNextPage && (
              <Button
                variant="ghost"
                size="sm"
                loading={messagesQuery.isFetchingNextPage}
                onClick={() => void fetchNextPage()}
              >
                {tAgentV2(($) => $['roster.loadMore'], { ns: 'agentRoster' })}
              </Button>
            )}
          </div>
        )}
      </div>
    </>
  )
}

function formatAgentLogMessages({
  conversationId,
  formatLogTime,
  messages,
}: {
  conversationId: string
  formatLogTime: (value: number) => string
  messages: AgentLogMessageItemResponse[]
}) {
  const chatList: IChatItem[] = []

  messages.forEach((message) => {
    const userFeedback = message.feedbacks?.find((feedback) => feedback.from_source === 'user')
    const adminFeedback = message.feedbacks?.find((feedback) => feedback.from_source === 'admin')
    const messageFiles = message.message_files ?? []
    const questionFiles = getProcessedFilesFromResponse(
      messageFiles.filter((file) => file.belongs_to === 'user').map(toAgentMessageFileResponse),
    )
    const answerFiles = getProcessedFilesFromResponse(
      messageFiles
        .filter((file) => file.belongs_to === 'assistant')
        .map(toAgentMessageFileResponse),
    )
    chatList.push({
      id: `question-${message.id}`,
      content: message.query,
      isAnswer: false,
      message_files: questionFiles,
      parentMessageId: undefined,
    })
    chatList.push({
      id: message.message_id,
      content: message.answer || message.error || '',
      agent_thoughts: addFileInfos(
        sortAgentSorts(
          (message.agent_thoughts ?? []).map((thought) =>
            toAgentThoughtItem(thought, conversationId),
          ),
        ),
        getProcessedFilesFromResponse(messageFiles.map(toAgentMessageFileResponse)),
      ),
      message_files: answerFiles,
      conversationId,
      feedback: userFeedback,
      adminFeedback,
      feedbackDisabled: !message.feedback_enabled,
      input: {
        inputs: {
          query: message.query,
        },
        query: message.query,
      },
      isAnswer: true,
      log: [
        { role: 'user', text: message.query, files: questionFiles },
        { role: 'assistant', text: message.answer || message.error || '', files: answerFiles },
      ],
      more: {
        latency: message.latency.toFixed(2),
        time: formatLogTime(message.created_at ?? message.updated_at ?? 0),
        tokens: message.total_tokens,
      },
      parentMessageId: `question-${message.id}`,
    })
  })

  return chatList
}
