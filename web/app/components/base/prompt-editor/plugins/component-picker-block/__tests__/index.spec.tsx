import type { LexicalEditor } from 'lexical'
import type {
  AgentOutputBlockType,
  ContextBlockType,
  CurrentBlockType,
  ErrorMessageBlockType,
  LastRunBlockType,
  QueryBlockType,
  VariableBlockType,
  WorkflowVariableBlockType,
} from '../../../types'
import type { NodeOutPutVar, Var } from '@/app/components/workflow/types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { ContentEditable } from '@lexical/react/LexicalContentEditable'
import { LexicalErrorBoundary } from '@lexical/react/LexicalErrorBoundary'
import { RichTextPlugin } from '@lexical/react/LexicalRichTextPlugin'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { $createParagraphNode, $createTextNode, $getRoot } from 'lexical'
import { useEffect, useMemo } from 'react'
import { GeneratorType } from '@/app/components/app/configuration/config/automatic/types'
import { VarType } from '@/app/components/workflow/types'
import { TestLexicalComposer } from '@/test/lexical'
import { INSERT_AGENT_OUTPUT_BLOCK_COMMAND } from '../../agent-output-block/commands'
import { INSERT_CURRENT_BLOCK_COMMAND } from '../../current-block/commands'
import { CustomTextNode } from '../../custom-text/node'
import { INSERT_ERROR_MESSAGE_BLOCK_COMMAND } from '../../error-message-block/commands'
import { INSERT_LAST_RUN_BLOCK_COMMAND } from '../../last-run-block/commands'
import { INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND } from '../../workflow-variable-block/commands'
import ComponentPicker from '../index'

function makeWorkflowNodeVar(variable: string, type: VarType, children?: Var['children']): Var {
  return { variable, type, children }
}

function makeWorkflowVarNode(nodeId: string, title: string, vars: Var[]): NodeOutPutVar {
  return { nodeId, title, vars }
}

function makeWorkflowVariableBlock(
  overrides: Partial<WorkflowVariableBlockType> = {},
  variables: NodeOutPutVar[] = [],
): WorkflowVariableBlockType {
  return { show: true, variables, ...overrides }
}

function createCaptures() {
  let editor: LexicalEditor | null = null
  return {
    get editor() {
      return editor
    },
    setEditor(value: LexicalEditor) {
      editor = value
    },
  }
}

type Captures = ReturnType<typeof createCaptures>

const CaptureEditor = ({ captures }: { captures: Captures }) => {
  const [editor] = useLexicalComposerContext()
  useEffect(() => {
    captures.setEditor(editor)
  }, [captures, editor])
  return null
}

const MinimalEditor = ({
  disableSlashPicker,
  disableBracePicker,
  contextBlock,
  queryBlock,
  variableBlock,
  workflowVariableBlock,
  agentOutputBlock,
  currentBlock,
  errorMessageBlock,
  lastRunBlock,
  captures,
}: {
  disableSlashPicker?: boolean
  disableBracePicker?: boolean
  contextBlock?: ContextBlockType
  queryBlock?: QueryBlockType
  variableBlock?: VariableBlockType
  workflowVariableBlock?: WorkflowVariableBlockType
  agentOutputBlock?: AgentOutputBlockType
  currentBlock?: CurrentBlockType
  errorMessageBlock?: ErrorMessageBlockType
  lastRunBlock?: LastRunBlockType
  captures: Captures
}) => {
  const initialConfig = useMemo(
    () => ({
      namespace: 'component-picker-unit',
      nodes: [CustomTextNode],
      onError: (e: Error) => {
        throw e
      },
    }),
    [],
  )

  return (
    <TestLexicalComposer initialConfig={initialConfig}>
      <RichTextPlugin
        contentEditable={<ContentEditable aria-label="Prompt editor" />}
        placeholder={null}
        ErrorBoundary={LexicalErrorBoundary}
      />
      <CaptureEditor captures={captures} />
      <ComponentPicker
        disableSlashPicker={disableSlashPicker}
        disableBracePicker={disableBracePicker}
        contextBlock={contextBlock}
        queryBlock={queryBlock}
        variableBlock={variableBlock}
        workflowVariableBlock={workflowVariableBlock}
        agentOutputBlock={agentOutputBlock}
        currentBlock={currentBlock}
        errorMessageBlock={errorMessageBlock}
        lastRunBlock={lastRunBlock}
      />
    </TestLexicalComposer>
  )
}

async function waitForEditor(captures: Captures): Promise<LexicalEditor> {
  await waitFor(() => {
    expect(captures.editor).not.toBeNull()
  })
  return captures.editor as LexicalEditor
}

async function setEditorText(editor: LexicalEditor, text: string): Promise<void> {
  await act(async () => {
    editor.update(
      () => {
        const root = $getRoot()
        root.clear()
        const paragraph = $createParagraphNode()
        const textNode = $createTextNode(text)
        paragraph.append(textNode)
        root.append(paragraph)
        textNode.selectEnd()
      },
      { discrete: true },
    )
  })
}

function readEditorText(editor: LexicalEditor): string {
  return editor.getEditorState().read(() => $getRoot().getTextContent())
}

describe('ComponentPicker command and selector normalization', () => {
  it('does not open when no option sections or workflow variables are enabled', async () => {
    const captures = createCaptures()
    render(<MinimalEditor disableSlashPicker captures={captures} />)

    const editor = await waitForEditor(captures)
    await setEditorText(editor, '{')

    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it.each(['{[', '[Open manual]({source_url})'])(
    'inserts the {{}} placeholder when choosing add-variable after "%s"',
    async (text) => {
      const user = userEvent.setup()
      const captures = createCaptures()
      render(
        <MinimalEditor
          disableSlashPicker
          variableBlock={{ show: true, variables: [] }}
          captures={captures}
        />,
      )

      const editor = await waitForEditor(captures)
      await setEditorText(editor, text)

      const addVariable = await screen.findByRole('option', {
        name: 'common.promptEditor.variable.modal.add',
      })
      await user.click(addVariable)

      await waitFor(() => expect(readEditorText(editor)).toContain('{{}}'))
    },
  )

  it('dispatches flat variable commands for current, error_message, and last_run', async () => {
    const captures = createCaptures()
    render(
      <MinimalEditor
        disableBracePicker
        workflowVariableBlock={makeWorkflowVariableBlock({}, [
          makeWorkflowVarNode('node-output', 'Node Output', [
            makeWorkflowNodeVar('output', VarType.string),
          ]),
        ])}
        currentBlock={{ show: true, generatorType: GeneratorType.prompt }}
        errorMessageBlock={{ show: true }}
        lastRunBlock={{ show: true }}
        captures={captures}
      />,
    )

    const editor = await waitForEditor(captures)
    const dispatchSpy = vi.spyOn(editor, 'dispatchCommand')

    for (const [label, command] of [
      ['current_prompt', INSERT_CURRENT_BLOCK_COMMAND],
      ['error_message', INSERT_ERROR_MESSAGE_BLOCK_COMMAND],
      ['last_run', INSERT_LAST_RUN_BLOCK_COMMAND],
    ] as const) {
      await setEditorText(editor, '/')
      const option = await screen.findByText(label)
      fireEvent.click(option)
      expect(dispatchSpy).toHaveBeenCalledWith(command, undefined)
      await waitFor(() => expect(readEditorText(editor)).toBe(''))
    }
  })

  it.each<[string, string, string[]]>([
    ['start', 'sys.files', ['sys', 'files', 'name']],
    ['env', 'env.PROFILE', ['env', 'PROFILE', 'name']],
    ['conversation', 'conversation.PROFILE', ['conversation', 'PROFILE', 'name']],
    ['rag', 'rag.PROFILE', ['rag', 'PROFILE', 'name']],
    ['source.with.dots', 'payload', ['source.with.dots', 'payload', 'name']],
  ])(
    'normalizes and guards nested selector for %s / %s',
    async (nodeId, variableName, expectedSelector) => {
      const captures = createCaptures()
      const user = userEvent.setup()
      const variable = {
        ...makeWorkflowNodeVar(variableName, VarType.object, [
          makeWorkflowNodeVar('name', VarType.string),
          makeWorkflowNodeVar('blocked', VarType.number),
        ]),
        des: variableName,
      }
      const filterVar = vi.fn((_variable: Var, selector: string[]) => selector.at(-1) === 'name')
      render(
        <MinimalEditor
          disableBracePicker
          workflowVariableBlock={makeWorkflowVariableBlock({ filterVar }, [
            makeWorkflowVarNode(nodeId, 'Source', [variable]),
          ])}
          captures={captures}
        />,
      )
      const editor = await waitForEditor(captures)
      const dispatchSpy = vi.spyOn(editor, 'dispatchCommand')
      await setEditorText(editor, '/')
      const root = document.querySelector(`[title="${variableName}"]`)
      expect(root).not.toBeNull()
      await user.hover(root as HTMLElement)
      await user.click(await screen.findByText('blocked'))
      expect(filterVar).toHaveBeenCalledWith(
        expect.objectContaining({ variable: 'blocked', type: VarType.number }),
        [...expectedSelector.slice(0, -1), 'blocked'],
      )
      expect(readEditorText(editor)).toBe('/')
      expect(dispatchSpy).not.toHaveBeenCalledWith(
        INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND,
        expect.anything(),
      )

      await user.click(screen.getByText('name'))
      expect(filterVar).toHaveBeenCalledWith(
        expect.objectContaining({ variable: 'name', type: VarType.string }),
        expectedSelector,
      )
      expect(dispatchSpy).toHaveBeenCalledWith(
        INSERT_WORKFLOW_VARIABLE_BLOCK_COMMAND,
        expectedSelector,
      )
      await waitFor(() => expect(readEditorText(editor)).toBe(''))
    },
  )

  it('dispatches agent output insertion and clears slash trigger state', async () => {
    const captures = createCaptures()
    render(
      <MinimalEditor
        disableBracePicker
        workflowVariableBlock={makeWorkflowVariableBlock({}, [
          makeWorkflowVarNode('node-1', 'Node 1', [makeWorkflowNodeVar('output', VarType.string)]),
        ])}
        agentOutputBlock={{ show: true, outputs: [], onChange: vi.fn() }}
        captures={captures}
      />,
    )

    const editor = await waitForEditor(captures)
    const dispatchSpy = vi.spyOn(editor, 'dispatchCommand')

    await setEditorText(editor, '/')
    const newOutputAction = await screen.findByText(
      'workflowAgent.nodes.agent.outputVars.newOutput',
    )
    fireEvent.click(newOutputAction)

    expect(dispatchSpy).toHaveBeenCalledWith(INSERT_AGENT_OUTPUT_BLOCK_COMMAND, undefined)
    await waitFor(() => {
      expect(readEditorText(editor)).toBe('')
      expect(
        screen.queryByText('workflowAgent.nodes.agent.outputVars.newOutput'),
      ).not.toBeInTheDocument()
    })
  })
})
