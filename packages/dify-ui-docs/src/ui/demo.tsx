import type { DemoProps } from '../mdx/contract'

function Demo({ component: Preview, children }: DemoProps) {
  return (
    <section className="docs-demo" aria-label="Example">
      <div className="docs-demo-preview">
        <Preview />
      </div>
      {children}
    </section>
  )
}

export { Demo }
