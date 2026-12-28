import type { RefObject } from 'react'
import type { ReactFlowInstance } from 'reactflow'
import type { ToolNodeType } from '../types'
import type { Node as WorkflowNode } from '@/app/components/workflow/types'
import { act, screen } from '@testing-library/react'
import { createRef, useImperativeHandle } from 'react'
import ReactFlow, { ReactFlowProvider, useReactFlow } from 'reactflow'
import { CollectionType } from '@/app/components/tools/types'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { BlockEnum } from '@/app/components/workflow/types'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { seedToolProviders } from '@/test/console/tool-providers'
import Node from '../node'

const createNodeData = (overrides: Partial<ToolNodeType> = {}): ToolNodeType => ({
  title: 'Google Search',
  desc: '',
  type: BlockEnum.Tool,
  provider_id: 'google_search',
  provider_type: CollectionType.builtIn,
  provider_name: 'Google Search',
  tool_name: 'google_search',
  tool_label: 'Google Search',
  tool_parameters: {},
  tool_configurations: {},
  ...overrides,
})

function GraphApi({ graphRef }: { graphRef: RefObject<ReactFlowInstance | null> }) {
  const graph = useReactFlow()
  useImperativeHandle(graphRef, () => graph, [graph])
  return null
}

function renderTool(
  data: ToolNodeType,
  {
    authorized = true,
    nodes = [],
    providerIds = [data.provider_id],
  }: { authorized?: boolean; nodes?: WorkflowNode[]; providerIds?: string[] } = {},
) {
  const { queryClient } = createConsoleQueryWrapper()
  seedToolProviders(queryClient, {
    builtInTools: providerIds.map((id) =>
      createToolProviderFixture({
        id,
        name: id,
        allow_delete: true,
        is_team_authorization: authorized,
      }),
    ),
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  const graph = createRef<ReactFlowInstance>()
  const content = (nodeData: ToolNodeType) => (
    <ReactFlowProvider>
      <ReactFlow defaultNodes={nodes} />
      <GraphApi graphRef={graph} />
      <Node id="tool-node-1" data={nodeData} />
    </ReactFlowProvider>
  )
  const view = renderWorkflowComponent(content(data), { queryClient })
  return { ...view, graph, update: (nodeData: ToolNodeType) => view.rerender(content(nodeData)) }
}

describe('ToolNode', () => {
  it('keeps configuration rows visible for a provider that requires authorization', () => {
    renderTool(
      createNodeData({
        tool_configurations: { region: { value: 'us' } },
      }),
      { authorized: false },
    )

    expect(screen.getByText('region')).toBeInTheDocument()
    expect(screen.getByText('us')).toBeInTheDocument()
    expect(screen.getByText('workflow.nodes.tool.authorizationRequired')).toBeInTheDocument()
  })

  it('renders multi-select configuration values', () => {
    renderTool(
      createNodeData({
        tool_configurations: { formats: { type: 'constant', value: ['png', 'svg'] } },
      }),
    )

    expect(screen.getByText('png, svg')).toBeInTheDocument()
  })

  describe('Configuration summaries', () => {
    it('subscribes to real React Flow node updates for the rendered canvas summary', () => {
      const upstream = createNode({ id: 'upload', data: { title: 'Upload' } })
      const data = createNodeData({
        tool_configurations: {
          file: { type: 'variable', value: ['upload', 'files'] },
          model: {
            type: 'constant',
            value: { provider: 'openai', model: 'gpt-4o', model_type: 'llm' },
          },
        },
      })
      const { graph } = renderTool(data)
      expect(screen.getByText('upload, files')).toBeInTheDocument()
      act(() => graph.current?.setNodes([upstream]))
      expect(screen.getByText('Upload / files')).toBeInTheDocument()
      expect(screen.getByText('gpt-4o')).toBeInTheDocument()
      act(() =>
        graph.current?.setNodes([
          { ...upstream, data: { ...upstream.data, title: 'Renamed upload' } },
        ]),
      )
      expect(screen.getByText('Renamed upload / files')).toBeInTheDocument()
      act(() => graph.current?.setNodes([]))
      expect(screen.getByText('upload, files')).toBeInTheDocument()
    })

    it('resolves a file variable to its upstream node title and nested variable path', () => {
      renderTool(
        createNodeData({
          tool_configurations: {
            file: { type: 'variable', value: ['1730000000', 'files', 'document'] },
          },
        }),
        {
          nodes: [createNode({ id: '1730000000', data: { title: 'Uploaded documents' } })],
        },
      )
      expect(screen.getByText('Uploaded documents / files.document')).toBeInTheDocument()
      expect(screen.queryByText('1730000000, files, document')).not.toBeInTheDocument()
    })

    it('keeps an unresolved variable selector readable', () => {
      renderTool(
        createNodeData({
          tool_configurations: { file: { type: 'variable', value: ['deleted-node', 'files'] } },
        }),
      )
      expect(screen.getByText('deleted-node, files')).toBeInTheDocument()
    })

    it('does not resolve constant multi-select choices as node identifiers', () => {
      renderTool(
        createNodeData({
          tool_configurations: { formats: { type: 'constant', value: ['png', 'svg'] } },
        }),
        {
          nodes: [createNode({ id: 'png', data: { title: 'Unrelated node' } })],
        },
      )
      expect(screen.getByText('png, svg')).toBeInTheDocument()
      expect(screen.queryByText('Unrelated node / svg')).not.toBeInTheDocument()
    })

    it('renders the selected model from a constant model-selector value', () => {
      renderTool(
        createNodeData({
          tool_configurations: {
            model: {
              type: 'constant',
              value: { provider: 'openai', model: 'gpt-4o', model_type: 'llm' },
            },
          },
        }),
      )
      expect(screen.getByText('gpt-4o')).toBeInTheDocument()
    })

    it('updates the variable summary when the upstream node is renamed', () => {
      const upstream = createNode({ id: 'source', data: { title: 'Original title' } })
      const data = createNodeData({
        tool_configurations: { file: { type: 'variable', value: ['source', 'files'] } },
      })
      const { graph, update } = renderTool(data, { nodes: [upstream] })
      expect(screen.getByText('Original title / files')).toBeInTheDocument()
      act(() =>
        graph.current?.setNodes([
          { ...upstream, data: { ...upstream.data, title: 'Renamed source' } },
        ]),
      )
      update({ ...data })
      expect(screen.getByText('Renamed source / files')).toBeInTheDocument()
      expect(screen.queryByText('Original title / files')).not.toBeInTheDocument()
    })
  })

  it('updates App user errors on the canvas from saved node data', () => {
    const data = createNodeData()
    const { update } = renderTool(data, { authorized: false })
    expect(screen.getByText('workflow.nodes.tool.authorizationRequired')).toBeInTheDocument()
    const appUser = createNodeData({
      credential_source: 'end_user',
      end_user_auth: { allowed_credential_types: ['oauth2', 'api-key'], purpose: '' },
    })
    update(appUser)
    expect(screen.getByText('plugin.auth.appUser.clientRequired')).toBeInTheDocument()
    expect(screen.getByText('plugin.auth.appUser.descriptionRequired')).toBeInTheDocument()
    expect(screen.queryByText('workflow.nodes.tool.authorizationRequired')).not.toBeInTheDocument()

    update({ ...appUser, end_user_auth: { allowed_credential_types: ['api-key'], purpose: '' } })
    expect(screen.queryByText('plugin.auth.appUser.clientRequired')).not.toBeInTheDocument()
    expect(screen.getByText('plugin.auth.appUser.descriptionRequired')).toBeInTheDocument()

    update({
      ...appUser,
      end_user_auth: { allowed_credential_types: ['api-key'], purpose: 'Find repositories' },
    })
    expect(screen.queryByText('plugin.auth.appUser.descriptionRequired')).not.toBeInTheDocument()
    expect(screen.queryByText('workflow.nodes.tool.authorizationRequired')).not.toBeInTheDocument()

    update({ ...appUser, end_user_auth: { allowed_credential_types: [], purpose: ' ' } })
    expect(screen.getByText('plugin.auth.appUser.selectMethod')).toBeInTheDocument()
    expect(screen.getByText('plugin.auth.appUser.descriptionRequired')).toBeInTheDocument()
    expect(screen.queryByText('plugin.auth.appUser.clientRequired')).not.toBeInTheDocument()

    update(data)
    expect(screen.getByText('workflow.nodes.tool.authorizationRequired')).toBeInTheDocument()
    expect(screen.queryByText('plugin.auth.appUser.selectMethod')).not.toBeInTheDocument()
    expect(screen.queryByText('plugin.auth.appUser.descriptionRequired')).not.toBeInTheDocument()
  })
})

it('does not repeat its Reuse source App user or Workspace authorization errors on the canvas', () => {
  const data = createNodeData({ credential_source: 'reuse_node', reuse_node_id: 'auth-source' })
  const source = createNode({
    id: 'auth-source',
    data: createNodeData({
      credential_source: 'end_user',
      end_user_auth: { allowed_credential_types: ['oauth2', 'api-key'], purpose: '' },
    }),
  })
  const { graph } = renderTool(data, { authorized: false, nodes: [source] })
  expect(screen.queryByText('plugin.auth.appUser.clientRequired')).not.toBeInTheDocument()
  expect(screen.queryByText('plugin.auth.appUser.descriptionRequired')).not.toBeInTheDocument()
  expect(screen.queryByText('workflow.nodes.tool.authorizationRequired')).not.toBeInTheDocument()
  act(() =>
    graph.current?.setNodes([
      {
        ...source,
        data: {
          ...source.data,
          end_user_auth: { allowed_credential_types: [], purpose: 'Find repositories' },
        },
      },
    ]),
  )
  expect(screen.queryByText('plugin.auth.appUser.descriptionRequired')).not.toBeInTheDocument()
  expect(screen.queryByText('plugin.auth.appUser.selectMethod')).not.toBeInTheDocument()
  expect(screen.queryByText('workflow.nodes.tool.authorizationRequired')).not.toBeInTheDocument()
  act(() =>
    graph.current?.setNodes([
      {
        ...source,
        data: { ...source.data, credential_source: 'workspace', end_user_auth: undefined },
      },
    ]),
  )
  expect(screen.queryByText('workflow.nodes.tool.authorizationRequired')).not.toBeInTheDocument()
})

it('shows the invalid Reuse reference on the canvas instead of a Workspace authorization error', () => {
  renderTool(createNodeData({ credential_source: 'reuse_node', reuse_node_id: 'removed' }), {
    authorized: false,
  })
  expect(screen.getByText('workflow.panel.selectReuseNode')).toBeVisible()
  expect(screen.queryByText('workflow.nodes.tool.authorizationRequired')).not.toBeInTheDocument()
})
