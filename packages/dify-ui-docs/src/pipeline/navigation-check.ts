import { globSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { z } from 'zod'
import { readExportTargets } from './api/dify-ui'

const metaSchema = z.object({ pages: z.array(z.string()) })

function compareMetaEntries(metaPath: string, entries: string[], actual: string[]) {
  const problems: string[] = []
  const seen = new Set<string>()
  for (const entry of entries) {
    if (seen.has(entry)) problems.push(`${metaPath} lists ${entry} more than once`)
    if (!actual.includes(entry)) problems.push(`${metaPath} lists missing ${entry}`)
    seen.add(entry)
  }
  for (const entry of actual) {
    if (!seen.has(entry)) problems.push(`${metaPath} does not list ${entry}`)
  }
  return problems
}

function compareExportDocs(exportSlugs: Iterable<string>, docSlugs: Iterable<string>) {
  const problems: string[] = []
  const publicExports = new Set(exportSlugs)
  const documented = new Set<string>()
  for (const slug of docSlugs) {
    if (documented.has(slug)) {
      problems.push(`Duplicate documentation page "${slug}" across components and utilities`)
    }
    documented.add(slug)
  }
  for (const slug of publicExports) {
    if (!documented.has(slug)) {
      problems.push(
        `Public export "${slug}" is missing a documentation page under content/components/${slug}/index.mdx or content/utilities/${slug}/index.mdx`,
      )
    }
  }
  for (const slug of documented) {
    if (!publicExports.has(slug)) {
      problems.push(
        `Documentation page "${slug}" does not match any public subpath export in packages/dify-ui/package.json`,
      )
    }
  }
  return problems
}

function checkExportDocs(
  contentDir: string,
  exportSlugs: Iterable<string> = readExportTargets().keys(),
) {
  const pages = globSync('{components,utilities}/*/index.mdx', { cwd: contentDir })
  const docSlugs = pages
    .map((file) => file.split(path.sep).join('/').split('/')[1])
    .filter((slug): slug is string => Boolean(slug))
  return compareExportDocs(exportSlugs, docSlugs)
}

function checkNavigation(contentDir: string) {
  const pages = globSync('**/index.mdx', { cwd: contentDir })
  const sections = new Map<string, string[]>()
  const problems: string[] = []
  for (const file of pages) {
    const [section, slug, name] = file.split('/')
    if (!section || !slug || name !== 'index.mdx' || file.split('/').length !== 3) {
      problems.push(`Invalid documentation page: ${file}`)
      continue
    }
    const entries = sections.get(section) ?? []
    entries.push(slug)
    sections.set(section, entries)
  }
  const checkMeta = (metaPath: string, actual: string[]) => {
    try {
      const { pages } = metaSchema.parse(
        JSON.parse(readFileSync(path.join(contentDir, metaPath), 'utf8')),
      )
      problems.push(...compareMetaEntries(metaPath, pages, actual))
    } catch (error) {
      problems.push(`${metaPath}: ${String(error)}`)
    }
  }
  checkMeta('meta.json', [...sections.keys()])
  for (const [section, entries] of sections) checkMeta(`${section}/meta.json`, entries)
  return problems
}

export { checkExportDocs, checkNavigation, compareExportDocs, compareMetaEntries }
