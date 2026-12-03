import type { TOCItemType } from 'fumadocs-core/toc'

function Toc({ items }: { items: TOCItemType[] }) {
  if (items.length === 0) return null
  return (
    <nav aria-label="On this page" className="docs-toc">
      <h2>On this page</h2>
      <ul>
        {items.map((item) => (
          <li key={item.url} data-depth={item.depth}>
            <a href={item.url}>{item.title}</a>
          </li>
        ))}
      </ul>
    </nav>
  )
}

export { Toc }
