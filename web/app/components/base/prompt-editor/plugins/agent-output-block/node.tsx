import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { LexicalEditor, LexicalNode, NodeKey, SerializedLexicalNode } from 'lexical'
import type { CommitAgentOutputNodePayload } from './component'
import type { AgentOutputTypeOptionValue } from './utils'
import { $getNodeByKey, $getRoot, DecoratorNode } from 'lexical'
import { $placeCaretAfterNode } from '../inline-trigger-menu/match'
import AgentOutputBlockComponent from './component'
import { getAgentOutputToken, replaceAgentOutputName } from './utils'

function commitAgentOutputNode(
  editor: LexicalEditor,
  nodeKey: string,
  previousName: string,
  {
    trimmedName,
    nextType,
    keepEditing,
    nextOutputs,
    onChange,
    openTypeSelectOnEdit,
    selectAfterCommit,
  }: CommitAgentOutputNodePayload,
): { didCommit: boolean; nextPrompt?: string } {
  let didCommit = false
  let nextPrompt: string | undefined
  editor.update(() => {
    const node = $getNodeByKey(nodeKey)
    if (!$isAgentOutputBlockNode(node)) return

    const currentPrompt = $getRoot()
      .getChildren()
      .map((child) => child.getTextContent())
      .join('\n')
    node.setOutput(
      trimmedName,
      nextType,
      keepEditing,
      nextOutputs,
      onChange,
      false,
      openTypeSelectOnEdit,
    )
    if (selectAfterCommit) $placeCaretAfterNode(node)
    nextPrompt = replaceAgentOutputName(currentPrompt, previousName, trimmedName)
    didCommit = true
  })

  return { didCommit, nextPrompt }
}

function clearAgentOutputTypeSelectOpen(editor: LexicalEditor, nodeKey: string) {
  editor.update(() => {
    const node = $getNodeByKey(nodeKey)
    if ($isAgentOutputBlockNode(node)) node.setOpenTypeSelectOnEdit(false)
  })
}

type SerializedNode = SerializedLexicalNode & {
  name: string
  outputType: AgentOutputTypeOptionValue
}

export class AgentOutputBlockNode extends DecoratorNode<React.JSX.Element> {
  __name: string
  __outputType: AgentOutputTypeOptionValue
  __isEditing: boolean
  __selectNameOnEdit: boolean
  __openTypeSelectOnEdit: boolean
  __outputs: DeclaredOutputConfig[]
  __onChange?: (outputs: DeclaredOutputConfig[], prompt?: string) => void

  static override getType(): string {
    return 'agent-output-block'
  }

  static override clone(node: AgentOutputBlockNode): AgentOutputBlockNode {
    return new AgentOutputBlockNode(
      node.__name,
      node.__outputType,
      node.__isEditing,
      node.__selectNameOnEdit,
      node.__openTypeSelectOnEdit,
      node.__outputs,
      node.__onChange,
      node.__key,
    )
  }

  override isInline(): boolean {
    return true
  }

  constructor(
    name: string,
    outputType: AgentOutputTypeOptionValue,
    isEditing = false,
    selectNameOnEdit = isEditing,
    openTypeSelectOnEdit = false,
    outputs: DeclaredOutputConfig[] = [],
    onChange?: (outputs: DeclaredOutputConfig[], prompt?: string) => void,
    key?: NodeKey,
  ) {
    super(key)

    this.__name = name
    this.__outputType = outputType
    this.__isEditing = isEditing
    this.__selectNameOnEdit = selectNameOnEdit
    this.__openTypeSelectOnEdit = openTypeSelectOnEdit
    this.__outputs = outputs
    this.__onChange = onChange
  }

  override createDOM(): HTMLElement {
    const span = document.createElement('span')
    span.classList.add('inline-flex', 'items-center', 'align-middle')
    return span
  }

  override updateDOM(): false {
    return false
  }

  override decorate(): React.JSX.Element {
    return (
      <AgentOutputBlockComponent
        nodeKey={this.getKey()}
        name={this.getName()}
        outputType={this.getOutputType()}
        isEditing={this.isEditing()}
        selectNameOnEdit={this.shouldSelectNameOnEdit()}
        openTypeSelectOnEdit={this.shouldOpenTypeSelectOnEdit()}
        outputs={this.getOutputs()}
        onChange={this.getOnChange()}
        commitNode={commitAgentOutputNode}
        clearTypeSelectOpen={clearAgentOutputTypeSelectOpen}
      />
    )
  }

  static override importJSON(serializedNode: SerializedNode): AgentOutputBlockNode {
    return $createAgentOutputBlockNode(serializedNode.name, serializedNode.outputType)
  }

  override exportJSON(): SerializedNode {
    return {
      ...super.exportJSON(),
      type: 'agent-output-block',
      name: this.getName(),
      outputType: this.getOutputType(),
    }
  }

  getName(): string {
    return this.getLatest().__name
  }

  getOutputType(): AgentOutputTypeOptionValue {
    return this.getLatest().__outputType
  }

  isEditing(): boolean {
    return this.getLatest().__isEditing
  }

  shouldSelectNameOnEdit(): boolean {
    return this.getLatest().__selectNameOnEdit
  }

  shouldOpenTypeSelectOnEdit(): boolean {
    return this.getLatest().__openTypeSelectOnEdit
  }

  getOutputs(): DeclaredOutputConfig[] {
    return this.getLatest().__outputs
  }

  getOnChange(): ((outputs: DeclaredOutputConfig[], prompt?: string) => void) | undefined {
    return this.getLatest().__onChange
  }

  setOutput(
    name: string,
    outputType: AgentOutputTypeOptionValue,
    isEditing: boolean,
    outputs: DeclaredOutputConfig[],
    onChange?: (outputs: DeclaredOutputConfig[], prompt?: string) => void,
    selectNameOnEdit = false,
    openTypeSelectOnEdit = false,
  ): this {
    const writable = this.getWritable()
    writable.__name = name
    writable.__outputType = outputType
    writable.__isEditing = isEditing
    writable.__selectNameOnEdit = selectNameOnEdit
    writable.__openTypeSelectOnEdit = openTypeSelectOnEdit
    writable.__outputs = outputs
    writable.__onChange = onChange
    return writable
  }

  setOpenTypeSelectOnEdit(openTypeSelectOnEdit: boolean): this {
    const writable = this.getWritable()
    writable.__openTypeSelectOnEdit = openTypeSelectOnEdit
    return writable
  }

  override getTextContent(): string {
    return getAgentOutputToken(this.getName())
  }
}

export function $createAgentOutputBlockNode(
  name: string,
  outputType: AgentOutputTypeOptionValue = 'string',
  isEditing = false,
  outputs: DeclaredOutputConfig[] = [],
  onChange?: (outputs: DeclaredOutputConfig[], prompt?: string) => void,
  selectNameOnEdit = isEditing,
  openTypeSelectOnEdit = false,
): AgentOutputBlockNode {
  return new AgentOutputBlockNode(
    name,
    outputType,
    isEditing,
    selectNameOnEdit,
    openTypeSelectOnEdit,
    outputs,
    onChange,
  )
}

function $isAgentOutputBlockNode(
  node: AgentOutputBlockNode | LexicalNode | null | undefined,
): node is AgentOutputBlockNode {
  return node instanceof AgentOutputBlockNode
}
