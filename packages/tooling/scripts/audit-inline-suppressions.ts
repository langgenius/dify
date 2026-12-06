import { spawnSync } from 'node:child_process'
import { appendFileSync, readFileSync, realpathSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse as parseTypeScript } from '@typescript-eslint/parser'

export type SuppressionKind =
  | 'oxlint-disable'
  | 'eslint-disable'
  | '@ts-expect-error'
  | '@ts-ignore'
  | '@ts-nocheck'

export type SuppressionFinding = {
  file: string
  line: number
  kind: SuppressionKind
  text: string
}

const scriptDir = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(scriptDir, '../../..')

export const DIFF_SCOPES = [
  'web',
  'packages',
  'sdks/nodejs-client',
  'cli',
  'skills',
  'connectors',
  'e2e',
  'scripts',
  ':(top,glob)*.ts',
  ':(top,glob)*.tsx',
  ':(top,glob)*.mts',
  ':(top,glob)*.cts',
  ':(top,glob)*.js',
  ':(top,glob)*.jsx',
  ':(top,glob)*.mjs',
  ':(top,glob)*.cjs',
  ':(top,glob)*.md',
  ':(top,glob)*.mdx',
  ':(top,glob)*.yml',
  ':(top,glob)*.yaml',
  ':(exclude)packages/tooling/plugins/eslint/',
  ':(exclude)web/public/',
] as const

const SUPPRESSION_DIRECTIVE_PATTERN =
  /^(oxlint-disable(?:-next-line|-line)?|eslint-disable(?:-next-line|-line)?|@ts-(?:expect-error|ignore|nocheck))\b/

const TS_DIRECTIVE_PATTERN = /^(@ts-(?:expect-error|ignore|nocheck))\b/

const JS_TS_FILE_PATTERN = /\.[cm]?[jt]sx?$/u
const JSX_FILE_PATTERN = /\.(?:[jt]sx|js)$/u
const MARKDOWN_FILE_PATTERN = /\.mdx?$/u

function isHashCommentFile(filePath: string) {
  return filePath.endsWith('.yml') || filePath.endsWith('.yaml') || filePath.endsWith('.sh')
}

function isMarkdownFile(filePath: string) {
  return MARKDOWN_FILE_PATTERN.test(filePath)
}

function classifyDirective(token: string): SuppressionKind {
  if (token.startsWith('oxlint-disable')) return 'oxlint-disable'
  if (token.startsWith('eslint-disable')) return 'eslint-disable'
  return token as '@ts-expect-error' | '@ts-ignore' | '@ts-nocheck'
}

type CommentSpan = {
  isBlock: boolean
  startLine: number
  body: string
}

function scanHashComments(source: string): CommentSpan[] {
  const comments: CommentSpan[] = []
  const lines = source.split(/\r?\n/u)

  for (let lineIndex = 0; lineIndex < lines.length; lineIndex++) {
    const line = lines[lineIndex]!
    let quote: "'" | '"' | null = null
    for (let index = 0; index < line.length; index++) {
      const ch = line[index]!
      if (quote !== null) {
        if (ch === '\\' && quote === '"') {
          index++
          continue
        }
        if (ch === quote) quote = null
        continue
      }
      if (ch === "'" || ch === '"') {
        quote = ch
        continue
      }
      if (ch === '#') {
        comments.push({ isBlock: false, startLine: lineIndex + 1, body: line.slice(index + 1) })
        break
      }
    }
  }

  return comments
}

function scanFallbackComments(source: string): CommentSpan[] {
  const comments: CommentSpan[] = []
  let quote: "'" | '"' | '`' | null = null
  let line = 1

  for (let index = 0; index < source.length; index++) {
    const ch = source[index]!

    if (quote !== null) {
      if (ch === '\\') {
        if (source[index + 1] === '\n') line++
        index++
        continue
      }
      if (ch === '\n') {
        line++
        if (quote !== '`') quote = null
        continue
      }
      if (ch === quote) quote = null
      continue
    }

    if (ch === '\n') {
      line++
      continue
    }

    if (ch === "'" || ch === '"' || ch === '`') {
      quote = ch
      continue
    }

    if (source.startsWith('//', index)) {
      const startLine = line
      const endIndex = source.indexOf('\n', index + 2)
      const body = endIndex === -1 ? source.slice(index + 2) : source.slice(index + 2, endIndex)
      comments.push({ isBlock: false, startLine, body })
      if (endIndex === -1) break
      index = endIndex - 1
      continue
    }

    if (source.startsWith('/*', index)) {
      const startLine = line
      const closeIndex = source.indexOf('*/', index + 2)
      const bodyEnd = closeIndex === -1 ? source.length : closeIndex
      const body = source.slice(index + 2, bodyEnd)
      comments.push({ isBlock: true, startLine, body })
      for (let cursor = index + 2; cursor < bodyEnd; cursor++) {
        if (source[cursor] === '\n') line++
      }
      if (closeIndex === -1) break
      index = closeIndex + 1
    }
  }

  return comments
}

function scanMarkdownComments(source: string): CommentSpan[] {
  const comments: CommentSpan[] = []
  const lines = source.split(/\r?\n/u)
  let fenceChar: '`' | '~' | null = null
  let fenceLength = 0
  let activeComment: { startLine: number; parts: string[] } | null = null

  for (let lineIndex = 0; lineIndex < lines.length; lineIndex++) {
    const line = lines[lineIndex]!
    const lineNum = lineIndex + 1

    if (activeComment === null) {
      const fenceMatch = /^\s{0,3}(`{3,}|~{3,})/u.exec(line)
      if (fenceMatch) {
        const marker = fenceMatch[1]!
        const markerChar = marker[0] as '`' | '~'
        if (fenceChar === null) {
          fenceChar = markerChar
          fenceLength = marker.length
          continue
        }
        if (
          markerChar === fenceChar &&
          marker.length >= fenceLength &&
          line.slice(fenceMatch[0].length).trim() === ''
        ) {
          fenceChar = null
          fenceLength = 0
          continue
        }
      }

      if (fenceChar !== null) continue
    }

    let index = 0
    while (index < line.length) {
      if (activeComment !== null) {
        const closeIndex = line.indexOf('-->', index)
        if (closeIndex === -1) {
          activeComment.parts.push(line.slice(index))
          break
        }
        activeComment.parts.push(line.slice(index, closeIndex))
        comments.push({
          isBlock: true,
          startLine: activeComment.startLine,
          body: activeComment.parts.join('\n'),
        })
        activeComment = null
        index = closeIndex + 3
        continue
      }

      if (line[index] === '`') {
        let tickEnd = index
        while (tickEnd < line.length && line[tickEnd] === '`') tickEnd++
        const delimiter = line.slice(index, tickEnd)
        const closeTick = line.indexOf(delimiter, tickEnd)
        if (closeTick === -1) {
          index = tickEnd
        } else {
          index = closeTick + delimiter.length
        }
        continue
      }

      if (line.startsWith('<!--', index)) {
        const closeIndex = line.indexOf('-->', index + 4)
        if (closeIndex === -1) {
          activeComment = { startLine: lineNum, parts: [line.slice(index + 4)] }
          break
        }
        comments.push({
          isBlock: true,
          startLine: lineNum,
          body: line.slice(index + 4, closeIndex),
        })
        index = closeIndex + 3
        continue
      }

      index++
    }
  }

  if (activeComment !== null) {
    comments.push({
      isBlock: true,
      startLine: activeComment.startLine,
      body: activeComment.parts.join('\n'),
    })
  }

  return comments
}

function scanSourceComments(source: string, filePath: string): CommentSpan[] {
  if (isHashCommentFile(filePath)) return scanHashComments(source)
  if (isMarkdownFile(filePath)) return scanMarkdownComments(source)

  if (!filePath || JS_TS_FILE_PATTERN.test(filePath)) {
    try {
      const ast = parseTypeScript(source, {
        comment: true,
        loc: true,
        jsx: !filePath || JSX_FILE_PATTERN.test(filePath),
        filePath: filePath || 'snippet.tsx',
        sourceType: 'module',
      })
      return (ast.comments ?? []).map((comment) => ({
        isBlock: comment.type === 'Block',
        startLine: comment.loc.start.line,
        body: comment.value,
      }))
    } catch {
      // Partial diff chunks (e.g., JSX comment lines without enclosing tags) fall back to lexical scan.
      return scanFallbackComments(source)
    }
  }

  return scanFallbackComments(source)
}

function reportBlockCommentSuppressions(
  filePath: string,
  span: CommentSpan,
  sourceLines: string[],
  addedLines: ReadonlySet<number>,
  findings: SuppressionFinding[],
  reportedLines: Set<number>,
) {
  let offset = 0
  let firstContentLine = span.startLine
  while (offset < span.body.length && /\s/u.test(span.body[offset]!)) {
    if (span.body[offset] === '\n') firstContentLine++
    offset++
  }

  const trimmedStart = span.body.slice(offset)
  const directiveMatch = SUPPRESSION_DIRECTIVE_PATTERN.exec(trimmedStart)
  if (directiveMatch) {
    const kind = classifyDirective(directiveMatch[1]!)
    if (addedLines.has(firstContentLine) || addedLines.has(span.startLine)) {
      if (!reportedLines.has(firstContentLine)) {
        reportedLines.add(firstContentLine)
        findings.push({
          file: filePath,
          line: firstContentLine,
          kind,
          text: (sourceLines[firstContentLine - 1] ?? trimmedStart.split(/\r?\n/u)[0] ?? '').trim(),
        })
      }
      return
    }

    // Also audit rules added on continuation lines of an existing multiline directive
    // before the `--` description separator.
    const descriptionSeparatorIndex = trimmedStart.indexOf('--')
    const ruleRegion =
      descriptionSeparatorIndex === -1
        ? trimmedStart
        : trimmedStart.slice(0, descriptionSeparatorIndex)
    const ruleRegionLines = ruleRegion.split(/\r?\n/u)
    for (let lineOffset = 1; lineOffset < ruleRegionLines.length; lineOffset++) {
      const lineNum = firstContentLine + lineOffset
      if (!addedLines.has(lineNum) || reportedLines.has(lineNum)) continue
      const ruleText = ruleRegionLines[lineOffset]!.trim()
      if (!ruleText) continue
      reportedLines.add(lineNum)
      findings.push({
        file: filePath,
        line: lineNum,
        kind,
        text: (sourceLines[lineNum - 1] ?? ruleText).trim(),
      })
    }
    return
  }

  // Also detect @ts-expect-error/@ts-ignore/@ts-nocheck on inner lines of multiline block comments.
  const bodyLines = span.body.split(/\r?\n/u)
  for (let lineOffset = 0; lineOffset < bodyLines.length; lineOffset++) {
    const lineNum = span.startLine + lineOffset
    if (!addedLines.has(lineNum) || reportedLines.has(lineNum)) continue
    const cleaned = bodyLines[lineOffset]!.trim().replace(/^\*+\s*/u, '')
    const tsMatch = TS_DIRECTIVE_PATTERN.exec(cleaned)
    if (!tsMatch) continue
    reportedLines.add(lineNum)
    findings.push({
      file: filePath,
      line: lineNum,
      kind: classifyDirective(tsMatch[1]!),
      text: (sourceLines[lineNum - 1] ?? bodyLines[lineOffset]!).trim(),
    })
  }
}

export function findSuppressionsInSource(
  source: string,
  filePath: string,
  addedLines: ReadonlySet<number>,
): SuppressionFinding[] {
  if (addedLines.size === 0) return []

  const sourceLines = source.split(/\r?\n/u)
  const findings: SuppressionFinding[] = []
  const reportedLines = new Set<number>()

  for (const span of scanSourceComments(source, filePath)) {
    if (span.isBlock) {
      reportBlockCommentSuppressions(
        filePath,
        span,
        sourceLines,
        addedLines,
        findings,
        reportedLines,
      )
      continue
    }

    if (!addedLines.has(span.startLine) || reportedLines.has(span.startLine)) continue
    const match = SUPPRESSION_DIRECTIVE_PATTERN.exec(span.body.trim())
    if (!match) continue
    reportedLines.add(span.startLine)
    findings.push({
      file: filePath,
      line: span.startLine,
      kind: classifyDirective(match[1]!),
      text: (sourceLines[span.startLine - 1] ?? span.body).trim(),
    })
  }

  return findings
}

function scanAddedDiffChunk(
  filePath: string,
  chunkStartLine: number,
  chunkLines: string[],
): SuppressionFinding[] {
  const addedLines = new Set<number>()
  for (let offset = 0; offset < chunkLines.length; offset++) addedLines.add(offset + 1)

  return findSuppressionsInSource(chunkLines.join('\n'), filePath, addedLines).map((finding) => ({
    ...finding,
    line: chunkStartLine + finding.line - 1,
  }))
}

export type ParseDiffOptions = {
  readFile?: (filePath: string) => string | null
}

export function parseDiffForSuppressions(
  diffText: string,
  options: ParseDiffOptions = {},
): SuppressionFinding[] {
  type FileDiffRecord = {
    addedLines: Set<number>
    addedChunks: Array<{ startLine: number; lines: string[] }>
  }

  const files = new Map<string, FileDiffRecord>()
  let currentFile: string | null = null
  let newLine: number | null = null
  let remainingOldLines = 0
  let remainingNewLines = 0
  let activeChunk: { startLine: number; lines: string[] } | null = null

  const flushChunk = () => {
    activeChunk = null
  }

  for (const rawLine of diffText.split(/\r?\n/u)) {
    const inHunk = remainingOldLines > 0 || remainingNewLines > 0

    if (!inHunk) {
      if (rawLine.startsWith('diff --git ')) {
        flushChunk()
        currentFile = null
        newLine = null
        continue
      }

      if (rawLine === '+++ /dev/null') {
        flushChunk()
        currentFile = null
        continue
      }

      if (rawLine.startsWith('+++ b/')) {
        flushChunk()
        currentFile = rawLine.slice('+++ b/'.length)
        if (!files.has(currentFile))
          files.set(currentFile, { addedLines: new Set(), addedChunks: [] })
        continue
      }

      if (rawLine.startsWith('+++ ')) {
        flushChunk()
        currentFile = null
        continue
      }

      if (rawLine.startsWith('@@ ')) {
        flushChunk()
        const hunkMatch = /^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/u.exec(rawLine)
        if (hunkMatch) {
          remainingOldLines = hunkMatch[1] === undefined ? 1 : Number.parseInt(hunkMatch[1], 10)
          newLine = Number.parseInt(hunkMatch[2]!, 10)
          remainingNewLines = hunkMatch[3] === undefined ? 1 : Number.parseInt(hunkMatch[3], 10)
        } else {
          remainingOldLines = 0
          remainingNewLines = 0
          newLine = null
        }
        continue
      }

      continue
    }

    if (rawLine.startsWith('\\')) continue

    if (rawLine.startsWith(' ')) {
      flushChunk()
      if (remainingOldLines > 0) remainingOldLines--
      if (remainingNewLines > 0) remainingNewLines--
      if (newLine !== null) newLine++
      continue
    }

    if (rawLine.startsWith('-')) {
      flushChunk()
      if (remainingOldLines > 0) remainingOldLines--
      continue
    }

    if (rawLine.startsWith('+')) {
      if (remainingNewLines > 0) remainingNewLines--
      if (currentFile !== null && newLine !== null) {
        const record = files.get(currentFile)!
        record.addedLines.add(newLine)
        if (activeChunk === null) {
          activeChunk = { startLine: newLine, lines: [] }
          record.addedChunks.push(activeChunk)
        }
        activeChunk.lines.push(rawLine.slice(1))
        newLine++
      }
      continue
    }

    flushChunk()
  }

  const findings: SuppressionFinding[] = []
  for (const [filePath, record] of files) {
    if (record.addedLines.size === 0) continue

    const source = options.readFile?.(filePath) ?? null
    if (source !== null) {
      findings.push(...findSuppressionsInSource(source, filePath, record.addedLines))
      continue
    }

    for (const chunk of record.addedChunks) {
      findings.push(...scanAddedDiffChunk(filePath, chunk.startLine, chunk.lines))
    }
  }

  return findings
}

export function formatNoticeAnnotation(finding: SuppressionFinding): string {
  const file = finding.file
    .replaceAll('%', '%25')
    .replaceAll('\r', '%0D')
    .replaceAll('\n', '%0A')
    .replaceAll(':', '%3A')
    .replaceAll(',', '%2C')
  const message = `New inline suppression: ${finding.text}`
    .replaceAll('%', '%25')
    .replaceAll('\r', '%0D')
    .replaceAll('\n', '%0A')
  return `::notice file=${file},line=${finding.line}::${message}`
}

export function formatMarkdownSummary(findings: SuppressionFinding[]): string {
  if (findings.length === 0) return 'No new inline suppressions added.\n'

  const escapeCell = (value: string) =>
    value.replaceAll('|', '\\|').replaceAll('`', '\\`').replaceAll('\r', '').replaceAll('\n', ' ')

  const rows = findings.map(
    (finding) =>
      `| \`${escapeCell(finding.file)}\` | ${finding.line} | \`${finding.kind}\` | \`${escapeCell(finding.text)}\` |`,
  )

  return [
    '### Inline Suppression Audit',
    '',
    `Found ${findings.length} new inline suppression${findings.length === 1 ? '' : 's'} in this PR diff:`,
    '',
    '| File | Line | Kind | Directive |',
    '| --- | --- | --- | --- |',
    ...rows,
    '',
  ].join('\n')
}

function parseBaseArg(argv: string[]): string | null {
  for (let index = 0; index < argv.length; index++) {
    const arg = argv[index]!
    if (arg === '--base') return argv[index + 1] ?? null
    if (arg.startsWith('--base=')) return arg.slice('--base='.length) || null
  }
  return null
}

function runGitDiff(baseRev: string): string | null {
  const diffArgs = (rev: string) => [
    '-c',
    'core.quotepath=false',
    'diff',
    '--unified=0',
    `${rev}...HEAD`,
    '--',
    ...DIFF_SCOPES,
  ]

  const primary = spawnSync('git', diffArgs(baseRev), {
    cwd: repoRoot,
    encoding: 'utf8',
    maxBuffer: 20 * 1024 * 1024,
  })
  if (primary.status === 0) return primary.stdout

  const hasMergeParent =
    spawnSync('git', ['rev-parse', '--verify', '--quiet', 'HEAD^2'], {
      cwd: repoRoot,
      encoding: 'utf8',
    }).status === 0

  if (hasMergeParent) {
    const fallback = spawnSync('git', diffArgs('HEAD^1'), {
      cwd: repoRoot,
      encoding: 'utf8',
      maxBuffer: 20 * 1024 * 1024,
    })
    if (fallback.status === 0) {
      console.warn(
        `[audit-inline-suppressions] Could not diff ${baseRev}...HEAD in shallow checkout; fell back to HEAD^1...HEAD.`,
      )
      return fallback.stdout
    }
  }

  console.warn(
    `[audit-inline-suppressions] Skipping audit: git diff ${baseRev}...HEAD failed (${primary.stderr.trim() || `exit ${primary.status}`}).`,
  )
  return null
}

function readRepoFile(relativePath: string): string | null {
  try {
    return readFileSync(path.join(repoRoot, relativePath), 'utf8')
  } catch {
    return null
  }
}

function main() {
  const baseRev = parseBaseArg(process.argv.slice(2))
  if (!baseRev) {
    console.warn('[audit-inline-suppressions] Missing --base <rev>; skipping audit.')
    return
  }

  const diffText = runGitDiff(baseRev)
  if (diffText === null) return

  const findings = parseDiffForSuppressions(diffText, { readFile: readRepoFile })

  if (findings.length === 0) {
    console.log('Inline suppression audit: no new inline suppressions added.')
  } else {
    console.log(`Inline suppression audit: found ${findings.length} new inline suppression(s):`)
    for (const finding of findings) {
      console.log(`  - ${finding.file}:${finding.line} [${finding.kind}] ${finding.text}`)
    }
  }

  if (process.env.GITHUB_ACTIONS === 'true') {
    for (const finding of findings) console.log(formatNoticeAnnotation(finding))
  }

  const summaryPath = process.env.GITHUB_STEP_SUMMARY
  if (summaryPath) {
    appendFileSync(summaryPath, formatMarkdownSummary(findings), 'utf8')
  }
}

const isEntrypoint = (() => {
  const arg = process.argv[1]
  if (!arg) return false
  try {
    return realpathSync(arg) === realpathSync(fileURLToPath(import.meta.url))
  } catch {
    return false
  }
})()

if (isEntrypoint) main()
