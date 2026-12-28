import type { Edge, Node } from '../types'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { ReactFlowProvider, useStoreApi } from 'reactflow'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { consoleQuery } from '@/service/console'
import { TEST_APP_ID } from '@/test/console/ids'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/navigation'
import { WorkflowContextProvider } from '../context'
import DatasetsDetailProvider from '../datasets-detail-store/provider'
import { useDatasetsDetailStore } from '../datasets-detail-store/store'
import { fullWorkflowAccessControl } from '../hooks-store/store'
import WorkflowWithDefaultContext, { Workflow } from '../index'
import { useStore } from '../store/workflow'
import { BlockEnum } from '../types'
import { useWorkflowHistoryStore } from '../workflow-history-store'
import { renderWorkflowComponent } from './workflow-test-env'

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflows: {
          draft: { variables: { get: () => ({ items: [], total: 0 }) } },
        },
      },
    },
  },
})

const nodes: Node[] = [
  {
    id: 'node-start',
    type: 'custom',
    position: { x: 0, y: 0 },
    data: {
      title: 'Start',
      desc: '',
      type: BlockEnum.Start,
    },
  },
]

const edges: Edge[] = [
  {
    id: 'edge-1',
    source: 'node-start',
    target: 'node-end',
    sourceHandle: null,
    targetHandle: null,
    type: 'custom',
    data: {
      sourceType: BlockEnum.Start,
      targetType: BlockEnum.End,
    },
  },
]

const ContextConsumer = () => {
  const { store } = useWorkflowHistoryStore()
  const historyNodeCount = useStore((state) => state.workflowHistory.nodes.length)
  const datasetCount = useDatasetsDetailStore((state) => Object.keys(state.datasetsDetail).length)
  const reactFlowStore = useStoreApi()
  const advanceWorkflowHistory = () => {
    const currentHistory = store.getState()
    store.setState({
      ...currentHistory,
      nodes: [
        ...currentHistory.nodes,
        {
          ...nodes[0]!,
          id: 'node-next',
        },
      ],
    })
  }

  return (
    <>
      <div>
        {`history:${historyNodeCount}`}
        {` datasets:${datasetCount}`}
        {` reactflow:${String(!!reactFlowStore)}`}
      </div>
      <label>
        Local draft
        <input aria-label="Local draft" />
      </label>
      <button onClick={advanceWorkflowHistory}>Advance workflow history</button>
    </>
  )
}

const HistoryAtMountConsumer = () => {
  const { store } = useWorkflowHistoryStore()
  const [nodeIds] = useState(() =>
    store
      .getState()
      .nodes.map((node) => node.id)
      .join(','),
  )

  return <div>{`history-at-mount:${nodeIds}`}</div>
}

const WorkflowRemountHarness = () => {
  const [useReplacementHistory, setUseReplacementHistory] = useState(false)
  const replacementNodes = useReplacementHistory
    ? [
        {
          ...nodes[0]!,
          id: 'node-replacement',
        },
      ]
    : nodes

  return (
    <>
      <button type="button" onClick={() => setUseReplacementHistory(true)}>
        Remount workflow
      </button>
      <WorkflowWithDefaultContext
        key={useReplacementHistory ? 'replacement' : 'initial'}
        nodes={replacementNodes}
        edges={edges}
      >
        <HistoryAtMountConsumer />
      </WorkflowWithDefaultContext>
    </>
  )
}

describe('WorkflowWithDefaultContext', () => {
  it('keeps its children mounted when workflow history advances after initialization', async () => {
    const user = userEvent.setup()

    render(
      <WorkflowContextProvider>
        <WorkflowWithDefaultContext nodes={nodes} edges={edges}>
          <ContextConsumer />
        </WorkflowWithDefaultContext>
      </WorkflowContextProvider>,
    )

    const draft = screen.getByRole('textbox', { name: 'Local draft' })
    await user.type(draft, 'Unsaved work')
    await user.click(screen.getByRole('button', { name: 'Advance workflow history' }))

    expect(screen.getByText('history:2 datasets:0 reactflow:true')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Local draft' })).toHaveValue('Unsaved work')
  })

  it('initializes new history before mounting children again in the same workflow store', async () => {
    const user = userEvent.setup()

    render(
      <WorkflowContextProvider>
        <WorkflowRemountHarness />
      </WorkflowContextProvider>,
    )

    expect(screen.getByText('history-at-mount:node-start')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Remount workflow' }))

    expect(screen.getByText('history-at-mount:node-replacement')).toBeInTheDocument()
  })

  const renderWorkflowToolbar = (
    mode: 'workflow' | 'advanced-chat',
    pointAndTalkEnabled?: boolean,
  ) => {
    const { queryClient } = createConsoleQueryWrapper({
      appDslVersion: '0.6.0',
      features:
        pointAndTalkEnabled === undefined
          ? undefined
          : { workflow_point_and_talk_enabled: pointAndTalkEnabled },
    })
    seedModelProviderQueries(queryClient)
    queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
    seedToolProviders(queryClient, {
      builtInTools: [],
      customTools: [],
      workflowTools: [],
      mcpTools: [],
    })
    const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/workflow` })

    return renderWorkflowComponent(
      <NavigationProvider>
        <EventEmitterContextProvider>
          <DatasetsDetailProvider nodes={[]}>
            <ReactFlowProvider>
              <div style={{ width: 800, height: 600 }}>
                <Workflow nodes={[]} edges={[]} />
              </div>
            </ReactFlowProvider>
          </DatasetsDetailProvider>
        </EventEmitterContextProvider>
      </NavigationProvider>,
      {
        queryClient,
        historyStore: { nodes: [], edges: [] },
        hooksStoreProps: { accessControl: fullWorkflowAccessControl },
        resource: { kind: 'app', appId: TEST_APP_ID, mode },
      },
    )
  }

  it.each(['workflow', 'advanced-chat'] as const)(
    'renders the Point and Talk toolbar entry by default for an editable %s app',
    async (mode) => {
      fake.console.apps.byAppId.workflows.draft.variables.get.mockClear()
      renderWorkflowToolbar(mode)

      expect(
        screen.getByRole('button', { name: 'workflow.pointAndTalk.label' }),
      ).toBeInTheDocument()
      await waitFor(() =>
        expect(fake.console.apps.byAppId.workflows.draft.variables.get).toHaveBeenCalled(),
      )
    },
  )

  // spec: workflow-point-and-talk/disable-point-and-talk-for-a-deployment
  it.each(['workflow', 'advanced-chat'] as const)(
    'hides the Point and Talk toolbar entry on %s when workflow_point_and_talk_enabled is false',
    async (mode) => {
      fake.console.apps.byAppId.workflows.draft.variables.get.mockClear()
      renderWorkflowToolbar(mode, false)

      expect(
        screen.queryByRole('button', { name: 'workflow.pointAndTalk.label' }),
      ).not.toBeInTheDocument()
      await waitFor(() =>
        expect(fake.console.apps.byAppId.workflows.draft.variables.get).toHaveBeenCalled(),
      )
    },
  )
})
