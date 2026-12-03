import type * as React from 'react'

type CodeBlockProps = React.ComponentProps<'pre'> & {
  title?: string
}

function CodeBlock({ title, ...props }: CodeBlockProps) {
  return (
    <figure className="docs-code-block">
      {title && <figcaption>{title}</figcaption>}
      <pre {...props} />
    </figure>
  )
}

export { CodeBlock }
