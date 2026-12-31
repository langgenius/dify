import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import type { MessageFileInput } from '../message-files'
import type { ChatConfig, ChatItem, ChatItemInTree } from '../types'
import type { InputForm, ThoughtItem } from './type'
import type { AudioPlayer } from '@/app/components/base/audio-btn/audio'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { Inputs } from '@/models/debug'
import type { Annotation } from '@/models/log'
import type {
  AgentThoughtEvent,
  IOnDataMoreInfo,
  StreamCallbacks,
  StreamSender,
} from '@/service/event-stream'
import type { VisionFile } from '@/types/app'
import type { FileResponse, ReasoningChunkResponse } from '@/types/workflow'
import findLast from 'es-toolkit/compat/findLast'
import findLastIndex from 'es-toolkit/compat/findLastIndex'
import uniqBy from 'es-toolkit/compat/uniqBy'
import { noop } from 'es-toolkit/function'
import { produce, setAutoFreeze } from 'immer'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation, useParams } from 'react-router'
import { v4 as uuidV4 } from 'uuid'
import { AudioPlayerManager } from '@/app/components/base/audio-btn/audio.player.manager'
import { settleChatflow, useChatflowStop } from '@/app/components/base/chat/use-chatflow-stop'
import {
  getProcessedFiles,
  getProcessedFilesFromResponse,
} from '@/app/components/base/file-uploader/utils'
import { isInstalledAppPath } from '@/app/components/explore/installed-app/routes'
import { addFileInfos, sortAgentSorts } from '@/app/components/tools/utils'
import { NodeRunningStatus, WorkflowRunningStatus } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import {
  captureAppAccessScope,
  hasAppAccessError,
  isAppAccessScopeCurrent,
} from '@/features/app-access-error/state'
import useTimestamp from '@/hooks/use-timestamp'
import { abortStoppedStream, streamEvents } from '@/service/event-stream'
import { isServerReportedStreamError } from '@/service/stream-error'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { workflowRunEventsRequest } from '@/service/workflow-events'
import { TransferMethod } from '@/types/app'
import { partitionMessageFiles, processMessageFile } from '../message-files'
import { getThreadMessages } from '../utils'
import { upsertWorkflowToolActivity } from '../workflow-agent-tool-activity'
import { isPendingAgentCall, readHistoryAgentCalls, stoppedAgentCalls } from './agent-call-history'
import {
  updateFilledHumanInputForm,
  updateHumanInputFormTimeout,
  updatePendingHumanInputForm,
} from './answer/human-input-content/form-state'
import { snapshotResponseItem } from './snapshot-response-item'
import { getProcessedInputs, processOpeningStatement } from './utils'

type GetAbortController = (abortController: AbortController) => void
type HistoryConversationMessage = {
  id: string
  answer?: string
  status?: string
  message?: { role: string; text: string; files?: FileEntity[] }[]
  message_files?: MessageFileInput[]
  agent_thoughts?: ThoughtItem[] | null
  retriever_resources?: ChatItem['citation']
  metadata?: {
    reasoning?: ChatItem['reasoningContent']
  }
  created_at?: number
  answer_tokens?: number
  message_tokens?: number
  provider_response_latency?: number
  workflow_run_id?: string
  feedback?: ChatItem['feedback']
  inputs?: unknown
  query?: string
}
type ConversationMessagesResponse = {
  data: HistoryConversationMessage[]
}
type SendCallback = {
  onGetConversationMessages?: (
    conversationId: string,
    getAbortController: GetAbortController,
  ) => Promise<unknown>
  onGetSuggestedQuestions?: (
    responseItemId: string,
    getAbortController: GetAbortController,
  ) => Promise<unknown>
  onConversationComplete?: (conversationId: string, workflowRunId?: string) => void
  onAnswerComplete?: (conversationId: string, tree: ChatItemInTree[]) => Promise<void>
  onUnhandledEvent?: StreamCallbacks['onUnhandledEvent']
  onSendSettled?: (hasError?: boolean) => void
  onNotifyError?: StreamCallbacks['onNotifyError']
  isPublicAPI?: boolean
}

type UseChatOptions = {
  isNewAgent?: boolean
  timezone?: string
}

type StreamingFileDefaults = {
  mimeType: string
  supportFileType: string
  filename: string
  transferMethod: TransferMethod
}

const getStreamingFileDefaults = (fileType: string): StreamingFileDefaults => {
  switch (fileType) {
    case 'image':
      return {
        mimeType: 'image/png',
        supportFileType: 'image',
        filename: 'generated_image.png',
        transferMethod: TransferMethod.remote_url,
      }
    case 'video':
      return {
        mimeType: 'video/mp4',
        supportFileType: 'video',
        filename: 'generated_video.mp4',
        transferMethod: TransferMethod.local_file,
      }
    case 'audio':
      return {
        mimeType: 'audio/mpeg',
        supportFileType: 'audio',
        filename: 'generated_audio.mp3',
        transferMethod: TransferMethod.local_file,
      }
    default:
      return {
        mimeType: 'application/octet-stream',
        supportFileType: fileType === 'custom' ? 'custom' : 'document',
        filename: `generated_${fileType}.bin`,
        transferMethod: TransferMethod.local_file,
      }
  }
}

/** Normalize SSE `message_file` payloads into display `FileEntity` objects while keeping legacy fallbacks. */
function normalizeStreamingFile(file: VisionFile): FileEntity {
  const defaults = getStreamingFileDefaults(file.type || 'image')

  if ('transferMethod' in file) {
    const baseFile = file as Partial<FileEntity>
    return {
      id: baseFile.id || '',
      type: baseFile.type || defaults.mimeType,
      transferMethod: baseFile.transferMethod || defaults.transferMethod,
      uploadedId: baseFile.uploadedId || baseFile.id || '',
      supportFileType: baseFile.supportFileType || defaults.supportFileType,
      progress: baseFile.progress ?? 100,
      name: baseFile.name || defaults.filename,
      url: baseFile.url,
      size: baseFile.size ?? 0,
    }
  }

  const processed = processMessageFile({
    id: file.id,
    filename: file.filename ?? undefined,
    size: file.size ?? undefined,
    url: file.url,
    upload_file_id: file.upload_file_id,
    type: defaults.supportFileType,
    mime_type: file.mime_type || defaults.mimeType,
    transfer_method: file.transfer_method || defaults.transferMethod,
  })

  return {
    ...processed,
    name: processed.name || defaults.filename,
  }
}

/** Upsert file metadata by ID while retaining the order files first arrived in. */
function mergeStreamingFiles(files: FileEntity[]): FileEntity[] {
  return Array.from(new Map(files.map((file) => [file.id, file])).values())
}

const isFallbackStreamingFilename = (name: string | undefined) =>
  !name || name === 'file' || /^generated_[^/]+\.[a-z0-9]+$/i.test(name)

const isGenericMimeType = (mimeType: string | undefined) =>
  !mimeType || mimeType === 'application/octet-stream'

/**
 * Preserve richer live filename/MIME/size while adopting freshly signed non-empty `url`
 * and backfilling missing placeholder fields (`uploadedId`, fallback filename/MIME/size) from `message_end.files`.
 */
function backfillLiveFileMetadata(existing: FileEntity, incoming: FileEntity): FileEntity {
  const nextName =
    isFallbackStreamingFilename(existing.name) && !isFallbackStreamingFilename(incoming.name)
      ? incoming.name
      : existing.name
  const shouldBackfillMime = isGenericMimeType(existing.type) && !isGenericMimeType(incoming.type)
  const nextType = shouldBackfillMime ? incoming.type : existing.type
  const nextSize = existing.size > 0 ? existing.size : incoming.size
  const nextUrl = incoming.url || existing.url
  const nextUploadedId =
    (!existing.uploadedId || existing.uploadedId === existing.id) && incoming.uploadedId
      ? incoming.uploadedId
      : existing.uploadedId
  const nextSupportFileType =
    shouldBackfillMime && incoming.supportFileType
      ? incoming.supportFileType
      : existing.supportFileType || incoming.supportFileType

  if (
    nextName === existing.name &&
    nextType === existing.type &&
    nextSize === existing.size &&
    nextUrl === existing.url &&
    nextUploadedId === existing.uploadedId &&
    nextSupportFileType === existing.supportFileType
  )
    return existing

  return {
    ...existing,
    name: nextName,
    type: nextType,
    size: nextSize,
    url: nextUrl,
    uploadedId: nextUploadedId,
    supportFileType: nextSupportFileType,
  }
}

function backfillFileList(
  files: FileEntity[] | undefined,
  incomingById: Map<string, FileEntity>,
): FileEntity[] | null {
  if (!files?.length) return null
  let changed = false
  const updated = files.map((existing) => {
    const incoming = incomingById.get(existing.id)
    if (!incoming) return existing
    const merged = backfillLiveFileMetadata(existing, incoming)
    if (merged !== existing) changed = true
    return merged
  })
  return changed ? updated : null
}

/**
 * Merge `message_end.files` without duplicating attachments already shown via live `message_file` events.
 * Live attachments stay in `message_files` / `agent_thoughts[i].message_files` (with in-place URL refresh
 * and metadata backfill), while only unseen file IDs are appended to `responseItem.allFiles`.
 */
function mergeMessageEndFiles(
  responseItem: ChatItemInTree,
  files: FileResponse[] | undefined,
  isNewAgent: boolean | undefined,
) {
  const processedFiles = getProcessedFilesFromResponse(files || [])
  const liveFileIds = new Set<string>()
  for (const file of responseItem.message_files ?? []) liveFileIds.add(file.id)
  for (const thought of responseItem.agent_thoughts ?? []) {
    for (const file of thought.message_files ?? []) liveFileIds.add(file.id)
  }

  const incomingById = new Map<string, FileEntity>()
  const unseenFiles: FileEntity[] = []
  for (const file of processedFiles) {
    if (liveFileIds.has(file.id)) incomingById.set(file.id, file)
    else unseenFiles.push(file)
  }

  if (incomingById.size > 0) {
    const updatedMessageFiles = backfillFileList(responseItem.message_files, incomingById)
    if (updatedMessageFiles) responseItem.message_files = updatedMessageFiles

    for (const thought of responseItem.agent_thoughts ?? []) {
      const updatedThoughtFiles = backfillFileList(thought.message_files, incomingById)
      if (updatedThoughtFiles) {
        thought.message_files = updatedThoughtFiles
        syncAgentResponseThoughtPart(responseItem, thought, isNewAgent)
      }
    }
  }

  responseItem.allFiles = uniqBy([...(responseItem.allFiles || []), ...unseenFiles], 'id')
}

/** Normalize SSE file IDs before a thought enters the display state. */
function mergeStreamingThought(
  currentThought: ThoughtItem | undefined,
  nextThought: AgentThoughtEvent,
): ThoughtItem {
  // SSE uses message_files for IDs; history uses files, and the UI keeps resolved objects.
  const streamedFileIds = (nextThought.message_files ?? []).filter(
    (file): file is string => typeof file === 'string',
  )
  return {
    ...nextThought,
    files: Array.from(
      new Set([...(currentThought?.files ?? []), ...(nextThought.files ?? []), ...streamedFileIds]),
    ),
    message_files: currentThought?.message_files ?? [],
  }
}

// A tool result streams in under the id of the thought that made the call. With parallel tool
// calls that thought is not always the last one, so it is looked up by id from the end.
function upsertStreamingThought(
  responseItem: ChatItemInTree,
  thought: AgentThoughtEvent,
  isNewAgent: boolean | undefined,
) {
  const thoughts = responseItem.agent_thoughts ?? (responseItem.agent_thoughts = [])
  const index = findLastIndex(thoughts, (item) => item.id === thought.id)
  const mergedThought = mergeStreamingThought(thoughts[index], thought)
  if (index >= 0) thoughts[index] = mergedThought
  else thoughts.push(mergedThought)

  // A file may have arrived before its owning thought's IDs, so reclaim it from
  // the answer or a different tool that received it through the legacy fallback.
  if (mergedThought.files?.length) {
    const ownedFileIds = new Set(mergedThought.files)
    const fallbackFiles = mergeStreamingFiles(
      [
        ...(responseItem.message_files ?? []),
        ...thoughts.flatMap((item) => (item === mergedThought ? [] : (item.message_files ?? []))),
      ].filter((file) => ownedFileIds.has(file.id)),
    )
    for (const file of fallbackFiles) attachStreamingFile(responseItem, file, isNewAgent)
  }
  syncAgentResponseThoughtPart(responseItem, mergedThought, isNewAgent)
}

/** Route a resolved SSE attachment to its declared owner, with the legacy last-thought fallback. */
function attachStreamingFile(
  responseItem: ChatItemInTree,
  file: FileEntity,
  isNewAgent: boolean | undefined,
) {
  const thoughts = responseItem.agent_thoughts ?? []
  const targetThought =
    findLast(thoughts, (thought) => thought.files?.includes(file.id)) ?? thoughts.at(-1)
  if (!targetThought) {
    responseItem.message_files = mergeStreamingFiles([...(responseItem.message_files ?? []), file])
    return
  }

  for (const thought of thoughts) {
    if (thought === targetThought) {
      thought.message_files = mergeStreamingFiles([...(thought.message_files ?? []), file])
      syncAgentResponseThoughtPart(responseItem, thought, isNewAgent)
    } else if (thought.message_files?.some((item) => item.id === file.id)) {
      thought.message_files = thought.message_files.filter((item) => item.id !== file.id)
      syncAgentResponseThoughtPart(responseItem, thought, isNewAgent)
    }
  }
  if (responseItem.message_files?.some((item) => item.id === file.id))
    responseItem.message_files = responseItem.message_files.filter((item) => item.id !== file.id)
}

function syncAgentResponseThoughtPart(
  responseItem: ChatItemInTree,
  thought: ThoughtItem,
  isNewAgent: boolean | undefined,
) {
  if (
    isNewAgent ||
    responseItem.agent_response_parts?.some(
      (part) => part.type === 'thought' && part.thought.id === thought.id,
    )
  )
    upsertAgentResponseThoughtPart(responseItem, thought)
}

function appendAgentResponseMessagePart(responseItem: ChatItemInTree, message: string) {
  if (!responseItem.agent_response_parts) responseItem.agent_response_parts = []

  const lastPart = responseItem.agent_response_parts.at(-1)
  if (lastPart?.type === 'message') {
    lastPart.content += message
  } else {
    responseItem.agent_response_parts.push({
      type: 'message',
      content: message,
    })
  }
}

function upsertAgentResponseThoughtPart(responseItem: ChatItemInTree, thought: ThoughtItem) {
  if (!responseItem.agent_response_parts) responseItem.agent_response_parts = []

  const partIndex = responseItem.agent_response_parts.findIndex(
    (part) => part.type === 'thought' && part.thought.id === thought.id,
  )
  if (partIndex > -1) {
    responseItem.agent_response_parts[partIndex] = {
      type: 'thought',
      thought,
    }
    return
  }

  responseItem.agent_response_parts.push({
    type: 'thought',
    thought,
  })
}

function upsertAgentCall(responseItem: ChatItemInTree, call: ConsoleCallLogDetail) {
  const calls = responseItem.agent_calls ?? []
  const currentIndex = calls.findIndex((item) => item.call_id === call.call_id)
  if (currentIndex === -1) {
    responseItem.agent_calls = [...calls, call]
  } else {
    // The stream sends the latest call snapshot but only the messages added after its cursor.
    const currentMessages = calls[currentIndex]?.messages ?? []
    const messages = new Map(currentMessages.map((message) => [message.sequence, message]))
    for (const message of call.messages ?? []) messages.set(message.sequence, message)

    const updatedCalls = [...calls]
    updatedCalls[currentIndex] = {
      ...call,
      messages: [...messages.values()].sort((a, b) => a.sequence - b.sequence),
    }
    responseItem.agent_calls = updatedCalls
  }

  const parts = responseItem.agent_response_parts ?? []
  if (!parts.some((part) => part.type === 'agent_call' && part.callId === call.call_id)) {
    responseItem.agent_response_parts = [...parts, { type: 'agent_call', callId: call.call_id }]
  }
}

/** Resolve persisted thought file IDs to the same display-ready attachments as answer files. */
function getHistoryAgentThoughts(
  responseItem: HistoryConversationMessage,
  processedFiles: FileEntity[],
) {
  if (!Array.isArray(responseItem.agent_thoughts)) return []

  return addFileInfos(sortAgentSorts(responseItem.agent_thoughts), processedFiles)
}

function isHistoryConversationMessage(value: unknown): value is HistoryConversationMessage {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as { id?: unknown }).id === 'string'
  )
}

function getConversationMessagesData(response: unknown): ConversationMessagesResponse['data'] {
  if (typeof response !== 'object' || response === null) return []

  const data = (response as { data?: unknown }).data
  return Array.isArray(data) ? data.filter(isHistoryConversationMessage) : []
}

function hasPendingAgentHistory(
  message: HistoryConversationMessage | undefined,
  streamedThoughts: ThoughtItem[] | undefined,
) {
  if (!message) return true
  const thoughts = Array.isArray(message.agent_thoughts) ? message.agent_thoughts : []
  const isPending = (thought: ThoughtItem) =>
    thought.tool_activity?.status === 'started' || thought.tool_activity?.status === 'running'

  return (
    thoughts.some(isPending) ||
    (streamedThoughts ?? []).some(
      (streamed) =>
        streamed.tool_activity &&
        !thoughts.some(
          (thought) => thought.id === streamed.id && thought.tool_activity && !isPending(thought),
        ),
    )
  )
}

function abortWorkflowEventsRequest(abortController: AbortController | null) {
  abortController?.abort(new DOMException('The user aborted a request.', 'AbortError'))
}

const emptyChatTree: ChatItemInTree[] = []

export const useChat = (
  config?: ChatConfig,
  formSettings?: {
    inputs: Inputs
    inputsForm: InputForm[]
  },
  history?: ChatItemInTree[],
  stopChat?: (taskId: string) => void | Promise<unknown>,
  clearChatList?: boolean,
  clearChatListCallback?: (state: boolean) => void,
  initialConversationId?: string,
  options: UseChatOptions = {},
) => {
  const { t } = useTranslation(['appDebug', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const { formatTime } = useTimestamp({ timezone: options.timezone })
  const conversationIdRef = useRef(initialConversationId ?? '')
  const initialConversationIdRef = useRef(initialConversationId ?? '')
  const hasStopRespondedRef = useRef(false)
  const { requestStop, awaitTerminalFrame, cancelReplay, retire } = useChatflowStop()
  const publicWorkflowRef = useRef<StreamCallbacks['onWorkflowFinished']>(undefined)
  const activeResponseRef = useRef<ChatItem | null>(null)
  const [isResponding, setIsResponding] = useState(false)
  const isRespondingRef = useRef(false)
  const taskIdRef = useRef('')
  const stopPendingRef = useRef<number | null>(null)
  const completeStoppedAgentRef = useRef<(() => Promise<void>) | null>(null)
  const pausedStateRef = useRef(false)
  const [suggestedQuestions, setSuggestedQuestions] = useState<string[]>([])
  const conversationMessagesAbortControllerRef = useRef<AbortController | null>(null)
  const suggestedQuestionsAbortControllerRef = useRef<AbortController | null>(null)
  const workflowEventsAbortControllerRef = useRef<AbortController | null>(null)
  const pausedWorkflowEventsAbortControllerRef = useRef<AbortController | null>(null)
  const pausedWorkflowEventsRef = useRef<{
    workflowRunId: string
    options: StreamCallbacks
  } | null>(null)
  const workflowEventsSubscriptionActiveRef = useRef(false)
  const workflowEventsSubscriptionRunIdRef = useRef<string | null>(null)
  const workflowEventsSubscriptionGenerationRef = useRef(0)
  const workflowRequestGenerationRef = useRef(0)
  const workflowEventsReadyRef = useRef(false)
  const workflowPauseConfirmedRef = useRef(false)
  const workflowEventsReadyWaitersRef = useRef<
    Array<{
      workflowRunId: string | null
      resolve: (isReady: boolean) => void
    }>
  >([])
  const startWorkflowEventsSubscriptionRef = useRef<
    ((workflowRunId: string, options: StreamCallbacks) => void) | null
  >(null)
  const params = useParams<{ appId?: string; token?: string }>()
  const { pathname } = useLocation()

  const prevChatTree = history?.length ? history : emptyChatTree
  const [localChatTree, setLocalChatTree] = useState<ChatItemInTree[]>()
  const chatTree = localChatTree ?? prevChatTree
  const chatTreeRef = useRef<ChatItemInTree[] | undefined>(undefined)
  const setChatTree = useCallback((tree: ChatItemInTree[]) => {
    chatTreeRef.current = tree
    setLocalChatTree(tree)
  }, [])
  const [targetMessageId, setTargetMessageId] = useState<string>()
  const threadMessages = useMemo(
    () => getThreadMessages(chatTree, targetMessageId),
    [chatTree, targetMessageId],
  )

  const getIntroduction = useCallback(
    (str: string) => {
      return processOpeningStatement(
        str,
        formSettings?.inputs || {},
        formSettings?.inputsForm || [],
      )
    },
    [formSettings?.inputs, formSettings?.inputsForm],
  )

  const processedOpeningContent = config?.opening_statement
    ? getIntroduction(config.opening_statement)
    : undefined
  const processedSuggestionsKey = config?.suggested_questions
    ? JSON.stringify(config.suggested_questions.map((q) => getIntroduction(q)))
    : undefined

  const openingStatementItem = useMemo<ChatItemInTree | null>(() => {
    if (!processedOpeningContent) return null
    return {
      id: 'opening-statement',
      content: processedOpeningContent,
      isAnswer: true,
      isOpeningStatement: true,
      suggestedQuestions: processedSuggestionsKey
        ? (JSON.parse(processedSuggestionsKey) as string[])
        : undefined,
    }
  }, [processedOpeningContent, processedSuggestionsKey])

  const threadOpener = useMemo(
    () => threadMessages.find((item) => item.isOpeningStatement) ?? null,
    [threadMessages],
  )

  const mergedOpeningItem = useMemo<ChatItemInTree | null>(() => {
    if (!threadOpener || !openingStatementItem) return null
    return {
      ...threadOpener,
      content: openingStatementItem.content,
      suggestedQuestions: openingStatementItem.suggestedQuestions,
    }
  }, [threadOpener, openingStatementItem])

  /** Final chat list that will be rendered */
  const chatList = useMemo(() => {
    const ret = [...threadMessages]
    if (openingStatementItem) {
      const index = threadMessages.findIndex((item) => item.isOpeningStatement)
      if (index > -1 && mergedOpeningItem) ret[index] = mergedOpeningItem
      else if (index === -1) ret.unshift(openingStatementItem)
    }
    return ret
  }, [threadMessages, openingStatementItem, mergedOpeningItem])

  useEffect(() => {
    setAutoFreeze(false)
    return () => {
      setAutoFreeze(true)
    }
  }, [])

  useEffect(() => {
    const nextConversationId = initialConversationId ?? ''
    initialConversationIdRef.current = nextConversationId
    conversationIdRef.current = nextConversationId
  }, [initialConversationId])

  /** Find the target node by bfs and then operate on it */
  const produceChatTreeNode = useCallback(
    (targetId: string, operation: (node: ChatItemInTree) => void) => {
      return produce(chatTreeRef.current ?? prevChatTree, (draft) => {
        const queue: ChatItemInTree[] = [...draft]
        while (queue.length > 0) {
          const current = queue.shift()!
          if (current.id === targetId) {
            operation(current)
            break
          }
          if (current.children) queue.push(...current.children)
        }
      })
    },
    [prevChatTree],
  )

  type UpdateChatTreeNode = {
    (id: string, fields: Partial<ChatItemInTree>): void
    (id: string, update: (node: ChatItemInTree) => void): void
  }

  const updateChatTreeNode: UpdateChatTreeNode = useCallback(
    (id: string, fieldsOrUpdate: Partial<ChatItemInTree> | ((node: ChatItemInTree) => void)) => {
      const nextState = produceChatTreeNode(id, (node) => {
        if (typeof fieldsOrUpdate === 'function') {
          fieldsOrUpdate(node)
        } else {
          Object.keys(fieldsOrUpdate).forEach((key) => {
            ;(node as any)[key] = (fieldsOrUpdate as any)[key]
          })
        }
      })
      setChatTree(nextState)
    },
    [produceChatTreeNode, setChatTree],
  )

  const handleResponding = useCallback((isResponding: boolean) => {
    setIsResponding(isResponding)
    isRespondingRef.current = isResponding
  }, [])

  const resolveWorkflowEventsReadyWaiters = useCallback((isReady: boolean) => {
    const waiters = workflowEventsReadyWaitersRef.current.splice(0)
    waiters.forEach(({ resolve }) => resolve(isReady))
  }, [])

  const bindWorkflowEventsReadyWaiters = useCallback((workflowRunId: string) => {
    workflowEventsReadyWaitersRef.current = workflowEventsReadyWaitersRef.current.filter(
      (waiter) => {
        if (waiter.workflowRunId && waiter.workflowRunId !== workflowRunId) {
          waiter.resolve(false)
          return false
        }

        waiter.workflowRunId = workflowRunId
        return true
      },
    )
  }, [])

  const markWorkflowEventsPending = useCallback(() => {
    workflowEventsReadyRef.current = false
  }, [])

  const startWorkflowEventsSubscription = useCallback(
    (workflowRunId: string, options: StreamCallbacks) => {
      const generation = ++workflowEventsSubscriptionGenerationRef.current
      abortWorkflowEventsRequest(pausedWorkflowEventsAbortControllerRef.current)
      pausedWorkflowEventsAbortControllerRef.current = null
      pausedWorkflowEventsRef.current = { workflowRunId, options }
      bindWorkflowEventsReadyWaiters(workflowRunId)
      workflowEventsSubscriptionActiveRef.current = true
      workflowEventsSubscriptionRunIdRef.current = workflowRunId
      markWorkflowEventsPending()

      let hasWorkflowFinished = false
      const releaseSubscription = () => {
        if (generation !== workflowEventsSubscriptionGenerationRef.current) return false

        workflowEventsSubscriptionActiveRef.current = false
        workflowEventsSubscriptionRunIdRef.current = null
        pausedWorkflowEventsAbortControllerRef.current = null
        return true
      }
      const subscriptionOptions: StreamCallbacks = {
        ...options,
        getAbortController: (abortController) => {
          if (generation !== workflowEventsSubscriptionGenerationRef.current) {
            abortWorkflowEventsRequest(abortController)
            return
          }
          pausedWorkflowEventsAbortControllerRef.current = abortController
        },
        onHumanInputRequired: (event) => {
          if (generation !== workflowEventsSubscriptionGenerationRef.current) return
          options.onHumanInputRequired?.(event)
        },
        onWorkflowFinished: (event) => {
          if (generation !== workflowEventsSubscriptionGenerationRef.current) return
          hasWorkflowFinished = true
          options.onWorkflowFinished?.(event)
        },
        onWorkflowPaused: (event) => {
          if (generation !== workflowEventsSubscriptionGenerationRef.current) return

          options.onWorkflowPaused?.(event)
          workflowEventsReadyRef.current = true
          resolveWorkflowEventsReadyWaiters(true)
        },
        onError: (...args) => {
          if (!releaseSubscription()) return

          markWorkflowEventsPending()
          resolveWorkflowEventsReadyWaiters(false)
          options.onError?.(...args)
        },
        async onCompleted(hasError?: boolean, errorMessage?: string) {
          if (!releaseSubscription()) return

          markWorkflowEventsPending()
          if (!hasWorkflowFinished) {
            if (hasError) {
              resolveWorkflowEventsReadyWaiters(false)
              await options.onCompleted?.(hasError, errorMessage)
            } else {
              resolveWorkflowEventsReadyWaiters(false)
              if (!workflowPauseConfirmedRef.current)
                startWorkflowEventsSubscriptionRef.current?.(workflowRunId, options)
            }
            return
          }

          workflowPauseConfirmedRef.current = false
          pausedWorkflowEventsRef.current = null
          resolveWorkflowEventsReadyWaiters(false)
          await options.onCompleted?.(hasError, errorMessage)
        },
      }

      streamEvents(
        workflowRunEventsRequest(workflowRunId, { isPublicAPI: options.isPublicAPI }),
        subscriptionOptions,
      )
    },
    [bindWorkflowEventsReadyWaiters, markWorkflowEventsPending, resolveWorkflowEventsReadyWaiters],
  )
  useEffect(() => {
    startWorkflowEventsSubscriptionRef.current = startWorkflowEventsSubscription
  }, [startWorkflowEventsSubscription])

  const ensureWorkflowEventsSubscription = useCallback(
    (workflowRunId: string, options: StreamCallbacks) => {
      pausedWorkflowEventsRef.current = { workflowRunId, options }
      if (
        workflowEventsSubscriptionActiveRef.current &&
        workflowEventsSubscriptionRunIdRef.current === workflowRunId
      )
        return

      startWorkflowEventsSubscription(workflowRunId, options)
    },
    [startWorkflowEventsSubscription],
  )

  const prepareHumanInputSubmission = useCallback(async () => {
    if (workflowEventsReadyRef.current) {
      workflowPauseConfirmedRef.current = false
      return true
    }

    const isReady = await new Promise<boolean>((resolve) => {
      const pausedWorkflowEvents = pausedWorkflowEventsRef.current
      workflowEventsReadyWaitersRef.current.push({
        workflowRunId: pausedWorkflowEvents?.workflowRunId ?? null,
        resolve,
      })
      if (
        pausedWorkflowEvents &&
        workflowPauseConfirmedRef.current &&
        !workflowEventsSubscriptionActiveRef.current
      ) {
        startWorkflowEventsSubscription(
          pausedWorkflowEvents.workflowRunId,
          pausedWorkflowEvents.options,
        )
      }
    })
    if (isReady) {
      workflowPauseConfirmedRef.current = false
    }
    return isReady
  }, [startWorkflowEventsSubscription])

  const resetWorkflowEventsSubscription = useCallback(() => {
    retire()
    // Leaving a conversation retires the local stream even if its stop receipt never arrives.
    abortStoppedStream(workflowEventsAbortControllerRef.current)
    workflowEventsAbortControllerRef.current = null
    workflowRequestGenerationRef.current += 1
    workflowEventsSubscriptionGenerationRef.current += 1
    workflowEventsSubscriptionActiveRef.current = false
    workflowEventsSubscriptionRunIdRef.current = null
    workflowEventsReadyRef.current = false
    workflowPauseConfirmedRef.current = false
    pausedWorkflowEventsRef.current = null
    abortWorkflowEventsRequest(pausedWorkflowEventsAbortControllerRef.current)
    pausedWorkflowEventsAbortControllerRef.current = null
    resolveWorkflowEventsReadyWaiters(false)
  }, [resolveWorkflowEventsReadyWaiters, retire])

  useEffect(() => resetWorkflowEventsSubscription, [resetWorkflowEventsSubscription])

  const stopLocalResponse = useCallback(
    (preserveAgentRequest = false) => {
      hasStopRespondedRef.current = true
      handleResponding(false)
      if (!preserveAgentRequest) conversationMessagesAbortControllerRef.current?.abort()
      if (suggestedQuestionsAbortControllerRef.current)
        suggestedQuestionsAbortControllerRef.current.abort()
      if (preserveAgentRequest) abortStoppedStream(workflowEventsAbortControllerRef.current)
      else resetWorkflowEventsSubscription()
    },
    [handleResponding, resetWorkflowEventsSubscription],
  )

  const handleStop = useCallback(async () => {
    const preserveAgentRequest = !!options.isNewAgent && isRespondingRef.current
    const stoppedStream = conversationMessagesAbortControllerRef.current
    const completeStoppedAgent = completeStoppedAgentRef.current
    if (options.isNewAgent && isRespondingRef.current) {
      const generation = workflowRequestGenerationRef.current
      if (stopPendingRef.current === generation) return
      const taskId = taskIdRef.current
      if (!stopChat || !taskId) {
        toast.error(
          `${t(($) => $['operation.stopResponding'], { ns: 'appDebug' })}: ${t(($) => $['api.actionFailed'], { ns: 'common' })}`,
        )
        return
      }
      stopPendingRef.current = generation
      try {
        await stopChat(taskId)
      } catch (error) {
        toast.error(
          `${t(($) => $['operation.stopResponding'], { ns: 'appDebug' })}: ${describeRequestError(
            error,
            t(($) => $['api.actionFailed'], { ns: 'common' }),
          )}`,
        )
        return
      } finally {
        if (stopPendingRef.current === generation) stopPendingRef.current = null
      }
      if (generation !== workflowRequestGenerationRef.current) return
    }
    const response = activeResponseRef.current ?? chatList.at(-1)
    const runningChatflow =
      !options.isNewAgent &&
      isRespondingRef.current &&
      response?.workflowProcess?.status === WorkflowRunningStatus.Running
    const taskId = taskIdRef.current
    if (
      runningChatflow &&
      response.workflow_run_id &&
      stopChat &&
      taskId &&
      !pausedStateRef.current
    ) {
      if (
        !(await requestStop(stopChat, taskId, reportRequestError)) ||
        taskIdRef.current !== taskId
      )
        return
      hasStopRespondedRef.current = true
      taskIdRef.current = ''
      handleResponding(false)
      if (activeResponseRef.current) settleChatflow(activeResponseRef.current)
      updateChatTreeNode(response.id, (item) => settleChatflow(item))
      awaitTerminalFrame(
        pausedWorkflowEventsAbortControllerRef.current ?? workflowEventsAbortControllerRef.current,
        response.workflow_run_id,
        true,
        publicWorkflowRef.current,
      )
      return true
    }
    if (!options.isNewAgent && stopChat && taskId && !pausedStateRef.current) {
      void (async () => {
        try {
          await stopChat(taskId)
        } catch (error) {
          // Plain chat has no workflow to reconcile. Stop locally and report the failure.
          reportRequestError(error)
        }
      })()
    }
    if (runningChatflow) {
      if (activeResponseRef.current) settleChatflow(activeResponseRef.current)
      updateChatTreeNode(response.id, (item) => settleChatflow(item))
    }
    stopLocalResponse(preserveAgentRequest)
    if (preserveAgentRequest) {
      stoppedStream?.abort()
      await completeStoppedAgent?.()
    }
    return true
  }, [
    awaitTerminalFrame,
    requestStop,
    chatList,
    handleResponding,
    stopChat,
    stopLocalResponse,
    options.isNewAgent,
    t,
    describeRequestError,
    updateChatTreeNode,
  ])

  const handleRestart = useCallback(
    (cb?: () => void) => {
      conversationIdRef.current = initialConversationIdRef.current
      taskIdRef.current = ''
      stopLocalResponse()
      setChatTree([])
      setSuggestedQuestions([])
      cb?.()
    },
    [setChatTree, stopLocalResponse],
  )

  const createAudioPlayerManager = useCallback(() => {
    let ttsUrl = ''
    let ttsIsPublic = false
    if (params.token) {
      ttsUrl = '/text-to-audio'
      ttsIsPublic = true
    } else if (params.appId) {
      if (isInstalledAppPath(pathname)) ttsUrl = `/installed-apps/${params.appId}/text-to-audio`
      else ttsUrl = `/apps/${params.appId}/text-to-audio`
    }

    let player: AudioPlayer | null = null
    const getOrCreatePlayer = () => {
      if (!player)
        player = AudioPlayerManager.getInstance().getAudioPlayer(
          ttsUrl,
          ttsIsPublic,
          uuidV4(),
          'none',
          'none',
          noop,
        )

      return player
    }

    return getOrCreatePlayer
  }, [params.token, params.appId, pathname])

  const handleResume = useCallback(
    async (
      messageId: string,
      workflowRunId: string,
      {
        onGetSuggestedQuestions,
        onConversationComplete,
        onAnswerComplete,
        onSendSettled,
        onNotifyError,
        isPublicAPI,
      }: SendCallback,
    ) => {
      const hasActiveSubscription =
        workflowEventsSubscriptionActiveRef.current &&
        workflowEventsSubscriptionRunIdRef.current === workflowRunId
      const requestGeneration = hasActiveSubscription
        ? workflowRequestGenerationRef.current
        : ++workflowRequestGenerationRef.current
      if (!hasActiveSubscription) {
        retire()
        workflowEventsAbortControllerRef.current?.abort()
        workflowEventsAbortControllerRef.current = null
      }
      const getOrCreatePlayer = createAudioPlayerManager()
      let hasSettled = false
      let workflowStopped = false
      const settleSend = (hasError?: boolean) => {
        if (hasSettled) return

        hasSettled = true
        onSendSettled?.(hasError)
      }
      activeResponseRef.current = null
      const otherOptions: StreamCallbacks = {
        isPublicAPI,
        onNotifyError,
        getAbortController: (abortController) => {
          workflowEventsAbortControllerRef.current = abortController
        },
        onData: (
          message: string,
          isFirstMessage: boolean,
          { event, conversationId: newConversationId, messageId, taskId }: IOnDataMoreInfo,
        ) => {
          updateChatTreeNode(messageId, (responseItem) => {
            const agentThoughts = responseItem.agent_thoughts ?? []
            if (hasStopRespondedRef.current) return
            const isNewAgentMessage =
              options.isNewAgent && (event === 'agent_message' || event === 'message')
            if (isNewAgentMessage) {
              appendAgentResponseMessagePart(responseItem, message)
            } else if (!agentThoughts.length || options.isNewAgent) {
              responseItem.content = responseItem.content + message
            } else {
              const lastThought = agentThoughts[agentThoughts.length - 1]
              if (lastThought) lastThought.thought = lastThought.thought + message
            }
            if (messageId) responseItem.id = messageId
          })

          if (isFirstMessage && newConversationId) conversationIdRef.current = newConversationId

          if (taskId) taskIdRef.current = taskId
        },
        onReasoning: ({ data: reasoningData }: ReasoningChunkResponse) => {
          const { message_id, reasoning, node_id, is_final } = reasoningData
          updateChatTreeNode(message_id, (responseItem) => {
            const reasoningContent =
              responseItem.reasoningContent || (responseItem.reasoningContent = {})
            const key = node_id || '_'
            if (reasoning) reasoningContent[key] = (reasoningContent[key] || '') + reasoning
            if (is_final) responseItem.reasoningFinished = true
          })
        },
        async onCompleted(hasError?: boolean) {
          if (hasSettled || requestGeneration !== workflowRequestGenerationRef.current) return

          handleResponding(false)

          try {
            if (hasError) return

            if (onAnswerComplete && chatTreeRef.current)
              await onAnswerComplete(conversationIdRef.current, chatTreeRef.current)

            if (onConversationComplete)
              onConversationComplete(conversationIdRef.current, workflowRunId)

            if (
              config?.suggested_questions_after_answer?.enabled &&
              !workflowStopped &&
              !hasStopRespondedRef.current &&
              onGetSuggestedQuestions
            ) {
              try {
                const { data }: any = await onGetSuggestedQuestions(
                  messageId,
                  (newAbortController) =>
                    (suggestedQuestionsAbortControllerRef.current = newAbortController),
                )
                setSuggestedQuestions(data)
              } catch (error) {
                reportRequestError(error)
                setSuggestedQuestions([])
              }
            }
          } finally {
            settleSend(hasError)
          }
        },
        onFile(file) {
          const convertedFile = normalizeStreamingFile(file)
          updateChatTreeNode(messageId, (responseItem) => {
            attachStreamingFile(responseItem, convertedFile, options.isNewAgent)
          })
        },
        onThought(thought) {
          updateChatTreeNode(messageId, (responseItem) => {
            if (thought.message_id) responseItem.id = thought.message_id
            if (thought.conversation_id) responseItem.conversationId = thought.conversation_id

            upsertStreamingThought(responseItem, thought, options.isNewAgent)
          })
        },
        onAgentLog(agentLog) {
          if (requestGeneration !== workflowRequestGenerationRef.current) return
          updateChatTreeNode(messageId, (responseItem) => {
            upsertWorkflowToolActivity(responseItem, agentLog.data)
          })
        },
        onAgentCall({ conversation_id, message_id, task_id, data: call }) {
          if (!options.isNewAgent || requestGeneration !== workflowRequestGenerationRef.current)
            return

          if (conversation_id) conversationIdRef.current = conversation_id
          if (task_id) taskIdRef.current = task_id
          updateChatTreeNode(messageId, (responseItem) => {
            if (message_id) responseItem.id = message_id
            if (conversation_id) responseItem.conversationId = conversation_id
            upsertAgentCall(responseItem, call)
          })
        },
        onMessageEnd: (messageEnd) => {
          if (options.isNewAgent && messageEnd.conversation_id)
            conversationIdRef.current = messageEnd.conversation_id
          updateChatTreeNode(messageId, (responseItem) => {
            if (messageEnd.metadata?.annotation_reply) {
              responseItem.annotation = {
                id: messageEnd.metadata.annotation_reply.id,
                authorName: messageEnd.metadata.annotation_reply.account.name,
              }
              return
            }
            responseItem.citation = messageEnd.metadata?.retriever_resources || []
            mergeMessageEndFiles(responseItem, messageEnd.files, options.isNewAgent)
          })
        },
        onMessageReplace: (messageReplace) => {
          updateChatTreeNode(messageId, (responseItem) => {
            responseItem.content = messageReplace.answer
          })
        },
        onError() {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          handleResponding(false)
          settleSend(true)
        },
        onWorkflowStarted: ({ workflow_run_id, task_id }) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          handleResponding(true)
          hasStopRespondedRef.current = false
          updateChatTreeNode(messageId, (responseItem) => {
            taskIdRef.current = task_id
            responseItem.workflow_run_id = workflow_run_id
            if (responseItem.workflowProcess && responseItem.workflowProcess.tracing.length > 0) {
              responseItem.workflowProcess = {
                ...responseItem.workflowProcess,
                status: WorkflowRunningStatus.Running,
                error: undefined,
                pauseReasons: undefined,
              }
            } else {
              responseItem.workflowProcess = {
                status: WorkflowRunningStatus.Running,
                tracing: [],
              }
            }
          })
        },
        onWorkflowFinished: ({ data: workflowFinishedData }) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return
          cancelReplay()

          pausedStateRef.current = false
          workflowStopped = workflowFinishedData.status === WorkflowRunningStatus.Stopped
          updateChatTreeNode(messageId, (responseItem) => {
            settleChatflow(responseItem, workflowFinishedData)
          })
        },
        onIterationStart: ({ data: iterationStartedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess) return
            if (!responseItem.workflowProcess.tracing) responseItem.workflowProcess.tracing = []
            responseItem.workflowProcess.tracing.push({
              ...iterationStartedData,
              status: WorkflowRunningStatus.Running,
            })
          })
        },
        onIterationFinish: ({ data: iterationFinishedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess?.tracing) return
            const tracing = responseItem.workflowProcess.tracing
            const iterationIndex = tracing.findIndex(
              (item) =>
                item.node_id === iterationFinishedData.node_id &&
                (item.execution_metadata?.parallel_id ===
                  iterationFinishedData.execution_metadata?.parallel_id ||
                  item.parallel_id === iterationFinishedData.execution_metadata?.parallel_id),
            )
            if (iterationIndex > -1) {
              tracing[iterationIndex] = {
                ...tracing[iterationIndex],
                ...iterationFinishedData,
                status: WorkflowRunningStatus.Succeeded,
              }
            }
          })
        },
        onNodeStarted: ({ data: nodeStartedData }) => {
          if (nodeStartedData.iteration_id || nodeStartedData.loop_id) return

          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess) return
            if (!responseItem.workflowProcess.tracing) responseItem.workflowProcess.tracing = []

            const currentIndex = responseItem.workflowProcess.tracing.findIndex(
              (item) => item.node_id === nodeStartedData.node_id,
            )
            // if the node is already started, update the node
            if (currentIndex > -1) {
              responseItem.workflowProcess.tracing[currentIndex] = {
                ...nodeStartedData,
                status: NodeRunningStatus.Running,
              }
            } else {
              responseItem.workflowProcess.tracing.push({
                ...nodeStartedData,
                status: WorkflowRunningStatus.Running,
              })
            }
          })
        },
        onNodeFinished: ({ data: nodeFinishedData }) => {
          if (nodeFinishedData.iteration_id || nodeFinishedData.loop_id) return

          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess?.tracing) return

            const currentIndex = responseItem.workflowProcess.tracing.findIndex((item) => {
              if (!item.execution_metadata?.parallel_id) return item.id === nodeFinishedData.id

              return (
                item.id === nodeFinishedData.id &&
                item.execution_metadata?.parallel_id ===
                  nodeFinishedData.execution_metadata?.parallel_id
              )
            })
            if (currentIndex > -1)
              responseItem.workflowProcess.tracing[currentIndex] = nodeFinishedData
          })
        },
        onTTSChunk: (messageId: string, audio: string, audioType?: string) => {
          if (!audio || audio === '') return
          const audioPlayer = getOrCreatePlayer()
          if (audioPlayer) {
            audioPlayer.playAudioWithAudio(audio, true, audioType)
            AudioPlayerManager.getInstance().resetMsgId(messageId)
          }
        },
        onTTSEnd: (messageId: string, audio: string) => {
          const audioPlayer = getOrCreatePlayer()
          if (audioPlayer) audioPlayer.playAudioWithAudio(audio, false)
        },
        onLoopStart: ({ data: loopStartedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess) return
            if (!responseItem.workflowProcess.tracing) responseItem.workflowProcess.tracing = []
            responseItem.workflowProcess.tracing.push({
              ...loopStartedData,
              status: WorkflowRunningStatus.Running,
            })
          })
        },
        onLoopFinish: ({ data: loopFinishedData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            if (!responseItem.workflowProcess?.tracing) return
            const tracing = responseItem.workflowProcess.tracing
            const loopIndex = tracing.findIndex(
              (item) =>
                item.node_id === loopFinishedData.node_id &&
                (item.execution_metadata?.parallel_id ===
                  loopFinishedData.execution_metadata?.parallel_id ||
                  item.parallel_id === loopFinishedData.execution_metadata?.parallel_id),
            )
            if (loopIndex > -1) {
              tracing[loopIndex] = {
                ...tracing[loopIndex],
                ...loopFinishedData,
                status: WorkflowRunningStatus.Succeeded,
              }
            }
          })
        },
        onHumanInputRequired: ({
          workflow_run_id: pausedWorkflowRunId,
          data: humanInputRequiredData,
        }) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          markWorkflowEventsPending()
          workflowPauseConfirmedRef.current = false
          pausedWorkflowEventsRef.current = {
            workflowRunId: pausedWorkflowRunId || workflowRunId,
            options: otherOptions,
          }
          updateChatTreeNode(messageId, (responseItem) => {
            updatePendingHumanInputForm(responseItem, humanInputRequiredData)
            if (responseItem.workflowProcess?.tracing) {
              const currentTracingIndex = responseItem.workflowProcess.tracing.findIndex(
                (item) => item.node_id === humanInputRequiredData.node_id,
              )
              if (currentTracingIndex > -1)
                responseItem.workflowProcess.tracing[currentTracingIndex]!.status =
                  NodeRunningStatus.Paused
            }
          })
        },
        onHumanInputFormFilled: ({ data: humanInputFilledFormData }) => {
          workflowPauseConfirmedRef.current = false
          handleResponding(true)
          updateChatTreeNode(messageId, (responseItem) => {
            updateFilledHumanInputForm(responseItem, humanInputFilledFormData)
          })
        },
        onHumanInputFormTimeout: ({ data: humanInputFormTimeoutData }) => {
          updateChatTreeNode(messageId, (responseItem) => {
            updateHumanInputFormTimeout(responseItem, humanInputFormTimeoutData)
          })
        },
        onWorkflowPaused: ({ data: workflowPausedData }) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          pausedStateRef.current = true
          workflowPauseConfirmedRef.current = true
          handleResponding(false)
          ensureWorkflowEventsSubscription(workflowPausedData.workflow_run_id, otherOptions)
          updateChatTreeNode(messageId, (responseItem) => {
            responseItem.workflowProcess!.status = WorkflowRunningStatus.Paused
            responseItem.workflowProcess!.pauseReasons = workflowPausedData.reasons
          })
        },
      }

      publicWorkflowRef.current = isPublicAPI
        ? (event) => {
            otherOptions.onWorkflowFinished?.(event)
            void otherOptions.onCompleted?.()
          }
        : undefined
      workflowPauseConfirmedRef.current = true
      ensureWorkflowEventsSubscription(workflowRunId, otherOptions)
    },
    [
      updateChatTreeNode,
      handleResponding,
      createAudioPlayerManager,
      config?.suggested_questions_after_answer,
      options.isNewAgent,
      ensureWorkflowEventsSubscription,
      cancelReplay,
      retire,
      markWorkflowEventsPending,
    ],
  )

  const updateCurrentQAOnTree = useCallback(
    ({
      parentId,
      responseItem,
      placeholderQuestionId,
      questionItem,
    }: {
      parentId?: string
      responseItem: ChatItem
      placeholderQuestionId: string
      questionItem: ChatItem
    }) => {
      let nextState: ChatItemInTree[]
      const currentQA = {
        ...questionItem,
        children: [{ ...snapshotResponseItem(responseItem), children: [] }],
      }
      if (
        !parentId &&
        !chatTree.some((item) => [placeholderQuestionId, questionItem.id].includes(item.id))
      ) {
        // QA whose parent is not provided is considered as a first message of the conversation,
        // and it should be a root node of the chat tree
        nextState = produce(chatTree, (draft) => {
          draft.push(currentQA)
        })
      } else {
        // find the target QA in the tree and update it; if not found, insert it to its parent node
        nextState = produceChatTreeNode(parentId!, (parentNode) => {
          const questionNodeIndex = parentNode.children!.findIndex((item) =>
            [placeholderQuestionId, questionItem.id].includes(item.id),
          )
          if (questionNodeIndex === -1) parentNode.children!.push(currentQA)
          else parentNode.children![questionNodeIndex] = currentQA
        })
      }
      setChatTree(nextState)
    },
    [chatTree, produceChatTreeNode, setChatTree],
  )

  const handleSend = useCallback(
    async (
      send: StreamSender,
      data: {
        query: string
        files?: FileEntity[]
        parent_message_id?: string
        [key: string]: any
      },
      {
        onGetConversationMessages,
        onGetSuggestedQuestions,
        onConversationComplete,
        onAnswerComplete,
        onUnhandledEvent,
        onSendSettled,
        onNotifyError,
        isPublicAPI,
      }: SendCallback,
    ) => {
      setSuggestedQuestions([])

      if (isRespondingRef.current) {
        toast.info(t(($) => $['errorMessage.waitForResponse'], { ns: 'appDebug' }))
        return false
      }

      taskIdRef.current = ''
      pausedStateRef.current = false
      resetWorkflowEventsSubscription()
      const requestGeneration = ++workflowRequestGenerationRef.current
      const appAccessScope = isPublicAPI ? captureAppAccessScope() : null
      const isCurrentRequest = () =>
        requestGeneration === workflowRequestGenerationRef.current &&
        isAppAccessScopeCurrent(appAccessScope) &&
        !hasAppAccessError(appAccessScope)

      const parentMessage = threadMessages.find((item) => item.id === data.parent_message_id)

      const placeholderQuestionId = `question-${Date.now()}`
      const questionItem = {
        id: placeholderQuestionId,
        content: data.query,
        isAnswer: false,
        message_files: data.files,
        parentMessageId: data.parent_message_id,
      }

      const placeholderAnswerId = `answer-placeholder-${Date.now()}`
      const placeholderAnswerItem = {
        id: placeholderAnswerId,
        content: '',
        isAnswer: true,
        parentMessageId: questionItem.id,
        siblingIndex: parentMessage?.children?.length ?? chatTree.length,
      }

      setTargetMessageId(parentMessage?.id)
      updateCurrentQAOnTree({
        parentId: data.parent_message_id,
        responseItem: placeholderAnswerItem,
        placeholderQuestionId,
        questionItem,
      })

      // answer
      const responseItem: ChatItemInTree = {
        id: placeholderAnswerId,
        content: '',
        agent_thoughts: [],
        message_files: [],
        isAnswer: true,
        parentMessageId: questionItem.id,
        siblingIndex: parentMessage?.children?.length ?? chatTree.length,
      }
      activeResponseRef.current = responseItem

      handleResponding(true)
      hasStopRespondedRef.current = false
      const conversationIdAtSend = conversationIdRef.current

      const { query, files, inputs, overrideInputsForm, ...restData } = data
      const requestInputsForm = overrideInputsForm ?? formSettings?.inputsForm ?? []
      const bodyParams = {
        response_mode: 'streaming',
        conversation_id: conversationIdRef.current,
        files: getProcessedFiles(files || []),
        query,
        inputs: getProcessedInputs(inputs || {}, requestInputsForm),
        ...restData,
      }
      if (bodyParams?.files?.length) {
        bodyParams.files = bodyParams.files.map((item) => {
          if (item.transfer_method === TransferMethod.local_file) {
            return {
              ...item,
              url: '',
            }
          }
          return item
        })
      }

      let isAgentMode = false
      let hasSetResponseId = false
      let hasSettled = false
      let hasPaused = false
      let hasNotifiedConversationComplete = false
      let completionStarted = false
      let currentWorkflowRunId = ''
      const settleSend = (hasError?: boolean) => {
        if (hasSettled || !isCurrentRequest()) return

        hasSettled = true
        onSendSettled?.(hasError)
      }
      const notifyConversationComplete = (workflowRunId?: string) => {
        if (hasNotifiedConversationComplete || !isCurrentRequest()) return

        hasNotifiedConversationComplete = true
        onConversationComplete?.(conversationIdRef.current, workflowRunId)
      }

      const getOrCreatePlayer = createAudioPlayerManager()

      const otherOptions: StreamCallbacks = {
        isPublicAPI,
        onNotifyError,
        onUnhandledEvent,
        getAbortController: (abortController) => {
          workflowEventsAbortControllerRef.current = abortController
        },
        onData: (
          message: string,
          isFirstMessage: boolean,
          { event, conversationId: newConversationId, messageId, taskId }: any,
        ) => {
          if (hasStopRespondedRef.current) return
          const isNewAgentMessage =
            options.isNewAgent && (event === 'agent_message' || event === 'message')
          if (isNewAgentMessage) {
            appendAgentResponseMessagePart(responseItem, message)
          } else if (!isAgentMode || options.isNewAgent) {
            responseItem.content = responseItem.content + message
          } else {
            const lastThought =
              responseItem.agent_thoughts?.[responseItem.agent_thoughts.length - 1]
            if (lastThought) lastThought.thought = lastThought.thought + message // need immer setAutoFreeze
          }

          if (messageId && !hasSetResponseId) {
            questionItem.id = `question-${messageId}`
            responseItem.id = messageId
            responseItem.parentMessageId = questionItem.id
            hasSetResponseId = true
          }

          if (isFirstMessage && newConversationId) conversationIdRef.current = newConversationId

          if (taskId) taskIdRef.current = taskId
          if (messageId) responseItem.id = messageId

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onReasoning: ({ data: reasoningData }: ReasoningChunkResponse) => {
          const { reasoning, node_id, is_final } = reasoningData
          const reasoningContent =
            responseItem.reasoningContent || (responseItem.reasoningContent = {})
          const key = node_id || '_'
          if (reasoning) reasoningContent[key] = (reasoningContent[key] || '') + reasoning
          if (is_final) responseItem.reasoningFinished = true

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        async onCompleted(hasError?: boolean) {
          if (!isCurrentRequest() || completionStarted) return
          completionStarted = true

          handleResponding(false)

          try {
            if (hasError && !options.isNewAgent) {
              // The server can create the conversation before the answer fails. Hand it over so
              // the next message continues that conversation instead of starting another one.
              if (conversationIdRef.current && conversationIdRef.current !== conversationIdAtSend)
                notifyConversationComplete(currentWorkflowRunId || undefined)
              return
            }

            let completedWorkflowRunId = responseItem.workflow_run_id
            let historyStatus: string | undefined
            const stoppedAgent =
              options.isNewAgent &&
              (hasStopRespondedRef.current || stopPendingRef.current === requestGeneration)
            if (stoppedAgent && responseItem.agent_calls?.some(isPendingAgentCall)) {
              updateChatTreeNode(responseItem.id, {
                agent_calls: stoppedAgentCalls(responseItem.agent_calls),
              })
            }

            if (
              conversationIdRef.current &&
              (!hasStopRespondedRef.current || options.isNewAgent) &&
              onGetConversationMessages
            ) {
              let newResponseItem: HistoryConversationMessage | undefined
              // Stop acknowledges the cancellation request before terminal thoughts are persisted.
              for (let attempt = 0; attempt < 20; attempt++) {
                if (!isCurrentRequest()) return
                let conversationMessagesResponse: unknown
                try {
                  conversationMessagesResponse = await onGetConversationMessages(
                    conversationIdRef.current,
                    (newAbortController) => {
                      if (isCurrentRequest())
                        conversationMessagesAbortControllerRef.current = newAbortController
                      else newAbortController.abort()
                    },
                  )
                } catch (error) {
                  // Keep the streamed answer and its settlement when history cannot be refreshed.
                  if (isCurrentRequest()) reportRequestError(error)
                  return
                }
                if (!isCurrentRequest()) return

                const data = getConversationMessagesData(conversationMessagesResponse)
                newResponseItem = data.find((item) => item.id === responseItem.id)
                if (options.isNewAgent) {
                  const calls = readHistoryAgentCalls(newResponseItem)
                  for (const call of calls) {
                    const previous = responseItem.agent_calls?.find(
                      (item) => item.call_id === call.call_id,
                    )
                    if (previous && !isPendingAgentCall(previous) && isPendingAgentCall(call))
                      continue
                    upsertAgentCall(responseItem, { ...previous, ...call })
                  }
                  if (stoppedAgent && calls.length) {
                    updateChatTreeNode(responseItem.id, {
                      agent_calls: stoppedAgentCalls(responseItem.agent_calls),
                    })
                  }
                }
                if (
                  !stoppedAgent ||
                  (!hasPendingAgentHistory(newResponseItem, responseItem.agent_thoughts) &&
                    !responseItem.agent_calls?.some(isPendingAgentCall))
                )
                  break
                if (attempt === 19) return notifyConversationComplete(completedWorkflowRunId)
                await new Promise<void>((resolve) => setTimeout(resolve, 500))
              }
              completedWorkflowRunId = newResponseItem?.workflow_run_id ?? completedWorkflowRunId
              if (!newResponseItem) return notifyConversationComplete(completedWorkflowRunId)
              historyStatus = newResponseItem.status

              const { allFiles: historyMessageFiles, answerFiles: historyAnswerFiles } =
                partitionMessageFiles(newResponseItem.message_files)
              const historyAgentThoughts = getHistoryAgentThoughts(
                newResponseItem,
                historyMessageFiles,
              )
              const lastHistoryAgentThought = historyAgentThoughts.at(-1)
              const historyAnswer =
                newResponseItem.answer || (stoppedAgent ? responseItem.content : '')
              const isUseAgentThought =
                !options.isNewAgent && lastHistoryAgentThought?.thought === historyAnswer
              const messageLog = Array.isArray(newResponseItem.message)
                ? newResponseItem.message
                : []
              const answerTokens = newResponseItem.answer_tokens ?? 0
              const messageTokens = newResponseItem.message_tokens ?? 0
              const providerResponseLatency = newResponseItem.provider_response_latency ?? 0
              updateChatTreeNode(responseItem.id, {
                content: isUseAgentThought ? '' : historyAnswer,
                isError:
                  options.isNewAgent &&
                  (newResponseItem.status === 'error' ||
                    (!!hasError && !stoppedAgent && !newResponseItem.status)),
                agent_thoughts:
                  stoppedAgent && !historyAgentThoughts.length
                    ? responseItem.agent_thoughts
                    : historyAgentThoughts,
                agent_calls: responseItem.agent_calls,
                agent_response_parts: stoppedAgent
                  ? responseItem.agent_response_parts?.map((part) => {
                      if (part.type !== 'thought') return part
                      const thought = historyAgentThoughts.find(
                        (item) => item.id === part.thought.id,
                      )
                      return thought ? { ...part, thought } : part
                    })
                  : undefined,
                citation: newResponseItem.retriever_resources,
                reasoningContent: newResponseItem.metadata?.reasoning,
                reasoningFinished: true,
                message_files: historyAnswerFiles,
                allFiles: undefined,
                workflowProcess: undefined,
                workflow_run_id: newResponseItem.workflow_run_id ?? completedWorkflowRunId,
                feedback: newResponseItem.feedback,
                log: [
                  ...messageLog,
                  ...(messageLog.at(-1)?.role !== 'assistant'
                    ? [
                        {
                          role: 'assistant',
                          text: historyAnswer,
                          files: historyAnswerFiles,
                        },
                      ]
                    : []),
                ],
                more: {
                  time: formatTime(newResponseItem.created_at ?? Date.now(), 'hh:mm A'),
                  tokens: answerTokens + messageTokens,
                  latency: providerResponseLatency.toFixed(2),
                  tokens_per_second:
                    providerResponseLatency > 0
                      ? (answerTokens / providerResponseLatency).toFixed(2)
                      : undefined,
                },
                // for agent log
                conversationId: conversationIdRef.current,
                input: {
                  inputs: newResponseItem.inputs,
                  query: newResponseItem.query,
                },
              })
            }

            if (!hasError && onAnswerComplete && chatTreeRef.current)
              await onAnswerComplete(conversationIdRef.current, chatTreeRef.current)
            notifyConversationComplete(completedWorkflowRunId)

            if (
              isCurrentRequest() &&
              !hasError &&
              config?.suggested_questions_after_answer?.enabled &&
              !stoppedAgent &&
              historyStatus !== WorkflowRunningStatus.Stopped &&
              responseItem.workflowProcess?.status !== WorkflowRunningStatus.Stopped &&
              !hasStopRespondedRef.current &&
              onGetSuggestedQuestions
            ) {
              try {
                const { data }: any = await onGetSuggestedQuestions(
                  responseItem.id,
                  (newAbortController) => {
                    if (isCurrentRequest())
                      suggestedQuestionsAbortControllerRef.current = newAbortController
                    else newAbortController.abort()
                  },
                )
                if (isCurrentRequest()) setSuggestedQuestions(data)
              } catch (error) {
                if (isCurrentRequest()) {
                  reportRequestError(error)
                  setSuggestedQuestions([])
                }
              }
            }
          } finally {
            settleSend(hasError)
          }
        },
        onFile(file) {
          const convertedFile = normalizeStreamingFile(file)

          attachStreamingFile(responseItem, convertedFile, options.isNewAgent)

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onThought(thought) {
          isAgentMode = true
          if (thought.task_id) taskIdRef.current = thought.task_id
          if (thought.conversation_id) conversationIdRef.current = thought.conversation_id
          if (thought.message_id && !hasSetResponseId) responseItem.id = thought.message_id
          if (thought.conversation_id) responseItem.conversationId = thought.conversation_id

          upsertStreamingThought(responseItem, thought, options.isNewAgent)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onAgentLog(agentLog) {
          if (!isCurrentRequest()) return
          upsertWorkflowToolActivity(responseItem, agentLog.data)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onAgentCall({ conversation_id, message_id, task_id, data: call }) {
          if (!options.isNewAgent || !isCurrentRequest()) return

          if (conversation_id) {
            conversationIdRef.current = conversation_id
            responseItem.conversationId = conversation_id
          }
          if (task_id) taskIdRef.current = task_id
          if (message_id && !hasSetResponseId) {
            questionItem.id = `question-${message_id}`
            responseItem.id = message_id
            responseItem.parentMessageId = questionItem.id
            hasSetResponseId = true
          }
          upsertAgentCall(responseItem, call)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onMessageEnd: (messageEnd) => {
          if (options.isNewAgent && messageEnd.conversation_id)
            conversationIdRef.current = messageEnd.conversation_id
          if (messageEnd.metadata?.annotation_reply) {
            responseItem.id = messageEnd.id
            responseItem.annotation = {
              id: messageEnd.metadata.annotation_reply.id,
              authorName: messageEnd.metadata.annotation_reply.account.name,
            }
            updateCurrentQAOnTree({
              placeholderQuestionId,
              questionItem,
              responseItem,
              parentId: data.parent_message_id,
            })
            handleResponding(false)
            return
          }
          responseItem.citation = messageEnd.metadata?.retriever_resources || []
          mergeMessageEndFiles(responseItem, messageEnd.files, options.isNewAgent)

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onMessageReplace: (messageReplace) => {
          responseItem.content = messageReplace.answer
        },
        onError(message, code, identity) {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          if (identity?.conversationId) conversationIdRef.current = identity.conversationId
          if (identity?.messageId) {
            responseItem.id = identity.messageId
            questionItem.id = `question-${identity.messageId}`
            responseItem.parentMessageId = questionItem.id
          }
          if (options.isNewAgent && hasStopRespondedRef.current) return
          // A stopped answer is not a failure. Agent errors can carry provider details, so Agent
          // answers keep the generic reason; other chats repeat the reason the server gave. A
          // browser failure (a dropped connection, a thrown exception) keeps the generic reason too.
          if (!hasStopRespondedRef.current || isServerReportedStreamError(code)) {
            responseItem.isError = true
            if (message && !options.isNewAgent && isServerReportedStreamError(code))
              responseItem.errorMessage = message
          }
          handleResponding(false)
          settleSend(true)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onWorkflowStarted: ({ workflow_run_id, task_id, conversation_id, message_id }) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          currentWorkflowRunId = workflow_run_id
          handleResponding(true)
          // If there are no streaming messages, we still need to set the conversation_id to avoid create a new conversation when regeneration in chat-flow.
          if (conversation_id) {
            conversationIdRef.current = conversation_id
          }
          if (message_id && !hasSetResponseId) {
            questionItem.id = `question-${message_id}`
            responseItem.id = message_id
            responseItem.parentMessageId = questionItem.id
            hasSetResponseId = true
          }

          taskIdRef.current = task_id
          responseItem.workflow_run_id = workflow_run_id
          if (responseItem.workflowProcess && responseItem.workflowProcess.tracing.length > 0) {
            responseItem.workflowProcess = {
              ...responseItem.workflowProcess,
              status: WorkflowRunningStatus.Running,
              error: undefined,
              pauseReasons: undefined,
            }
          } else {
            responseItem.workflowProcess = {
              status: WorkflowRunningStatus.Running,
              tracing: [],
            }
          }
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onWorkflowFinished: ({ data: workflowFinishedData }) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return
          cancelReplay()

          if (pausedStateRef.current) pausedStateRef.current = false
          settleChatflow(responseItem, workflowFinishedData)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onIterationStart: ({ data: iterationStartedData }) => {
          responseItem.workflowProcess!.tracing.push({
            ...iterationStartedData,
            status: WorkflowRunningStatus.Running,
          })
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onIterationFinish: ({ data: iterationFinishedData }) => {
          const tracing = responseItem.workflowProcess!.tracing
          const iterationIndex = tracing.findIndex(
            (item) =>
              item.node_id === iterationFinishedData.node_id &&
              (item.execution_metadata?.parallel_id ===
                iterationFinishedData.execution_metadata?.parallel_id ||
                item.parallel_id === iterationFinishedData.execution_metadata?.parallel_id),
          )
          tracing[iterationIndex] = {
            ...tracing[iterationIndex],
            ...iterationFinishedData,
            status: WorkflowRunningStatus.Succeeded,
          }

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onNodeStarted: ({ data: nodeStartedData }) => {
          if (nodeStartedData.iteration_id || nodeStartedData.loop_id) return
          if (!responseItem.workflowProcess) return
          if (!responseItem.workflowProcess.tracing) responseItem.workflowProcess.tracing = []

          const currentIndex = responseItem.workflowProcess.tracing.findIndex(
            (item) => item.node_id === nodeStartedData.node_id,
          )
          if (currentIndex > -1) {
            responseItem.workflowProcess.tracing[currentIndex] = {
              ...nodeStartedData,
              status: NodeRunningStatus.Running,
            }
          } else {
            responseItem.workflowProcess.tracing.push({
              ...nodeStartedData,
              status: WorkflowRunningStatus.Running,
            })
          }
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onNodeFinished: ({ data: nodeFinishedData }) => {
          if (nodeFinishedData.iteration_id || nodeFinishedData.loop_id) return
          const tracing = responseItem.workflowProcess?.tracing
          if (!tracing) return

          const currentIndex = tracing.findIndex((item) => {
            if (!item.execution_metadata?.parallel_id) return item.id === nodeFinishedData.id

            return (
              item.id === nodeFinishedData.id &&
              item.execution_metadata?.parallel_id ===
                nodeFinishedData.execution_metadata?.parallel_id
            )
          })
          if (currentIndex < 0) return
          tracing[currentIndex] = nodeFinishedData

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onTTSChunk: (messageId: string, audio: string, audioType?: string) => {
          if (!audio || audio === '') return
          const audioPlayer = getOrCreatePlayer()
          if (audioPlayer) {
            audioPlayer.playAudioWithAudio(audio, true, audioType)
            AudioPlayerManager.getInstance().resetMsgId(messageId)
          }
        },
        onTTSEnd: (messageId: string, audio: string) => {
          const audioPlayer = getOrCreatePlayer()
          if (audioPlayer) audioPlayer.playAudioWithAudio(audio, false)
        },
        onLoopStart: ({ data: loopStartedData }) => {
          responseItem.workflowProcess!.tracing.push({
            ...loopStartedData,
            status: WorkflowRunningStatus.Running,
          })
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onLoopFinish: ({ data: loopFinishedData }) => {
          const tracing = responseItem.workflowProcess!.tracing
          const loopIndex = tracing.findIndex(
            (item) =>
              item.node_id === loopFinishedData.node_id &&
              (item.execution_metadata?.parallel_id ===
                loopFinishedData.execution_metadata?.parallel_id ||
                item.parallel_id === loopFinishedData.execution_metadata?.parallel_id),
          )
          tracing[loopIndex] = {
            ...tracing[loopIndex],
            ...loopFinishedData,
            status: WorkflowRunningStatus.Succeeded,
          }

          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onHumanInputRequired: ({
          workflow_run_id: pausedWorkflowRunId,
          data: humanInputRequiredData,
        }) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          markWorkflowEventsPending()
          workflowPauseConfirmedRef.current = false
          pausedWorkflowEventsRef.current = {
            workflowRunId: pausedWorkflowRunId || currentWorkflowRunId,
            options: otherOptions,
          }
          updatePendingHumanInputForm(responseItem, humanInputRequiredData)
          const currentTracingIndex = responseItem.workflowProcess!.tracing.findIndex(
            (item) => item.node_id === humanInputRequiredData.node_id,
          )
          if (currentTracingIndex > -1)
            responseItem.workflowProcess!.tracing[currentTracingIndex]!.status =
              NodeRunningStatus.Paused
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onHumanInputFormFilled: ({ data: humanInputFilledFormData }) => {
          workflowPauseConfirmedRef.current = false
          handleResponding(true)
          updateFilledHumanInputForm(responseItem, humanInputFilledFormData)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onHumanInputFormTimeout: ({ data: humanInputFormTimeoutData }) => {
          updateHumanInputFormTimeout(responseItem, humanInputFormTimeoutData)
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
        onWorkflowPaused: ({ data: workflowPausedData }) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          hasPaused = true
          pausedStateRef.current = true
          workflowPauseConfirmedRef.current = true
          handleResponding(false)
          ensureWorkflowEventsSubscription(workflowPausedData.workflow_run_id, otherOptions)
          responseItem.workflowProcess!.status = WorkflowRunningStatus.Paused
          responseItem.workflowProcess!.pauseReasons = workflowPausedData.reasons
          updateCurrentQAOnTree({
            placeholderQuestionId,
            questionItem,
            responseItem,
            parentId: data.parent_message_id,
          })
        },
      }

      const postOptions: StreamCallbacks = {
        ...otherOptions,
        onError: (...args) => {
          if (requestGeneration !== workflowRequestGenerationRef.current) return

          if (!hasPaused) {
            markWorkflowEventsPending()
            workflowPauseConfirmedRef.current = false
            pausedWorkflowEventsRef.current = null
            resolveWorkflowEventsReadyWaiters(false)
            responseItem.humanInputFormDataList = []
          }
          otherOptions.onError?.(...args)
        },
        onCompleted: (hasError?: boolean, errorMessage?: string) => {
          if (hasPaused && !hasError) {
            notifyConversationComplete(currentWorkflowRunId)
            return
          }
          return otherOptions.onCompleted?.(hasError, errorMessage)
        },
      }
      publicWorkflowRef.current = isPublicAPI
        ? (event) => {
            otherOptions.onWorkflowFinished?.(event)
            void otherOptions.onCompleted?.()
          }
        : undefined
      completeStoppedAgentRef.current = options.isNewAgent
        ? async () => {
            await otherOptions.onCompleted?.(true)
          }
        : null
      streamEvents((requestOptions) => send(bodyParams, requestOptions), postOptions)
      return true
    },
    [
      t,
      chatTree.length,
      threadMessages,
      config?.suggested_questions_after_answer,
      updateCurrentQAOnTree,
      updateChatTreeNode,
      handleResponding,
      formatTime,
      createAudioPlayerManager,
      formSettings?.inputsForm,
      options.isNewAgent,
      ensureWorkflowEventsSubscription,
      cancelReplay,
      markWorkflowEventsPending,
      resetWorkflowEventsSubscription,
      resolveWorkflowEventsReadyWaiters,
    ],
  )

  const handleAnnotationEdited = useCallback(
    (query: string, answer: string, index: number) => {
      const targetQuestionId = chatList[index - 1]!.id
      const targetAnswerId = chatList[index]!.id

      updateChatTreeNode(targetQuestionId, {
        content: query,
      })
      updateChatTreeNode(targetAnswerId, {
        content: answer,
        annotation: {
          ...chatList[index]!.annotation,
          logAnnotation: undefined,
        } as any,
      })
    },
    [chatList, updateChatTreeNode],
  )

  const handleAnnotationAdded = useCallback(
    (annotationId: string, authorName: string, query: string, answer: string, index: number) => {
      const targetQuestionId = chatList[index - 1]!.id
      const targetAnswerId = chatList[index]!.id

      updateChatTreeNode(targetQuestionId, {
        content: query,
      })

      updateChatTreeNode(targetAnswerId, {
        content: chatList[index]!.content,
        annotation: {
          id: annotationId,
          authorName,
          logAnnotation: {
            content: answer,
            account: {
              id: '',
              name: authorName,
              email: '',
            },
          },
        } as Annotation,
      })
    },
    [chatList, updateChatTreeNode],
  )

  const handleAnnotationRemoved = useCallback(
    (index: number) => {
      const targetAnswerId = chatList[index]!.id

      updateChatTreeNode(targetAnswerId, {
        content: chatList[index]!.content,
        annotation: {
          ...chatList[index]!.annotation,
          id: '',
        } as Annotation,
      })
    },
    [chatList, updateChatTreeNode],
  )

  const syncChatTree = useCallback(
    (nextTree: ChatItemInTree[]) => {
      if (isRespondingRef.current) return false
      setChatTree(nextTree)
      return true
    },
    [setChatTree],
  )

  const handleSwitchSibling = useCallback(
    (siblingMessageId: string, callbacks: SendCallback) => {
      setTargetMessageId(siblingMessageId)

      // Helper to find message in tree
      const findMessageInTree = (
        nodes: ChatItemInTree[],
        targetId: string,
      ): ChatItemInTree | undefined => {
        for (const node of nodes) {
          if (node.id === targetId) return node
          if (node.children) {
            const found = findMessageInTree(node.children, targetId)
            if (found) return found
          }
        }
        return undefined
      }

      const targetMessage = findMessageInTree(chatTreeRef.current ?? prevChatTree, siblingMessageId)
      if (
        targetMessage?.workflow_run_id &&
        targetMessage.humanInputFormDataList &&
        targetMessage.humanInputFormDataList.length > 0
      ) {
        handleResume(targetMessage.id, targetMessage.workflow_run_id, callbacks)
      }
    },
    [setTargetMessageId, handleResume, prevChatTree],
  )

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect -- The existing clearChatList command resets the imperative chat session and acknowledges it to its owner.
    if (clearChatList) handleRestart(() => clearChatListCallback?.(false))
  }, [clearChatList, clearChatListCallback, handleRestart])

  return {
    chatList,
    isFollowingHistory: localChatTree === undefined && targetMessageId === undefined,
    setTargetMessageId,
    isResponding,
    setIsResponding,
    handleSend,
    handleResume,
    handleSwitchSibling,
    syncChatTree,
    prepareHumanInputSubmission,
    suggestedQuestions,
    handleRestart,
    handleStop,
    handleAnnotationEdited,
    handleAnnotationAdded,
    handleAnnotationRemoved,
  }
}
