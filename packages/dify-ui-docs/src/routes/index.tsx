import { createFileRoute, Link } from '@tanstack/react-router'
import { navigation } from '../site/navigation'

export const Route = createFileRoute('/')({
  component: Home,
})

function Home() {
  return (
    <div className="docs-prose">
      <h1>Dify UI</h1>
      <p className="docs-lead">
        The design system of Dify&apos;s frontend: React primitives built on Base UI, design tokens
        and Tailwind CSS styles.
      </p>
      {navigation
        .filter((section) => section.pages.length > 0)
        .map((section) => (
          <section key={section.id}>
            <h2>{section.title}</h2>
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
    </div>
  )
}
