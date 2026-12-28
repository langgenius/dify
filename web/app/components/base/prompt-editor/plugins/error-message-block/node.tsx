import type { NodeKey, SerializedLexicalNode } from 'lexical'
import { DecoratorNode } from 'lexical'
import { ERROR_MESSAGE_BLOCK_NODE_TYPE } from './commands'
import ErrorMessageBlockComponent from './component'

export class ErrorMessageBlockNode extends DecoratorNode<React.JSX.Element> {
  static override getType(): string {
    return ERROR_MESSAGE_BLOCK_NODE_TYPE
  }

  static override clone(node: ErrorMessageBlockNode): ErrorMessageBlockNode {
    return new ErrorMessageBlockNode(node.getKey())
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
    return <ErrorMessageBlockComponent nodeKey={this.getKey()} />
  }

  static override importJSON(): ErrorMessageBlockNode {
    const node = $createErrorMessageBlockNode()

    return node
  }

  override exportJSON(): SerializedLexicalNode {
    return {
      ...super.exportJSON(),
      type: 'error-message-block',
    }
  }

  override getTextContent(): string {
    return '{{#error_message#}}'
  }
}
export function $createErrorMessageBlockNode(): ErrorMessageBlockNode {
  return new ErrorMessageBlockNode()
}
