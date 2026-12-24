import type { ChatItem, ChatItemInTree } from '../types'

/**
 * Copies the parts of a streaming answer that stream callbacks keep updating in place. Rendered chat
 * items must be immutable: memoized components, including everything React Compiler builds, compare
 * them by reference.
 */
export function snapshotResponseItem<T extends ChatItem | ChatItemInTree>(item: T): T {
  const {
    agent_response_parts,
    agent_thoughts,
    humanInputFilledFormDataList,
    humanInputFormDataList,
    reasoningContent,
    workflowProcess,
  } = item
  return {
    ...item,
    ...(agent_thoughts && { agent_thoughts: agent_thoughts.map((thought) => ({ ...thought })) }),
    ...(agent_response_parts && {
      agent_response_parts: agent_response_parts.map((part) =>
        part.type === 'thought' ? { ...part, thought: { ...part.thought } } : { ...part },
      ),
    }),
    ...(reasoningContent && { reasoningContent: { ...reasoningContent } }),
    ...(humanInputFormDataList && {
      humanInputFormDataList: humanInputFormDataList.map((form) => ({ ...form })),
    }),
    ...(humanInputFilledFormDataList && {
      humanInputFilledFormDataList: [...humanInputFilledFormDataList],
    }),
    ...(workflowProcess && {
      workflowProcess: {
        ...workflowProcess,
        tracing: workflowProcess.tracing?.map((trace) => ({ ...trace })),
      },
    }),
  }
}
