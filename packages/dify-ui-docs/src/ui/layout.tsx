import type { TOCItemType } from 'fumadocs-core/toc'
import type * as React from 'react'
import { Link } from '@tanstack/react-router'
import { navigation } from '../site/navigation'
import { ThemeToggle } from './theme-toggle'
import { Toc } from './toc'

function SideNav() {
  return (
    <nav aria-label="Documentation" className="docs-sidenav">
      {navigation
        .filter((section) => section.pages.length > 0)
        .map((section) => (
          <section key={section.id} aria-labelledby={`nav-${section.id}`}>
            <h2 id={`nav-${section.id}`}>{section.title}</h2>
            <ul>
              {section.pages.map((page) => (
                <li key={page.slug}>
                  <Link to="/$section/$slug" params={{ section: section.id, slug: page.slug }}>
                    {page.title}
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
    </nav>
  )
}

function DocsShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="docs-shell">
      <a href="#main" className="docs-skip-link">
        Skip to content
      </a>
      <header className="docs-header">
        <Link to="/">Dify UI</Link>
        <ThemeToggle />
      </header>
      <SideNav />
      <main id="main" tabIndex={-1}>
        {children}
      </main>
    </div>
  )
}

function DocsArticle({
  title,
  description,
  toc,
  children,
}: {
  title: string
  description: string
  toc: TOCItemType[]
  children: React.ReactNode
}) {
  return (
    <div className="docs-article-grid">
      <article className="docs-prose">
        <h1>{title}</h1>
        <p className="docs-lead">{description}</p>
        {children}
      </article>
      <Toc items={toc} />
    </div>
  )
}

export { DocsArticle, DocsShell }
