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
import { collaborationManager } from '@/app/components/workflow/collaboration/core/collaboration-manager'
import { useCollaborativeWorkflow } from '@/app/components/workflow/hooks/use-collaborative-workflow'
import {
  useWorkflowHistory,
  WorkflowHistoryEvent,
} from '@/app/components/workflow/hooks/use-workflow-history'
import { BlockEnum } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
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

type Graph = {
  nodes: { id: string }[]
  edges: { id: string }[]
  replacement_id?: string | null
}

// The draft endpoint of the server: an import brings a new id, and a save needs the current hash and id.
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
const savedDraft = (): WorkflowResponse => ({
  ...createWorkflowResponseFixture({ hash: `hash-${server.state.version}` }),
  graph: { ...server.state.graph, replacement_id: server.state.replacementId },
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
        const { replacement_id: drawnOn } = input.body.graph
        if (input.body.hash !== savedDraft().hash || drawnOn !== server.state.replacementId) {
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
    history: ReturnType<typeof useWorkflowHistory>
    sync: ReturnType<typeof useNodesSyncDraft>
    run: ReturnType<typeof useWorkflowRun>
    refresh: ReturnType<typeof useWorkflowRefreshDraft>
  }>()
  function Probe() {
    const flow = useReactFlow()
    const canvas = useCollaborativeWorkflow()
    const history = useWorkflowHistory()
    const sync = useNodesSyncDraft()
    const run = useWorkflowRun()
    const refresh = useWorkflowRefreshDraft()
    useImperativeHandle(editor, () => ({ flow, canvas, history, sync, run, refresh }), [
      flow,
      canvas,
      history,
      sync,
      run,
      refresh,
    ])
    return null
  }
  const features = createFeaturesStore()
  const { nodes, edges } = graphOf('first')
  const { store } = renderWorkflowComponent(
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
  const current = () => ({ ...editor.current!, workflowStore: store })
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
  const rememberStep = async (past: number) => {
    act(() => current().history.saveStateToHistory(WorkflowHistoryEvent.NodeAdd))
    await waitFor(() => expect(store.temporal.getState().pastStates).toHaveLength(past))
  }
  const undo = () => {
    act(() => store.temporal.getState().undo())
    return stepIds(store.getState().workflowHistory!.nodes)
  }
  return { current, shownIds, draw, save, rememberStep, undo }
}

beforeEach(() => {
  vi.restoreAllMocks()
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

it('keeps the saves that waited behind the refused one off the import', async () => {
  const notice = vi.spyOn(toast, 'info')
  const { current, shownIds, draw } = openEditor()
  server.import(graphOf('imported'))
  await draw('mine')

  await act(async () => {
    const { doSyncWorkflowDraft } = current().sync
    await Promise.all([doSyncWorkflowDraft(), doSyncWorkflowDraft(), doSyncWorkflowDraft()])
  })

  await waitFor(() => expect(shownIds()).toEqual(['imported']))
  expect(savedNodeIds()).toEqual(['imported'])
  expect(notice).toHaveBeenCalledExactlyOnceWith('workflow.collaboration.draftReplaced')
})

it('shows an import also when the refused save asked for no refresh', async () => {
  const { current, shownIds, draw } = openEditor()
  server.import(graphOf('imported'))
  await draw('mine')

  await act(async () => {
    await current().sync.doSyncWorkflowDraft(true)
  })

  await waitFor(() => expect(shownIds()).toEqual(['imported']))
})

it('undoes back to an import, not to the graph before it', async () => {
  const { shownIds, draw, save, rememberStep, undo } = openEditor()
  await draw('mine')
  await rememberStep(1)
  server.import(graphOf('imported'))
  await save()
  await waitFor(() => expect(shownIds()).toEqual(['imported']))
  await draw('next')
  await rememberStep(1)

  expect(undo()).toEqual(['imported'])
  expect(undo()).toEqual(['imported'])
})

it('keeps the drawing when the page only fell behind its own save', async () => {
  const notice = vi.spyOn(toast, 'info')
  const { current, shownIds, draw, save } = openEditor()
  await act(async () => current().sync.syncWorkflowDraftWhenPageClose())
  await draw('mine')

  await save()
  expect(server.state.refused).toBe(1)
  expect(shownIds()).toEqual(['first', 'mine'])
  await save()

  expect(savedNodeIds()).toEqual(['first', 'mine'])
  expect(notice).not.toHaveBeenCalled()
})

it('still saves a drawing that waits while the page refreshes only its stamp', async () => {
  const { current, draw } = openEditor()
  await draw('mine')
  current()
    .workflowStore.getState()
    .debouncedSyncWorkflowDraft(() => {
      void current().sync.doSyncWorkflowDraft()
    })

  await act(async () => {
    await current().refresh.handleRefreshWorkflowDraft(true)
  })
  await act(async () => current().workflowStore.getState().debouncedSyncWorkflowDraft.flush?.())

  await waitFor(() => expect(savedNodeIds()).toEqual(['first', 'mine']))
})

it('keeps a newer import when the answer to an earlier refresh arrives late', async () => {
  const { current, shownIds, draw } = openEditor()
  server.import(graphOf('older'))
  const late = current().refresh.handleRefreshWorkflowDraft(true)
  server.import(graphOf('newer'))
  await act(async () => {
    await current().refresh.handleRefreshWorkflowDraft(true)
  })
  await draw('mine')

  await act(async () => {
    await late
  })

  expect(shownIds()).toEqual(['newer', 'mine'])
  expect(current().workflowStore.getState().isWorkflowDataLoaded).toBe(true)
})

it('tells once about an import that a tab finds when the user comes back to it', async () => {
  const notice = vi.spyOn(toast, 'info')
  const { current, shownIds } = openEditor()
  server.import(graphOf('imported'))

  await act(async () => {
    await Promise.all([
      current().refresh.handleRefreshWorkflowDraft(false, { tellIfReplaced: true }),
      current().refresh.handleRefreshWorkflowDraft(false, { tellIfReplaced: true }),
    ])
  })

  await waitFor(() => expect(shownIds()).toEqual(['imported']))
  expect(notice).toHaveBeenCalledOnce()
})

it('shows an import when the page is told to refresh only its stamp', async () => {
  const { current, shownIds } = openEditor()
  server.import(graphOf('imported'))

  await act(async () => {
    await current().refresh.handleRefreshWorkflowDraft(true)
  })

  await waitFor(() => expect(shownIds()).toEqual(['imported']))
})

it('has the shared graph loaded again when a restored version replaced it', async () => {
  const reload = vi.spyOn(collaborationManager, 'requireGraphReload').mockReturnValue(true)
  const notice = vi.spyOn(toast, 'info')
  const { current, shownIds } = openEditor()
  server.import(graphOf('restored'))

  await act(async () => {
    await current().refresh.handleRefreshWorkflowDraft()
  })
  expect(reload).toHaveBeenCalledOnce()
  expect(shownIds()).toEqual(['first'])

  await act(async () => {
    await current().refresh.handleRefreshWorkflowDraft(false, { shouldApply: () => true })
  })
  expect(reload).toHaveBeenCalledOnce()
  await waitFor(() => expect(shownIds()).toEqual(['restored']))
  expect(notice).not.toHaveBeenCalled()
  reload.mockRestore()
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
