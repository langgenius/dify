import type { Definition, Html, Image, Link, Text } from 'mdast'
import assert from 'node:assert/strict'
import {
  existsSync,
  globSync,
  mkdirSync,
  readFileSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs'
import path from 'node:path'
import { llms } from 'fumadocs-core/source'
import { fromMarkdown } from 'mdast-util-from-markdown'
import { visit } from 'unist-util-visit'
import { createNavigation } from '../site/navigation-model'
import { markdownPath } from '../site/paths'
import { absoluteUrl, resolveSiteUrl, siteName } from '../site/seo'
import { readContentSource } from './content-source'

/** Documentation sections kept on the site for maintainers, omitted from the published npm package. */
const EXCLUDED_PACKAGE_SECTIONS: ReadonlySet<string> = new Set(['contributing'])

const UNRENDERED_JSX_PATTERN = /<\/?[A-Z][\w.]*(?=[\s/>])/

type ExportPackageDocsOptions = {
  contentDir: string
  distDir: string
  outDir: string
  packageName: string
  origin?: string
  version?: string
  excludedSections?: ReadonlySet<string>
}

type ExportPackageDocsResult = {
  pages: string[]
  files: string[]
}

type VerifyPackageDocsOptions = {
  outDir: string
  expectedPages: readonly string[]
  excludedSections?: ReadonlySet<string>
  heading?: string
}

type SourceEdit = {
  start: number
  end: number
  text: string
}

type UrlNode = Link | Image | Definition

function skipWhitespace(source: string, index: number, limit: number): number {
  let cursor = index
  while (cursor < limit && /[\t\n\r ]/.test(source[cursor]!)) cursor += 1
  return cursor
}

function findUnescapedSequence(
  source: string,
  start: number,
  limit: number,
  sequence: string,
): number {
  for (let index = start; index <= limit - sequence.length; index++) {
    if (source[index] === '\\') {
      index += 1
      continue
    }
    if (source.startsWith(sequence, index)) return index
  }
  return -1
}

function scanAngleDestination(source: string, openAngle: number, limit: number): [number, number] {
  const start = openAngle + 1
  for (let index = start; index < limit; index++) {
    if (source[index] === '\\') {
      index += 1
      continue
    }
    if (source[index] === '>') return [start, index]
  }
  return [start, limit]
}

function scanBareInlineDestination(source: string, start: number, limit: number): [number, number] {
  let depth = 0
  let index = start
  while (index < limit) {
    const ch = source[index]!
    if (ch === '\\') {
      index += 2
      continue
    }
    if (/[\t\n\r ]/.test(ch)) break
    if (ch === '(') {
      depth += 1
    } else if (ch === ')') {
      if (depth === 0) break
      depth -= 1
    }
    index += 1
  }
  return [start, index]
}

function scanBareDefinitionDestination(
  source: string,
  start: number,
  limit: number,
): [number, number] {
  let index = start
  while (index < limit) {
    const ch = source[index]!
    if (ch === '\\') {
      index += 2
      continue
    }
    if (/[\t\n\r ]/.test(ch)) break
    index += 1
  }
  return [start, index]
}

function findDestinationRange(source: string, node: UrlNode): [number, number] | null {
  const start = node.position?.start.offset
  const end = node.position?.end.offset
  if (start === undefined || end === undefined) return null

  if (node.type === 'definition') {
    const delimiter = findUnescapedSequence(source, start + 1, end, ']:')
    if (delimiter === -1) return null
    const destStart = skipWhitespace(source, delimiter + 2, end)
    if (destStart >= end) return null
    return source[destStart] === '<'
      ? scanAngleDestination(source, destStart, end)
      : scanBareDefinitionDestination(source, destStart, end)
  }

  // Autolinks (`<https://...>`) never have a `](` inline destination.
  if (node.type === 'link' && source[start] === '<') return null

  const searchFrom =
    node.type === 'link' ? (node.children.at(-1)?.position?.end.offset ?? start + 1) : start + 2
  const delimiter = findUnescapedSequence(source, searchFrom, end, '](')
  if (delimiter === -1) return null
  const destStart = skipWhitespace(source, delimiter + 2, end)
  if (destStart >= end) return null
  return source[destStart] === '<'
    ? scanAngleDestination(source, destStart, end)
    : scanBareInlineDestination(source, destStart, end)
}

function toRelativeTarget(currentFile: string, targetFile: string, hash: string): string {
  const fromDir = path.posix.dirname(currentFile)
  const relative = path.posix.relative(fromDir, targetFile)
  const prefix = relative.startsWith('./') || relative.startsWith('../') ? '' : './'
  return `${prefix}${relative}${hash}`
}

function resolveRootHref(
  href: string,
  currentFile: string,
  includedFiles: ReadonlySet<string>,
  origin: string,
): string {
  if (!href.startsWith('/') || href.startsWith('//')) return href
  const hashIndex = href.indexOf('#')
  const pathname = hashIndex === -1 ? href : href.slice(0, hashIndex)
  const hash = hashIndex === -1 ? '' : href.slice(hashIndex)
  const targetFile = pathname.slice(1)

  if (includedFiles.has(targetFile)) {
    return toRelativeTarget(currentFile, targetFile, hash)
  }
  return absoluteUrl(href, origin)
}

/**
 * Rewrite root-relative Markdown links, images, and reference definitions to package-relative
 * paths when the target is shipped in `includedFiles`, or to canonical online URLs under
 * `origin` when excluded. Parsed with mdast so code blocks, inline code, blockquotes, CRLF,
 * angle-bracket destinations, and balanced parentheses are handled accurately.
 */
function rewriteMarkdownLinks(
  markdown: string,
  currentFile: string,
  includedFiles: ReadonlySet<string>,
  origin = resolveSiteUrl(),
): string {
  const tree = fromMarkdown(markdown)
  const edits: SourceEdit[] = []

  visit(tree, (node) => {
    if (node.type !== 'link' && node.type !== 'image' && node.type !== 'definition') return
    if (!node.url.startsWith('/') || node.url.startsWith('//')) return
    const rewritten = resolveRootHref(node.url, currentFile, includedFiles, origin)
    if (rewritten === node.url) return
    const range = findDestinationRange(markdown, node)
    if (!range) return
    edits.push({ start: range[0], end: range[1], text: rewritten })
  })

  if (edits.length === 0) return markdown

  edits.sort((a, b) => b.start - a.start)
  let output = markdown
  for (const edit of edits) {
    output = output.slice(0, edit.start) + edit.text + output.slice(edit.end)
  }
  return output
}

/**
 * Generate package-relative `llms.txt` using Fumadocs's native `llms()` index renderer
 * over the filtered content source.
 */
function renderPackageLlms(source: ReturnType<typeof readContentSource>): string {
  const packageLlms = llms(source, {
    renderUrl: (node) => {
      if (!node.url.startsWith('/')) return node.url
      const trimmed = node.url === '/' ? '/index' : node.url.replace(/\/$/, '')
      return trimmed.endsWith('.md') ? `.${trimmed}` : `.${trimmed}.md`
    },
  })
  return `${packageLlms.index().trimEnd()}\n`
}

function renderPackageDocsReadme(
  navigation: ReturnType<typeof createNavigation>['navigation'],
  options: { origin: string; packageName: string; version?: string },
): string {
  const { origin, packageName, version } = options
  const versionNote = version ? ` for version \`${version}\`` : ''
  const sectionLines = navigation.map((section) => {
    const first = section.pages[0]
    const count = section.pages.length
    const noun = count === 1 ? 'page' : 'pages'
    if (!first) return `- **${section.title}** (${count} ${noun})`
    const href = `.${markdownPath(first)}`
    return `- **${section.title}** (${count} ${noun}) — starts at [\`${href}\`](${href})`
  })

  return [
    `# ${packageName} docs`,
    '',
    `Version-matched Markdown documentation${versionNote}, generated from the same source as [${origin}](${origin}).`,
    '',
    'Start with [`llms.txt`](./llms.txt) to discover every page and its summary, then read only the Markdown pages your task needs. Prefer these docs and the published `.d.ts` types over compiled files in `dist/`.',
    '',
    '## Sections',
    '',
    ...sectionLines,
    '',
  ].join('\n')
}

/**
 * Export consumer Markdown docs from `content/` (via Fumadocs's loader and `llms()`) and
 * the prerendered static output (`dist/client`) into a clean package `docs/` directory.
 */
function exportPackageDocs({
  contentDir,
  distDir,
  outDir,
  packageName,
  origin = resolveSiteUrl(),
  version,
  excludedSections = EXCLUDED_PACKAGE_SECTIONS,
}: ExportPackageDocsOptions): ExportPackageDocsResult {
  const consumerSource = readContentSource(contentDir, { excludeSections: excludedSections })
  const { navigation, navigationEntries } = createNavigation(consumerSource)
  const markdownPages = navigationEntries.map((entry) => markdownPath(entry).slice(1))

  assert.ok(markdownPages.length > 0, `No consumer Markdown pages found in ${contentDir}`)

  const includedFiles = new Set<string>(['llms.txt', 'README.md', ...markdownPages])
  const packageLlms = renderPackageLlms(consumerSource)
  const readme = renderPackageDocsReadme(navigation, { origin, packageName, version })

  rmSync(outDir, { recursive: true, force: true })
  mkdirSync(outDir, { recursive: true })
  writeFileSync(path.join(outDir, 'llms.txt'), packageLlms)
  writeFileSync(path.join(outDir, 'README.md'), readme)

  for (const page of markdownPages) {
    const sourcePath = path.join(distDir, page)
    assert.ok(
      existsSync(sourcePath),
      `Missing prerendered Markdown page ${sourcePath}. Run \`vp build\` in packages/dify-ui-docs first.`,
    )
    const source = readFileSync(sourcePath, 'utf8')
    const rewritten = rewriteMarkdownLinks(source, page, includedFiles, origin)
    const destination = path.join(outDir, page)
    mkdirSync(path.dirname(destination), { recursive: true })
    writeFileSync(destination, rewritten)
  }

  return {
    pages: markdownPages,
    files: ['README.md', 'llms.txt', ...markdownPages],
  }
}

/**
 * Verify that exported package docs are complete, exclude maintainer-only sections,
 * contain no root-relative links or unrendered JSX, and resolve every relative link
 * (including reference definitions) to an existing file inside `outDir`.
 */
function verifyPackageDocs({
  outDir,
  expectedPages,
  excludedSections = EXCLUDED_PACKAGE_SECTIONS,
  heading = siteName,
}: VerifyPackageDocsOptions): void {
  const llmsPath = path.join(outDir, 'llms.txt')
  const readmePath = path.join(outDir, 'README.md')
  assert.ok(existsSync(llmsPath), `Missing ${llmsPath}`)
  assert.ok(existsSync(readmePath), `Missing ${readmePath}`)

  for (const section of excludedSections) {
    assert.ok(
      !existsSync(path.join(outDir, section)),
      `Excluded section "${section}" must not be shipped in ${outDir}`,
    )
  }

  const llmsText = readFileSync(llmsPath, 'utf8')
  const expectedHeading = heading.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  assert.match(
    llmsText,
    new RegExp(`^# ${expectedHeading}\\s*$`, 'm'),
    'Invalid package llms.txt heading',
  )

  for (const page of expectedPages) {
    assert.ok(existsSync(path.join(outDir, page)), `Missing exported page ${page}`)
    assert.ok(llmsText.includes(`](./${page})`), `Missing ./${page} entry in package llms.txt`)
  }

  const allFiles = ['llms.txt', ...globSync('**/*.md', { cwd: outDir })]
    .map((file) => file.split(path.sep).join('/'))
    .sort()

  const resolvedOutDir = path.resolve(outDir)
  for (const file of allFiles) {
    const fullPath = path.join(outDir, file)
    const content = readFileSync(fullPath, 'utf8')
    const tree = fromMarkdown(content)

    visit(tree, (node) => {
      if (node.type === 'html' || node.type === 'text') {
        const value = (node as Html | Text).value
        assert.doesNotMatch(value, UNRENDERED_JSX_PATTERN, `${file}: found unrendered JSX`)
        return
      }
      if (node.type !== 'link' && node.type !== 'image' && node.type !== 'definition') return
      const href = node.url
      if (href.startsWith('/') && !href.startsWith('//')) {
        assert.fail(`${file}: found unrewritten root-relative link "${href}"`)
      }
      if (!href.startsWith('./') && !href.startsWith('../')) return
      const targetRel = href.split('#')[0]!
      const resolved = path.resolve(path.dirname(fullPath), targetRel)
      assert.ok(
        resolved.startsWith(`${resolvedOutDir}${path.sep}`),
        `${file}: relative link "${href}" escapes docs directory`,
      )
      assert.ok(
        existsSync(resolved) && statSync(resolved).isFile(),
        `${file}: broken relative link "${href}"`,
      )
    })
  }
}

export {
  EXCLUDED_PACKAGE_SECTIONS,
  exportPackageDocs,
  renderPackageDocsReadme,
  renderPackageLlms,
  rewriteMarkdownLinks,
  verifyPackageDocs,
}
