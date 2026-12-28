import type { LexicalEditor } from 'lexical'
import type { ComponentProps } from 'react'
import type { WorkflowNodesMap, WorkflowVariableBlockType } from '../../../types'
import type WorkflowVariableBlockComponent from '../component'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { ContentEditable } from '@lexical/react/LexicalContentEditable'
import { LexicalErrorBoundary } from '@lexical/react/LexicalErrorBoundary'
import { RichTextPlugin } from '@lexical/react/LexicalRichTextPlugin'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { $createParagraphNode, $getRoot } from 'lexical'
import { useStoreApi } from 'reactflow'
import { renderWorkflowFlowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { Type } from '@/app/components/workflow/nodes/llm/types'
import { BlockEnum, VarType } from '@/app/components/workflow/types'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { TestLexicalComposer } from '@/test/lexical'
import { UPDATE_WORKFLOW_NODES_MAP } from '../commands'
import { WorkflowVariableWarningContext } from '../context'
import { $createWorkflowVariableBlockNode, WorkflowVariableBlockNode } from '../node'

type Props = Omit<ComponentProps<typeof WorkflowVariableBlockComponent>, 'nodeKey'>
const nodeMap: WorkflowNodesMap = {
  'node-1': {
    title: 'Node A',
    type: BlockEnum.LLM,
    width: 200,
    height: 100,
    position: { x: 50, y: 80 },
  },
}
const availableVariables = [
  { nodeId: 'node-1', title: 'Node A', vars: [{ variable: 'output', type: VarType.string }] },
]

function renderVariables(props: Props[], hasContainer = true) {
  let flowStore: ReturnType<typeof useStoreApi>
  let editor: LexicalEditor
  function Capture() {
    ;[editor] = useLexicalComposerContext()
    flowStore = useStoreApi()
    return null
  }
  const { queryClient } = createConsoleQueryWrapper()
  queryClient.setQueryData(consoleQuery.workspaces.current.modelProviders.summary.get.queryKey(), {
    data: [],
    plugins: {},
  })
  const renderEditor = (getWarning?: WorkflowVariableBlockType['getWarning']) => (
    <div id={hasContainer ? 'workflow-container' : undefined}>
      <WorkflowVariableWarningContext value={getWarning}>
        <TestLexicalComposer
          initialConfig={{
            namespace: 'workflow-variable-test',
            nodes: [WorkflowVariableBlockNode],
            onError: (error: Error) => {
              throw error
            },
            editorState: () => {
              $getRoot().append(
                $createParagraphNode().append(
                  ...props.map((props) =>
                    $createWorkflowVariableBlockNode(
                      props.variables,
                      props.workflowNodesMap,
                      props.getVarType,
                      props.availableVariables,
                    ),
                  ),
                ),
              )
            },
          }}
        >
          <RichTextPlugin
            contentEditable={<ContentEditable aria-label="Prompt" />}
            ErrorBoundary={LexicalErrorBoundary}
          />
          <Capture />
        </TestLexicalComposer>
      </WorkflowVariableWarningContext>
    </div>
  )
  const view = renderWorkflowFlowComponent(renderEditor(), {
    queryClient,
    reactFlowProps: { fitView: false, defaultViewport: { x: 0, y: 0, zoom: 2 } },
  })
  const container = document.getElementById('workflow-container')
  if (container) {
    Object.defineProperty(container, 'clientWidth', { value: 1000, configurable: true })
    Object.defineProperty(container, 'clientHeight', { value: 800, configurable: true })
  }
  return {
    ...view,
    editor: editor!,
    flowStore: flowStore!,
    rerenderWarning: (getWarning?: WorkflowVariableBlockType['getWarning']) =>
      view.rerender(renderEditor(getWarning)),
  }
}

describe('WorkflowVariableBlockComponent', () => {
  it('requests a canvas jump to the referenced node while preserving zoom', async () => {
    const user = userEvent.setup()
    const { flowStore } = renderVariables([
      { variables: ['node-1', 'output'], workflowNodesMap: nodeMap, availableVariables },
    ])
    await user.click(await screen.findByText('output'))
    await waitFor(() => expect(flowStore.getState().transform).toEqual([0, 140, 2]))
  })

  it('jumps to where the referenced node was moved', async () => {
    const user = userEvent.setup()
    const { flowStore } = renderVariables([
      { variables: ['node-1', 'output'], workflowNodesMap: nodeMap, availableVariables },
    ])
    act(() =>
      flowStore.getState().setNodes([{ id: 'node-1', data: {}, position: { x: 150, y: 180 } }]),
    )
    await user.click(await screen.findByText('output'))
    await waitFor(() => expect(flowStore.getState().transform).toEqual([-200, -60, 2]))
  })

  it('updates every rendered variable after a workflow node-map broadcast', async () => {
    const user = userEvent.setup()
    const { editor } = renderVariables([
      { variables: ['node-1', 'output'], workflowNodesMap: nodeMap, availableVariables },
      {
        variables: ['node-2', 'result'],
        workflowNodesMap: { 'node-2': { ...nodeMap['node-1']!, title: 'Node B' } },
        availableVariables: [],
      },
    ])
    expect(await screen.findByText('Node A')).toBeInTheDocument()
    expect(screen.getByText('Node B')).toBeInTheDocument()
    act(() => {
      editor.dispatchCommand(UPDATE_WORKFLOW_NODES_MAP, {
        workflowNodesMap: {
          'node-1': { ...nodeMap['node-1']!, title: 'Renamed A' },
          'node-2': { ...nodeMap['node-1']!, title: 'Renamed B' },
        },
        availableVariables: [
          {
            nodeId: 'node-2',
            title: 'Renamed B',
            vars: [{ variable: 'result', type: VarType.string }],
          },
        ],
      })
    })
    expect(await screen.findByText('Renamed A')).toBeInTheDocument()
    expect(screen.getByText('Renamed B')).toBeInTheDocument()
    expect(screen.queryByText('Node A')).not.toBeInTheDocument()
    expect(screen.queryByText('Node B')).not.toBeInTheDocument()
    await user.hover(screen.getByText('output'))
    expect(await screen.findByText('workflow.errorMsg.invalidVariable')).toBeInTheDocument()
  })

  it('shows an invalid variable warning when the referenced output is unavailable', async () => {
    const user = userEvent.setup()
    renderVariables([
      { variables: ['node-1', 'missing'], workflowNodesMap: nodeMap, availableVariables },
    ])
    await user.hover(await screen.findByText('missing'))
    expect(await screen.findByText('workflow.errorMsg.invalidVariable')).toBeInTheDocument()
  })

  it('updates an existing token warning when input capabilities change without changing its reference', async () => {
    const user = userEvent.setup()
    const { editor, rerenderWarning } = renderVariables([
      { variables: ['node-1', 'output'], workflowNodesMap: nodeMap, availableVariables },
    ])
    const warning = 'This agent does not support this input type'
    rerenderWarning((selector) => (selector[1] === 'output' ? warning : undefined))
    await user.hover(await screen.findByText('output'))
    expect(await screen.findByText(warning)).toBeVisible()
    expect(editor.getEditorState().read(() => $getRoot().getTextContent())).toBe(
      '{{#node-1.output#}}',
    )

    await user.unhover(screen.getByText('output'))
    rerenderWarning()
    await user.hover(screen.getByText('output'))
    await waitFor(() => expect(screen.queryByText(warning)).not.toBeInTheDocument())
    expect(editor.getEditorState().read(() => $getRoot().getTextContent())).toBe(
      '{{#node-1.output#}}',
    )
  })

  it('keeps canvas jump attached after a warning dynamically toggles the tooltip wrapper', async () => {
    const user = userEvent.setup()
    const { flowStore, rerenderWarning } = renderVariables([
      { variables: ['node-1', 'output'], workflowNodesMap: nodeMap, availableVariables },
    ])
    await screen.findByText('output')
    rerenderWarning(() => 'Temporary warning')
    await user.click(screen.getByText('output'))
    await waitFor(() => expect(flowStore.getState().transform).toEqual([0, 140, 2]))
  })

  it('previews the type from the latest resolver after a broadcast', async () => {
    const user = userEvent.setup()
    const { editor } = renderVariables([
      {
        variables: ['node-1', 'output', 'field'],
        workflowNodesMap: nodeMap,
        availableVariables,
        getVarType: () => Type.number,
      },
    ])
    await screen.findByText('field')
    act(() => {
      editor.dispatchCommand(UPDATE_WORKFLOW_NODES_MAP, {
        workflowNodesMap: nodeMap,
        availableVariables,
        getVarType: () => Type.boolean,
      })
    })
    await user.hover(screen.getByText('field'))
    expect(await screen.findByText('boolean')).toBeInTheDocument()
    expect(screen.queryByText('number')).not.toBeInTheDocument()
  })

  it('shows the nested path and computed type in the real preview', async () => {
    const user = userEvent.setup()
    const getVarType = () => Type.number
    renderVariables([
      {
        variables: ['node-1', 'output', 'field'],
        workflowNodesMap: nodeMap,
        availableVariables,
        getVarType,
      },
    ])
    await user.hover(await screen.findByText('field'))
    expect(await screen.findByText('output')).toBeInTheDocument()
    expect(screen.getByText('number')).toBeInTheDocument()
  })

  it.each(['env', 'conversation', 'sys', 'rag'])(
    'renders a %s variable without a source node and does not jump to the canvas',
    async (namespace) => {
      const user = userEvent.setup()
      const variables = namespace === 'rag' ? ['rag', 'shared', 'answer'] : [namespace, 'answer']
      const { flowStore } = renderVariables([{ variables, workflowNodesMap: {} }])
      const label = await screen.findByText(namespace === 'sys' ? 'sys.answer' : 'answer')
      await user.click(label)
      expect(flowStore.getState().transform).toEqual([0, 0, 2])
      expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()
    },
  )

  it('does not jump when the canvas container is absent', async () => {
    const user = userEvent.setup()
    const { flowStore } = renderVariables(
      [{ variables: ['node-1', 'output'], workflowNodesMap: nodeMap, availableVariables }],
      false,
    )
    await user.click(await screen.findByText('output'))
    expect(flowStore.getState().transform).toEqual([0, 0, 2])
  })

  it('keeps the viewport finite when a source node has not been measured', async () => {
    const user = userEvent.setup()
    const { flowStore } = renderVariables([
      {
        variables: ['node-1', 'output'],
        workflowNodesMap: {
          'node-1': { ...nodeMap['node-1']!, width: undefined, height: undefined },
        },
        availableVariables,
      },
    ])
    await user.click(await screen.findByText('output'))
    await waitFor(() => expect(flowStore.getState().transform).toEqual([200, 240, 2]))
  })
})
