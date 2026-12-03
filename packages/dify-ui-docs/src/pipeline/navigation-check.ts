import type { NavigationEntry } from '../site/navigation'
import fs from 'node:fs'
import path from 'node:path'
import { pageKey } from '../site/navigation'

type ContentPage = {
  key: string
  title: string | null
}

function readContentPages(contentDir: string): ContentPage[] {
  return fs
    .readdirSync(contentDir, { withFileTypes: true })
    .filter((section) => section.isDirectory())
    .flatMap((section) =>
      fs
        .readdirSync(path.join(contentDir, section.name), { withFileTypes: true })
        .filter((page) => page.isDirectory())
        .flatMap((page) => {
          const file = path.join(contentDir, section.name, page.name, 'page.mdx')
          if (!fs.existsSync(file)) return []
          const title =
            /^title:[ \t]*(\S.*)$/m.exec(fs.readFileSync(file, 'utf8'))?.[1]?.trim() ?? null
          return [{ key: pageKey(section.name, page.name), title }]
        }),
    )
}

function compareNavigation(entries: readonly NavigationEntry[], pages: readonly ContentPage[]) {
  const problems: string[] = []
  const byKey = new Map(pages.map((page) => [page.key, page]))
  const navigationKeys = new Set<string>()
  for (const entry of entries) {
    const key = pageKey(entry.section, entry.slug)
    navigationKeys.add(key)
    const page = byKey.get(key)
    if (!page) problems.push(`Navigation lists ${key}, but content/${key}/page.mdx does not exist`)
    else if (page.title !== entry.title)
      problems.push(
        `content/${key}/page.mdx has the title "${page.title}", navigation says "${entry.title}"`,
      )
  }
  for (const page of pages) {
    if (!navigationKeys.has(page.key))
      problems.push(`content/${page.key}/page.mdx is not listed in src/site/navigation.ts`)
  }
  return problems
}

export { compareNavigation, readContentPages }
