import type { ApiReferenceProps } from '../mdx/contract'

function ApiReference({ children }: ApiReferenceProps) {
  return <div className="docs-api-reference">{children}</div>
}

export { ApiReference }
