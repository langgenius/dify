import type { QueryClient } from '@tanstack/react-query'
import type { IChatItem } from './chat/type'
import type { ChatItem, ChatItemInTree } from './types'
import type { AppConversationData, ConversationItem } from '@/models/share'
import type { shareConversationsQueryOptions } from '@/service/share-queries'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { UUID_NIL } from './constants'

async function decodeBase64AndDecompress(base64String: string) {
  try {
    const binaryString = atob(base64String)
    const compressedUint8Array = Uint8Array.from(binaryString, (char) => char.charCodeAt(0))
    const decompressedStream = new Response(compressedUint8Array).body?.pipeThrough(
      new DecompressionStream('gzip'),
    )
    const decompressedArrayBuffer = await new Response(decompressedStream).arrayBuffer()
    return new TextDecoder().decode(decompressedArrayBuffer)
  } catch {
    return undefined
  }
}

async function getRawInputsFromUrlParams(): Promise<Record<string, any>> {
  const urlParams = new URLSearchParams(window.location.search)
  const inputs: Record<string, any> = {}
  const entriesArray = Array.from(urlParams.entries())
  await Promise.all(
    entriesArray.map(async ([key, value]) => {
      const prefixArray = ['sys.', 'user.']
      if (prefixArray.some((prefix) => key.startsWith(prefix))) return

      inputs[key] = value
    }),
  )
  return inputs
}

async function getProcessedInputsFromUrlParams(): Promise<Record<string, string | undefined>> {
  const urlParams = new URLSearchParams(window.location.search)
  const inputs: Record<string, string | undefined> = {}
  const entriesArray = Array.from(urlParams.entries())
  await Promise.all(
    entriesArray.map(async ([key, value]) => {
      const prefixArray = ['sys.', 'user.']
      if (!prefixArray.some((prefix) => key.startsWith(prefix)))
        inputs[key] = await decodeBase64AndDecompress(value)
    }),
  )
  return inputs
}

async function getProcessedSystemVariablesFromUrlParams(): Promise<
  Record<string, string | undefined>
> {
  const urlParams = new URLSearchParams(window.location.search)
  const redirectUrl = urlParams.get('redirect_url')
  if (redirectUrl) {
    const queryString = redirectUrl.split('?')[1]
    if (queryString) {
      const redirectParams = new URLSearchParams(queryString)
      for (const [key, value] of redirectParams.entries()) urlParams.set(key, value)
    }
  }
  const systemVariables: Record<string, string | undefined> = {}
  const entriesArray = Array.from(urlParams.entries())
  await Promise.all(
    entriesArray.map(async ([key, value]) => {
      if (key.startsWith('sys.'))
        systemVariables[key.slice(4)] = await decodeBase64AndDecompress(value)
    }),
  )
  return systemVariables
}

async function getProcessedUserVariablesFromUrlParams(): Promise<
  Record<string, string | undefined>
> {
  const urlParams = new URLSearchParams(window.location.search)
  const userVariables: Record<string, string | undefined> = {}
  const entriesArray = Array.from(urlParams.entries())
  await Promise.all(
    entriesArray.map(async ([key, value]) => {
      if (key.startsWith('user.'))
        userVariables[key.slice(5)] = await decodeBase64AndDecompress(value)
    }),
  )
  return userVariables
}

async function getRawUserVariablesFromUrlParams(): Promise<Record<string, string>> {
  const urlParams = new URLSearchParams(window.location.search)
  const userVariables: Record<string, string> = {}
  const entriesArray = Array.from(urlParams.entries())
  await Promise.all(
    entriesArray.map(async ([key, value]) => {
      if (!key.startsWith('user.')) return

      userVariables[key.slice(5)] = value
    }),
  )
  return userVariables
}

function isValidGeneratedAnswer(item?: ChatItem | ChatItemInTree): boolean {
  return (
    !!item &&
    item.isAnswer &&
    !item.id.startsWith('answer-placeholder-') &&
    !item.isOpeningStatement
  )
}

function getLastAnswer<T extends ChatItem | ChatItemInTree>(chatList: T[]): T | null {
  for (let i = chatList.length - 1; i >= 0; i--) {
    const item = chatList[i]!
    if (isValidGeneratedAnswer(item)) return item
  }
  return null
}

/**
 * Build a chat item tree from a chat list
 * @param allMessages - The chat list, sorted from oldest to newest
 * @returns The chat item tree
 */
function buildChatItemTree(allMessages: IChatItem[]): ChatItemInTree[] {
  const map: Record<string, ChatItemInTree> = {}
  const rootNodes: ChatItemInTree[] = []
  const childrenCount: Record<string, number> = {}
  const messageIds = new Set(allMessages.map((item) => item.id))
  const pendingChildren: Record<string, ChatItemInTree[]> = {}
  const appendPendingChildren = (parentId: string) => {
    const children = pendingChildren[parentId]
    if (!children) return

    map[parentId]?.children?.push(...children)
    delete pendingChildren[parentId]
  }

  let lastAppendedLegacyAnswer: ChatItemInTree | null = null
  for (let i = 0; i < allMessages.length; i += 2) {
    const question = allMessages[i]!
    const answer = allMessages[i + 1]!

    const isLegacy = question.parentMessageId === UUID_NIL
    const parentMessageId = isLegacy
      ? lastAppendedLegacyAnswer?.id || ''
      : question.parentMessageId || ''

    // Process question
    childrenCount[parentMessageId] = (childrenCount[parentMessageId] || 0) + 1
    const questionNode: ChatItemInTree = {
      ...question,
      children: [],
    }
    map[question.id] = questionNode

    // Process answer
    childrenCount[question.id] = 1
    const answerNode: ChatItemInTree = {
      ...answer,
      children: [],
      siblingIndex: isLegacy ? 0 : childrenCount[parentMessageId] - 1,
    }
    map[answer.id] = answerNode

    // Connect question and answer
    questionNode.children!.push(answerNode)
    appendPendingChildren(question.id)
    appendPendingChildren(answer.id)

    // Append to parent or add to root
    if (isLegacy) {
      if (!lastAppendedLegacyAnswer) rootNodes.push(questionNode)
      else lastAppendedLegacyAnswer.children!.push(questionNode)

      lastAppendedLegacyAnswer = answerNode
    } else {
      if (
        !parentMessageId ||
        !messageIds.has(parentMessageId) // parent message might not be fetched yet, in this case we will append the question to the root nodes
      ) {
        rootNodes.push(questionNode)
      } else if (!map[parentMessageId]) {
        pendingChildren[parentMessageId] = pendingChildren[parentMessageId] || []
        pendingChildren[parentMessageId].push(questionNode)
      } else {
        map[parentMessageId].children!.push(questionNode)
      }
    }
  }

  return rootNodes
}

type ThreadPathEntry = {
  node: ChatItemInTree
  parent: ThreadPathEntry | null
}

function getThreadMessages(tree: ChatItemInTree[], targetMessageId?: string): ChatItemInTree[] {
  let ret: ChatItemInTree[] = []
  let targetNode: ChatItemInTree | undefined

  // find path to the target message in O(N) using parent pointers (no per-node path array cloning)
  const stack: ThreadPathEntry[] = []
  for (let i = tree.length - 1; i >= 0; i--) {
    stack.push({
      node: tree[i]!,
      parent: null,
    })
  }
  while (stack.length > 0) {
    const entry = stack.pop()!
    const { node } = entry
    if (
      node.id === targetMessageId ||
      (!targetMessageId && !node.children?.length && !stack.length) // if targetMessageId is not provided, we use the last message in the tree as the target
    ) {
      targetNode = node
      const path: ChatItemInTree[] = []
      let curr: ThreadPathEntry | null = entry
      while (curr) {
        path.push(curr.node)
        curr = curr.parent
      }
      path.reverse()

      ret = path.map((item, index) => {
        if (!item.isAnswer) return item

        const parentAnswer = path[index - 2]
        const siblingCount = !parentAnswer ? tree.length : parentAnswer.children!.length
        const prevSibling = !parentAnswer
          ? tree[item.siblingIndex! - 1]?.children?.[0]?.id
          : parentAnswer.children![item.siblingIndex! - 1]?.children?.[0]!.id
        const nextSibling = !parentAnswer
          ? tree[item.siblingIndex! + 1]?.children?.[0]?.id
          : parentAnswer.children![item.siblingIndex! + 1]?.children?.[0]!.id

        return { ...item, siblingCount, prevSibling, nextSibling }
      })
      break
    }
    if (node.children) {
      for (let i = node.children.length - 1; i >= 0; i--) {
        stack.push({
          node: node.children[i]!,
          parent: entry,
        })
      }
    }
  }

  // append all descendant messages to the path
  if (targetNode) {
    const stack = [targetNode]
    while (stack.length > 0) {
      const node = stack.pop()!
      if (node !== targetNode) ret.push(node)
      if (node.children?.length) {
        const lastChild = node.children.at(-1)!

        if (!lastChild.isAnswer) {
          stack.push(lastChild)
          continue
        }

        const parentAnswer = ret.at(-2)
        const siblingCount = parentAnswer?.children?.length
        const prevSibling = parentAnswer?.children?.at(-2)?.children?.[0]?.id

        stack.push({ ...lastChild, siblingCount, prevSibling })
      }
    }
  }

  return ret
}

/**
 * Puts a new conversation with its generated name into the conversation list,
 * starting one when the list has not loaded (for example after its request failed).
 */
function withGeneratedConversation(
  data: AppConversationData | undefined,
  conversation: ConversationItem,
): AppConversationData {
  if (!data) return { data: [conversation], has_more: false, limit: 100 }
  const list = data.data.slice()
  const index = list.findIndex((item) => item.id === conversation.id)
  if (index > -1) list[index] = conversation
  else list.unshift(conversation)
  return { ...data, data: list }
}

type ConversationListQueryKey = ReturnType<typeof shareConversationsQueryOptions>['queryKey']

/**
 * Edits the conversation list cache. A list that has no data or whose last request failed stays
 * stale after the edit, so the next mount still loads the full list.
 */
function updateConversationList(
  queryClient: QueryClient,
  queryKey: ConversationListQueryKey,
  updater: (data: AppConversationData | undefined) => AppConversationData | undefined,
) {
  const state = queryClient.getQueryState(queryKey)
  const keepStale = state?.data === undefined || state.isInvalidated
  queryClient.setQueryData(queryKey, updater)
  if (keepStale)
    void invalidateQueryKeys(queryClient, [queryKey], { exact: true, refetchType: 'none' })
}

/**
 * Writes a generated conversation into the conversation list cache, updating an
 * already-pinned conversation in place instead of reinserting it into the unpinned list.
 */
function writeGeneratedConversation(
  queryClient: QueryClient,
  queryKey: ConversationListQueryKey,
  conversation: ConversationItem,
  pinnedQueryKey?: ConversationListQueryKey,
) {
  const inPinned = Boolean(
    pinnedQueryKey &&
    queryClient.getQueryData(pinnedQueryKey)?.data.some((item) => item.id === conversation.id),
  )
  const inUnpinned = Boolean(
    queryClient.getQueryData(queryKey)?.data.some((item) => item.id === conversation.id),
  )
  if (inPinned && pinnedQueryKey) {
    updateConversationList(
      queryClient,
      pinnedQueryKey,
      (data) =>
        data && {
          ...data,
          data: data.data.map((item) =>
            item.id === conversation.id ? { ...item, ...conversation } : item,
          ),
        },
    )
  }
  if (!inPinned || inUnpinned) {
    updateConversationList(queryClient, queryKey, (data) =>
      withGeneratedConversation(data, conversation),
    )
  }
}

/**
 * Marks a history answer the server recorded as failed. Agent errors can carry provider
 * details, so their answers omit the server's reason and show the generic one.
 */
function getHistoryAnswerError(
  message: { status?: string | null; error?: string | null },
  { withReason = true }: { withReason?: boolean } = {},
): Pick<ChatItem, 'isError' | 'errorMessage'> {
  if (message.status !== 'error') return {}
  return { isError: true, errorMessage: (withReason && message.error) || undefined }
}

export {
  buildChatItemTree,
  getHistoryAnswerError,
  getLastAnswer,
  getProcessedInputsFromUrlParams,
  getProcessedSystemVariablesFromUrlParams,
  getProcessedUserVariablesFromUrlParams,
  getRawInputsFromUrlParams,
  getRawUserVariablesFromUrlParams,
  getThreadMessages,
  isValidGeneratedAnswer,
  updateConversationList,
  writeGeneratedConversation,
}
