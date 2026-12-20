import type { SnippetWorkflowResponse } from '@dify/contracts/api/console/snippets/types.gen'
import type { Node } from '../../../types'
import { act } from '@testing-library/react'
import { useStoreApi } from 'reactflow'
import { consoleQuery } from '@/service/console'
import { createTestQueryClient } from '@/test/query-client'
import { createNode } from '../../../__tests__/fixtures'
import { renderWorkflowCanvasHook } from '../../../__tests__/workflow-test-env'
import HumanInputV2Default from '../../../nodes/human-input-v2/default'
import HumanInputDefault from '../../../nodes/human-input/default'
import { BlockEnum } from '../../../types'
import { useInsertSnippet } from '../use-insert-snippet'

const releaseGate = vi.hoisted(() => ({ enabled: true }))
vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  get ENABLE_HITL_IM() {
    return releaseGate.enabled
  },
}))

// Usage accounting is a service boundary; graph insertion and its stores stay real.
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.customizedSnippets.bySnippetId.useCount.increment.post': async () => ({
        use_count: 1,
      }),
    }),
  }
})

const approval = (id: string, version?: '2') =>
  createNode({
    id,
    data: {
      ...(version ? HumanInputV2Default : HumanInputDefault).defaultValue,
      type: BlockEnum.HumanInput,
      title: 'Approval',
    },
  })
const createSnippetWorkflowFixture = (
  graph: SnippetWorkflowResponse['graph'],
): SnippetWorkflowResponse => ({
  conversation_variables: [],
  created_at: 0,
  environment_variables: [],
  features: {},
  graph,
  hash: 'hash-1',
  id: 'snippet-1',
  marked_comment: '',
  marked_name: '',
  rag_pipeline_variables: [],
  tool_published: false,
  updated_at: 0,
  version: '1',
})

function setup(nodes: Node[], insertedNode: Node) {
  const queryClient = createTestQueryClient()
  queryClient.setQueryData(
    consoleQuery.snippets.bySnippetId.workflows.publish.get.queryKey({
      input: { params: { snippet_id: 'snippet-1' } },
    }),
    createSnippetWorkflowFixture({ nodes: [insertedNode], edges: [] }),
  )
  return renderWorkflowCanvasHook(
    () => ({
      ...useInsertSnippet(),
      canvas: useStoreApi(),
    }),
    {
      nodes,
      edges: [],
      queryClient,
      historyStore: { nodes, edges: [] },
      hooksStoreProps: { doSyncWorkflowDraft: async () => null },
    },
  )
}

beforeEach(() => {
  releaseGate.enabled = true
  vi.useFakeTimers()
})
afterEach(() => {
  vi.clearAllTimers()
  vi.useRealTimers()
})

async function runGateOffSnippetInsertion(existing: Node, inserted: Node) {
  releaseGate.enabled = false
  const { result } = setup([existing], inserted)
  const before = result.current.canvas.getState().getNodes()

  await act(async () => result.current.handleInsertSnippet('snippet-1'))

  return {
    before,
    nodes: result.current.canvas.getState().getNodes(),
    edges: result.current.canvas.getState().edges,
  }
}

it('allows legacy snippet approvals when the release gate is off', async () => {
  const existing = approval('existing-legacy')
  const inserted = approval('snippet-approval')
  const { nodes, edges } = await runGateOffSnippetInsertion(existing, inserted)

  expect(nodes).toHaveLength(2)
  expect(nodes[0]).toMatchObject({ id: existing.id, data: existing.data })
  expect(nodes[1]?.id).not.toBe(inserted.id)
  expect(nodes[1]?.data).toMatchObject(inserted.data)
  expect(edges).toEqual([])
})

it('blocks Human Input v2 snippet approvals when the release gate is off', async () => {
  const existing = createNode({ id: 'existing-code' })
  const inserted = approval('snippet-approval', '2')
  const { before, nodes, edges } = await runGateOffSnippetInsertion(existing, inserted)

  expect(nodes).toEqual(before)
  expect(edges).toEqual([])
})

it('preserves the graph when a legacy draft blocks a Human Input v2 snippet', async () => {
  const { result } = setup([approval('legacy-human-input')], approval('snippet-human-input', '2'))
  const before = result.current.canvas.getState().getNodes()

  let inserted: boolean | undefined
  await act(async () => {
    inserted = await result.current.handleInsertSnippet('snippet-1')
    await vi.advanceTimersByTimeAsync(600)
  })

  expect(inserted).toBe(false)
  expect(result.current.canvas.getState().getNodes()).toEqual(before)
  expect(result.current.canvas.getState().edges).toEqual([])
})
