import type { SerializedLexicalNode } from 'lexical'
import { DecoratorNode } from 'lexical'
import RequestURLBlockComponent from './component'

export class RequestURLBlockNode extends DecoratorNode<React.JSX.Element> {
  static override getType(): string {
    return 'request-url-block'
  }

  static override clone(node: RequestURLBlockNode): RequestURLBlockNode {
    return new RequestURLBlockNode(node.__key)
  }

  override isInline(): boolean {
    return true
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
    return <RequestURLBlockComponent nodeKey={this.getKey()} />
  }

  static override importJSON(): RequestURLBlockNode {
    const node = $createRequestURLBlockNode()

    return node
  }

  override exportJSON(): SerializedLexicalNode {
    return {
      ...super.exportJSON(),
      type: 'request-url-block',
    }
  }

  override getTextContent(): string {
    return '{{#url#}}'
  }
}
export function $createRequestURLBlockNode(): RequestURLBlockNode {
  return new RequestURLBlockNode()
}
