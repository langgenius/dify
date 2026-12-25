import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/apps/types.gen'
import { TEST_APP_ID } from '@/test/console/ids'
import { createAgentFixture } from '@/test/fixtures/agent'

export const workflowRunId = '019a0000-0000-7000-8000-000000000002'
export const nodeExecutionId = '019a0000-0000-7000-8000-000000000003'
export const graphAttemptId = '019a0000-0000-7000-8000-000000000004'
export const otherExecutionId = '019a0000-0000-7000-8000-000000000005'
export const comparisonFileId = '019a0000-0000-7000-8000-000000000016'
export const chartFileId = '019a0000-0000-7000-8000-000000000019'
export const inventoryFileId = '019a0000-0000-7000-8000-000000000017'
export const draftFileId = '019a0000-0000-7000-8000-000000000018'
const inventoryCallId = '019a0000-0000-7000-8000-000000000013'
const failedCallId = '019a0000-0000-7000-8000-000000000008'
export const runParams = { app_id: TEST_APP_ID, workflow_run_id: workflowRunId }
export const callParams = { ...runParams, node_execution_id: nodeExecutionId }
export const analyst = createAgentFixture({
  id: '019a0000-0000-7000-8000-000000000007',
  name: 'Schedule analyst',
  icon: '🗓️',
  icon_type: 'emoji',
})
export const inventory = createAgentFixture({
  id: '019a0000-0000-7000-8000-000000000012',
  name: 'Inventory checker',
})
export const successfulCall: ConsoleCallLogDetail = {
  call_id: '019a0000-0000-7000-8000-000000000006',
  target_id: analyst.id,
  target_kind: 'dify',
  created_at: '2026-12-14T02:00:00Z',
  status: 'succeeded',
  status_details: { lifecycle_status: 'succeeded', terminal_at: '2026-12-14T02:00:01Z' },
  reply_state: 'received',
  input: { task: 'Check the available supply.' },
  output: { text: 'There are 120 units available.' },
  last_sequence: 1,
  messages: [
    { sequence: 1, type: 'progress', role: 'subagent', created_at: '2026-12-14T02:00:00Z' },
  ],
  target_execution: {
    agent_id: analyst.id,
    conversation_id: '019a0000-0000-7000-8000-000000000010',
    execution_id: '019a0000-0000-7000-8000-000000000011',
    message_id: '019a0000-0000-7000-8000-000000000006',
    status: 'succeeded',
  },
}
export const inventoryCall: ConsoleCallLogDetail = {
  ...successfulCall,
  call_id: inventoryCallId,
  target_id: inventory.id,
  status: 'failed',
  status_details: { lifecycle_status: 'failed' },
  output: 'Warehouse A has 120 units.',
  files: [
    {
      reference: 'inventory',
      name: 'inventory.csv',
      mime_type: 'text/csv',
      size: 512,
      availability: 'available',
      download_url: `/console/api/agent/${analyst.id}/logs/agent-calls/${successfulCall.call_id}/children/${inventoryCallId}/files/${inventoryFileId}`,
    },
  ],
  target_execution: {
    agent_id: inventory.id,
    conversation_id: '019a0000-0000-7000-8000-000000000014',
    execution_id: '019a0000-0000-7000-8000-000000000015',
    message_id: inventoryCallId,
    status: 'failed',
  },
}
export const timeoutMessage = 'Model provider request timed out. The Agent execution terminated.'
export const failedCall: ConsoleCallLogDetail = {
  call_id: failedCallId,
  target_id: analyst.id,
  target_kind: 'dify',
  created_at: '2026-12-14T02:00:02Z',
  status: 'failed',
  status_details: {
    lifecycle_status: 'failed',
    terminal_at: '2026-12-14T02:00:04Z',
    reason: 'native_model_provider_timeout',
  },
  error_message: timeoutMessage,
  reply_state: 'received',
  input: 'Check which suppliers can ship before Friday.',
  output: 'The first supplier can ship on Thursday.',
  files: [
    {
      reference: 'comparison',
      name: 'comparison.csv',
      mime_type: 'text/csv',
      size: 1200,
      variable_name: 'comparison',
      variable_type: 'file',
      availability: 'available',
      download_url: `/console/api/apps/${TEST_APP_ID}/workflow-app-logs/${workflowRunId}/agent-calls/${failedCallId}/files/${comparisonFileId}`,
    },
    {
      reference: 'chart',
      name: 'chart.png',
      mime_type: 'image/png',
      size: 68,
      availability: 'available',
      download_url: `/console/api/apps/${TEST_APP_ID}/workflow-app-logs/${workflowRunId}/agent-calls/${failedCallId}/files/${chartFileId}`,
    },
    {
      reference: 'quote',
      name: 'quote.txt',
      mime_type: 'text/plain',
      size: 512,
      variable_name: 'evidence',
      variable_type: 'array[file]',
      availability: 'permission_denied',
    },
    {
      reference: 'terms',
      name: 'terms.txt',
      mime_type: 'text/plain',
      size: 120,
      variable_name: 'evidence',
      variable_type: 'array[file]',
      availability: 'deleted',
    },
  ],
  previous_call_id: successfulCall.call_id,
  previous_location: {
    surface: 'workflow',
    ...callParams,
    call_id: successfulCall.call_id,
  },
}
export const retainedPreviewCall: ConsoleCallLogDetail = {
  ...successfulCall,
  status_details: { lifecycle_status: 'succeeded', terminal_at: '2026-12-14T02:00:03Z' },
  input: { task: 'Find the current stock.' },
  output: { text: 'Stock confirmed: 120 units.' },
  files: [
    {
      reference: 'stock',
      name: 'stock.csv',
      mime_type: 'text/csv',
      size: 9,
      availability: 'available',
      download_url: `/console/api/apps/${TEST_APP_ID}/workflows/draft/nodes/agent-node/last-run/${graphAttemptId}/agent-calls/${successfulCall.call_id}/files/${draftFileId}`,
    },
  ],
}
