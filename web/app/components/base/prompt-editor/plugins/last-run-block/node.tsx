import type { NodeKey, SerializedLexicalNode } from 'lexical'
import { DecoratorNode } from 'lexical'
import { LAST_RUN_BLOCK_NODE_TYPE } from './commands'
import LastRunBlockComponent from './component'

export class LastRunBlockNode extends DecoratorNode<React.JSX.Element> {
  static override getType(): string {
    return LAST_RUN_BLOCK_NODE_TYPE
  }

  static override clone(node: LastRunBlockNode): LastRunBlockNode {
    return new LastRunBlockNode(node.getKey())
  }

  override isInline(): boolean {
    return true
  }

  constructor(key?: NodeKey) {
    super(key)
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
    return <LastRunBlockComponent nodeKey={this.getKey()} />
  }

  static override importJSON(): LastRunBlockNode {
    const node = $createLastRunBlockNode()

    return node
  }

  override exportJSON(): SerializedLexicalNode {
    return {
      ...super.exportJSON(),
      type: 'last-run-block',
    }
  }

  override getTextContent(): string {
    return '{{#last_run#}}'
  }
}
export function $createLastRunBlockNode(): LastRunBlockNode {
  return new LastRunBlockNode()
}
