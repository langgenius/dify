// @vitest-environment node

import type { ChatItem } from '../../types'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import { snapshotResponseItem } from '../snapshot-response-item'

it('keeps a rendered answer unchanged while the stream goes on mutating its source', () => {
  const answer: ChatItem = {
    id: 'answer',
    isAnswer: true,
    content: '',
    reasoningContent: { llm: 'first' },
    agent_thoughts: [
      {
        id: 'thought',
        tool: '',
        thought: 'first',
        tool_input: '',
        message_id: 'answer',
        conversation_id: 'conversation',
        observation: '',
        position: 1,
      },
    ],
    workflowProcess: { status: WorkflowRunningStatus.Running, tracing: [] },
  }
  const rendered = snapshotResponseItem(answer)

  answer.reasoningContent!.llm += ' second'
  answer.agent_thoughts![0]!.thought += ' second'
  answer.workflowProcess!.status = WorkflowRunningStatus.Succeeded

  expect(rendered.reasoningContent).toEqual({ llm: 'first' })
  expect(rendered.agent_thoughts![0]!.thought).toBe('first')
  expect(rendered.workflowProcess!.status).toBe(WorkflowRunningStatus.Running)
})
