import type { WorkflowResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactFlowInstance } from 'reactflow'
import { act, waitFor } from '@testing-library/react'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { createRef, useImperativeHandle } from 'react'
import { useReactFlow } from 'reactflow'
import { createFeaturesStore, FeaturesContext } from '@/app/components/base/features/store'
import WorkflowWithDefaultContext, { Workflow } from '@/app/components/workflow'
import { createNode, createStartNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import { BlockEnum } from '@/app/components/workflow/types'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createWorkflowResponseFixture } from '@/test/fixtures/workflow-response'
import { useNodesSyncDraft } from '../use-nodes-sync-draft'
import { useWorkflowRefreshDraft } from '../use-workflow-refresh-draft'
import { useWorkflowRun } from '../use-workflow-run'

type Graph = { nodes: { id: string }[]; edges: { id: string }[] }

// The draft endpoint of the server: a save needs the current hash, an import brings a new id.
const server = vi.hoisted(() => {
  const state = {
    graph: { nodes: [], edges: [] } as Graph,
    version: 1,
    replacementId: null as string | null,
    refused: 0,
  }
  return {
    state,
    save: (graph: Graph) => {
      state.graph = graph
      state.version += 1
    },
    import: (graph: Graph) => {
      state.graph = graph
      state.version += 1
      state.replacementId = `import-${state.version}`
    },
  }
})

vi.mock('@/next/navigation', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/next/navigation')>()),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => '/app/app-1/workflow',
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}))

const node = (id: string) =>
  createNode({ id, width: 240, height: 100, data: { type: BlockEnum.Code, title: id } })
const start = createStartNode({ id: 'start', width: 240, height: 100, data: { variables: [] } })
const graphOf = (...ids: string[]) => ({ nodes: [start, ...ids.map(node)], edges: [] })
const savedDraft = (): WorkflowResponse & { replacement_id: string | null } => ({
  ...createWorkflowResponseFixture({ hash: `hash-${server.state.version}` }),
  graph: server.state.graph,
  replacement_id: server.state.replacementId,
})
const stepIds = (nodes: { id: string }[]) =>
  nodes.map(({ id }) => id).filter((id) => id !== start.id)
const savedNodeIds = () => stepIds(server.state.graph.nodes)

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { apps } = await import('@dify/contracts/api/console/apps/orpc.gen')
  const { validateDefinedErrors } = await import('@/service/console/defined-errors')
  const validate = validateDefinedErrors({ apps })
  const path = ['apps', 'byAppId', 'workflows', 'draft']
  const get = (input: unknown) =>
    validate({ context: {}, input, path: [...path, 'get'], next: async () => savedDraft() })
  const post = (input: { body: { graph: Graph; hash?: string | null } }) =>
    validate({
      context: {},
      input,
      path: [...path, 'post'],
      next: async () => {
        if (input.body.hash !== savedDraft().hash) {
          server.state.refused += 1
          throw createHttpError(new Response(null, { status: 409 }), {
            code: 'draft_workflow_not_sync',
            message: 'Workflow not synced.',
            status: 409,
          })
        }
        server.save(input.body.graph)
        return { result: 'success', hash: savedDraft().hash, updated_at: 1 }
      },
    })
  return {
    ...actual,
    consoleClient: { apps: { byAppId: { workflows: { draft: { get, post } } } } },
  }
})

function openEditor() {
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, {
    builtInTools: [],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
  queryClient.setQueryData(consoleQuery.workspaces.current.agentProviders.get.queryKey(), [])
  queryClient.setQueryData(consoleQuery.workspaces.current.triggers.get.queryKey({ input: {} }), [])
  seedAppDetail(queryClient, createAppDetailFixture({ id: 'app-1', mode: 'workflow' }))
  const editor = createRef<{
    flow: ReactFlowInstance
    canvas: ReturnType<typeof useCollaborativeWorkflow>
    sync: ReturnType<typeof useNodesSyncDraft>
    run: ReturnType<typeof useWorkflowRun>
    refresh: ReturnType<typeof useWorkflowRefreshDraft>
  }>()
  function Probe() {
    const flow = useReactFlow()
    const canvas = useCollaborativeWorkflow()
    const sync = useNodesSyncDraft()
    const run = useWorkflowRun()
    const refresh = useWorkflowRefreshDraft()
    useImperativeHandle(editor, () => ({ flow, canvas, sync, run, refresh }), [
      flow,
      canvas,
      sync,
      run,
      refresh,
    ])
    return null
  }
  const features = createFeaturesStore()
  const { nodes, edges } = graphOf('first')
  renderWorkflowComponent(
    <NuqsTestingAdapter>
      <EventEmitterContextProvider>
        <FeaturesContext value={features}>
          <WorkflowWithDefaultContext nodes={nodes} edges={edges}>
            <Workflow nodes={nodes} edges={edges}>
              <Probe />
            </Workflow>
          </WorkflowWithDefaultContext>
        </FeaturesContext>
      </EventEmitterContextProvider>
    </NuqsTestingAdapter>,
    {
      queryClient,
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
      initialStoreState: {
        nodes,
        isWorkflowDataLoaded: true,
        syncWorkflowDraftHash: savedDraft().hash,
        draftReplacementId: server.state.replacementId,
      },
    },
  )
  const current = () => editor.current!
  const shownIds = () => stepIds(current().flow.getNodes())
  const draw = (id: string) =>
    act(async () => {
      const { nodes, setNodes } = current().canvas.getState()
      setNodes([...nodes, node(id)])
    })
  const save = () =>
    act(async () => {
      await current().sync.doSyncWorkflowDraft()
    })
  return { current, shownIds, draw, save }
}

beforeEach(() => {
  Object.assign(server.state, {
    graph: graphOf('first'),
    version: 1,
    replacementId: null,
    refused: 0,
  })
})

it('shows an import instead of saving the old graph over it', async () => {
  const { shownIds, draw, save } = openEditor()
  server.import(graphOf('imported'))

  await draw('mine')
  await save()
  await waitFor(() => expect(shownIds()).toEqual(['imported']))
  await draw('next')
  await save()

  expect(savedNodeIds()).toEqual(['imported', 'next'])
})

it('drops the saves that waited behind the refused one', async () => {
  const { current, shownIds, draw } = openEditor()
  server.import(graphOf('imported'))
  await draw('mine')

  await act(async () => {
    const { doSyncWorkflowDraft } = current().sync
    await Promise.all([doSyncWorkflowDraft(), doSyncWorkflowDraft(), doSyncWorkflowDraft()])
  })

  await waitFor(() => expect(shownIds()).toEqual(['imported']))
  expect(savedNodeIds()).toEqual(['imported'])
})

it('keeps the drawing when the page only fell behind its own save', async () => {
  const { current, shownIds, draw, save } = openEditor()
  await act(async () => current().sync.syncWorkflowDraftWhenPageClose())
  await draw('mine')

  await save()
  expect(server.state.refused).toBe(1)
  expect(shownIds()).toEqual(['first', 'mine'])
  await save()

  expect(savedNodeIds()).toEqual(['first', 'mine'])
})

it('shows an import when the page is told to refresh only its stamp', async () => {
  const { current, shownIds } = openEditor()
  server.import(graphOf('imported'))

  await act(async () => {
    await current().refresh.handleRefreshWorkflowDraft(true)
  })

  await waitFor(() => expect(shownIds()).toEqual(['imported']))
})

it('shows the import, not the backup, when a preview that covered it closes', async () => {
  const { current, shownIds } = openEditor()
  await act(async () => current().run.handleBackupDraft())
  server.import(graphOf('imported'))
  await act(async () => {
    await current().refresh.handleRefreshWorkflowDraft(true)
  })

  await act(async () => current().run.handleLoadBackupDraft())

  await waitFor(() => expect(shownIds()).toEqual(['imported']))
})
