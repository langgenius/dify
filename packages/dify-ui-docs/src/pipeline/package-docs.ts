import assert from 'node:assert/strict'
import { existsSync, globSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { llms } from 'fumadocs-core/source'
import { createNavigation } from '../site/navigation-model'
import { markdownPath } from '../site/paths'
import { absoluteUrl, resolveSiteUrl } from '../site/seo'
import { readContentSource } from './content-source'

/** Documentation sections kept on the site for maintainers, omitted from the published npm package. */
const EXCLUDED_PACKAGE_SECTIONS: ReadonlySet<string> = new Set(['contributing'])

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
}

type TextSegment = {
  code: boolean
  text: string
}

/**
 * Split Markdown into prose and code segments so link rewriting and validation ignore
 * fenced code blocks and inline code spans.
 */
function splitMarkdownSegments(markdown: string): TextSegment[] {
  const segments: TextSegment[] = []
  const lines = markdown.split('\n')
  let activeFence: { char: '`' | '~'; length: number } | null = null
  const proseBuffer: string[] = []
  const codeBuffer: string[] = []

  const flushProse = () => {
    if (proseBuffer.length === 0) return
    const block = proseBuffer.join('')
    proseBuffer.length = 0
    pushInlineSegments(block, segments)
  }

  const flushCode = () => {
    if (codeBuffer.length === 0) return
    segments.push({ code: true, text: codeBuffer.join('') })
    codeBuffer.length = 0
  }

  for (let index = 0; index < lines.length; index++) {
    const line = lines[index]!
    const suffix = index < lines.length - 1 ? '\n' : ''
    if (activeFence) {
      codeBuffer.push(line + suffix)
      const closePattern = new RegExp(`^ {0,3}${activeFence.char}{${activeFence.length},}[ \\t]*$`)
      if (closePattern.test(line)) {
        activeFence = null
        flushCode()
      }
      continue
    }
    const openMatch = /^ {0,3}(`{3,}|~{3,})/.exec(line)
    if (openMatch) {
      const marker = openMatch[1]!
      const char = marker[0] as '`' | '~'
      // CommonMark disallows backticks in the info string of a backtick fence.
      const rest = line.slice(openMatch[0].length)
      if (char === '~' || !rest.includes('`')) {
        flushProse()
        activeFence = { char, length: marker.length }
        codeBuffer.push(line + suffix)
        continue
      }
    }
    proseBuffer.push(line + suffix)
  }

  flushProse()
  flushCode()
  return segments
}

function pushInlineSegments(text: string, segments: TextSegment[]) {
  let cursor = 0
  let plainStart = 0

  while (cursor < text.length) {
    if (text[cursor] !== '`') {
      cursor += 1
      continue
    }
    let tickEnd = cursor
    while (tickEnd < text.length && text[tickEnd] === '`') tickEnd += 1
    const tickCount = tickEnd - cursor
    const closeIndex = findClosingBackticks(text, tickEnd, tickCount)
    if (closeIndex === -1) {
      cursor = tickEnd
      continue
    }
    if (cursor > plainStart) {
      segments.push({ code: false, text: text.slice(plainStart, cursor) })
    }
    const spanEnd = closeIndex + tickCount
    segments.push({ code: true, text: text.slice(cursor, spanEnd) })
    cursor = spanEnd
    plainStart = spanEnd
  }

  if (plainStart < text.length) {
    segments.push({ code: false, text: text.slice(plainStart) })
  }
}

function findClosingBackticks(text: string, start: number, count: number): number {
  let index = start
  while (index < text.length) {
    if (text[index] !== '`') {
      index += 1
      continue
    }
    let end = index
    while (end < text.length && text[end] === '`') end += 1
    if (end - index === count) return index
    index = end
  }
  return -1
}

function toRelativeTarget(currentFile: string, targetFile: string, hash: string): string {
  const fromDir = path.posix.dirname(currentFile)
  const relative = path.posix.relative(fromDir, targetFile)
  if (!relative) return `./${path.posix.basename(targetFile)}${hash}`
  return `${relative.startsWith('.') ? '' : './'}${relative}${hash}`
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

const inlineRootLinkPattern = /\]\((\/(?!\/)[^\s)]+)([ \t]+(?:"[^"]*"|'[^']*'))?\)/g
const refRootLinkPattern = /^(\[[^\]]+\]:[ \t]+)(\/(?!\/)[^\s<>]+)([ \t].*)?$/gm

/**
 * Rewrite root-relative Markdown links to package-relative paths when the target is shipped
 * in `includedFiles`, or to canonical online URLs under `origin` when excluded.
 */
function rewriteMarkdownLinks(
  markdown: string,
  currentFile: string,
  includedFiles: ReadonlySet<string>,
  origin = resolveSiteUrl(),
): string {
  return splitMarkdownSegments(markdown)
    .map((segment) => {
      if (segment.code) return segment.text
      return segment.text
        .replace(inlineRootLinkPattern, (_match, href: string, title = '') => {
          const rewritten = resolveRootHref(href, currentFile, includedFiles, origin)
          return `](${rewritten}${title})`
        })
        .replace(refRootLinkPattern, (_match, prefix: string, href: string, suffix = '') => {
          const rewritten = resolveRootHref(href, currentFile, includedFiles, origin)
          return `${prefix}${rewritten}${suffix}`
        })
    })
    .join('')
}

/**
 * Generate package-relative `llms.txt` using Fumadocs's native `llms()` index renderer
 * over the filtered content source.
 */
function renderPackageLlms(source: ReturnType<typeof readContentSource>): string {
  const packageLlms = llms(source, {
    renderUrl: (node) => {
      if (!node.url.startsWith('/')) return node.url
      return node.url === '/' ? './index.md' : `.${node.url.replace(/\/$/, '')}.md`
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

const relativeLinkPattern = /\]\((\.\.?\/[^\s)]+)(?:[ \t]+(?:"[^"]*"|'[^']*'))?\)/g

/**
 * Verify that exported package docs are complete, exclude maintainer-only sections,
 * contain no root-relative links or unrendered JSX, and resolve every relative link on disk.
 */
function verifyPackageDocs({
  outDir,
  expectedPages,
  excludedSections = EXCLUDED_PACKAGE_SECTIONS,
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
  assert.match(llmsText, /^# Dify UI\s*$/m, 'Invalid package llms.txt heading')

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
    const prose = splitMarkdownSegments(content)
      .filter((segment) => !segment.code)
      .map((segment) => segment.text)
      .join('')

    const rootMatch = inlineRootLinkPattern.exec(prose)
    inlineRootLinkPattern.lastIndex = 0
    assert.equal(rootMatch, null, `${file}: found unrewritten root-relative link ${rootMatch?.[0]}`)

    const refRootMatch = refRootLinkPattern.exec(prose)
    refRootLinkPattern.lastIndex = 0
    assert.equal(
      refRootMatch,
      null,
      `${file}: found unrewritten root-relative reference link ${refRootMatch?.[0]}`,
    )

    assert.doesNotMatch(prose, /<\/?[A-Z][\w.]*(?=[\s/>])/, `${file}: found unrendered JSX`)

    for (const match of prose.matchAll(relativeLinkPattern)) {
      const rawHref = match[1]!
      const targetRel = rawHref.split('#')[0]!
      const resolved = path.resolve(path.dirname(fullPath), targetRel)
      assert.ok(
        resolved.startsWith(`${resolvedOutDir}${path.sep}`) || resolved === resolvedOutDir,
        `${file}: relative link "${rawHref}" escapes docs directory`,
      )
      assert.ok(existsSync(resolved), `${file}: broken relative link "${rawHref}"`)
    }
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
