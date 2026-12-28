import type { SerializedLexicalNode } from 'lexical'
import { DecoratorNode } from 'lexical'
import QueryBlockComponent from './component'

export class QueryBlockNode extends DecoratorNode<React.JSX.Element> {
  static override getType(): string {
    return 'query-block'
  }

  static override clone(node: QueryBlockNode): QueryBlockNode {
    return new QueryBlockNode(node.__key)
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
    return <QueryBlockComponent nodeKey={this.getKey()} />
  }

  static override importJSON(): QueryBlockNode {
    const node = $createQueryBlockNode()

    return node
  }

  override exportJSON(): SerializedLexicalNode {
    return {
      ...super.exportJSON(),
      type: 'query-block',
    }
  }

  override getTextContent(): string {
    return '{{#query#}}'
  }
}
export function $createQueryBlockNode(): QueryBlockNode {
  return new QueryBlockNode()
}
