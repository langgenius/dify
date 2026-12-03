import { cn } from '@langgenius/dify-ui/cn'
import { createFileRoute, Link } from '@tanstack/react-router'
import { navigation } from '../site/navigation'
import { focusRingClassName } from '../ui/focus'
import { DocsMain } from '../ui/layout'

export const Route = createFileRoute('/')({
  head: () => ({ meta: [{ title: 'Dify UI' }] }),
  component: Home,
})

function Home() {
  return (
    <DocsMain>
      <article className="docs-prose pt-8 pb-24 lg:pt-10">
        <h1 tabIndex={-1} className="docs-title text-text-primary outline-hidden">
          Dify UI
        </h1>
        <p data-measure="" className="docs-lead mt-2 mb-8 text-text-tertiary">
          The design system of Dify&apos;s frontend: React primitives built on Base UI, design
          tokens and Tailwind CSS styles.
        </p>
        {navigation
          .filter((section) => section.pages.length > 0)
          .map((section) => (
            <section key={section.id} aria-labelledby={`home-${section.id}`}>
              <h2 id={`home-${section.id}`} className="docs-h2 mt-12 mb-3 text-text-primary">
                {section.title}
              </h2>
              <ul className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-2">
                {section.pages.map((page) => (
                  <li key={page.slug}>
                    <Link
                      to="/$section/$slug"
                      params={{ section: section.id, slug: page.slug }}
                      className={cn(
                        'docs-small flex min-h-10 items-center rounded-lg border border-divider-regular px-3 py-2 font-medium text-text-primary hover:bg-state-base-hover',
                        focusRingClassName,
                      )}
                    >
                      {page.title}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
      </article>
    </DocsMain>
  )
}
