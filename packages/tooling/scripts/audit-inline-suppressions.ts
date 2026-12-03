import { spawnSync } from 'node:child_process'
import { appendFileSync, realpathSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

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

const DIFF_SCOPES = [
  'web',
  'packages',
  'e2e',
  'scripts',
  ':(exclude)packages/tooling/plugins/eslint/',
  ':(exclude)web/public/',
]

const SUPPRESSION_DIRECTIVE_PATTERN =
  /^(oxlint-disable(?:-next-line|-line)?|eslint-disable(?:-next-line|-line)?|@ts-(?:expect-error|ignore|nocheck))\b/

function isHashCommentFile(filePath: string) {
  return filePath.endsWith('.yml') || filePath.endsWith('.yaml') || filePath.endsWith('.sh')
}

export function extractCommentSegments(line: string, filePath = ''): string[] {
  const comments: string[] = []
  let quote: "'" | '"' | '`' | null = null

  for (let index = 0; index < line.length; index++) {
    const ch = line[index]!
    if (quote !== null) {
      if (ch === '\\') {
        index++
        continue
      }
      if (ch === quote) quote = null
      continue
    }

    if (ch === "'" || ch === '"' || ch === '`') {
      quote = ch
      continue
    }

    if (line.startsWith('//', index)) {
      comments.push(line.slice(index + 2))
      break
    }

    if (line.startsWith('/*', index)) {
      const closeIndex = line.indexOf('*/', index + 2)
      if (closeIndex === -1) {
        comments.push(line.slice(index + 2))
        break
      }
      comments.push(line.slice(index + 2, closeIndex))
      index = closeIndex + 1
      continue
    }

    if (ch === '#' && isHashCommentFile(filePath)) {
      comments.push(line.slice(index + 1))
      break
    }
  }

  return comments
}

function classifyDirective(token: string): SuppressionKind {
  if (token.startsWith('oxlint-disable')) return 'oxlint-disable'
  if (token.startsWith('eslint-disable')) return 'eslint-disable'
  return token as '@ts-expect-error' | '@ts-ignore' | '@ts-nocheck'
}

export function parseDiffForSuppressions(diffText: string): SuppressionFinding[] {
  const findings: SuppressionFinding[] = []
  let currentFile: string | null = null
  let newLine: number | null = null

  for (const rawLine of diffText.split(/\r?\n/u)) {
    if (rawLine.startsWith('diff --git ')) {
      currentFile = null
      newLine = null
      continue
    }

    if (rawLine === '+++ /dev/null') {
      currentFile = null
      continue
    }

    if (rawLine.startsWith('+++ b/')) {
      currentFile = rawLine.slice('+++ b/'.length)
      continue
    }

    if (rawLine.startsWith('+++ ')) {
      currentFile = null
      continue
    }

    if (rawLine.startsWith('@@ ')) {
      const hunkMatch = /\+(\d+)(?:,\d+)?\s+@@/u.exec(rawLine)
      newLine = hunkMatch ? Number.parseInt(hunkMatch[1]!, 10) : null
      continue
    }

    if (currentFile === null || newLine === null) continue

    if (rawLine.startsWith(' ')) {
      newLine++
      continue
    }

    if (!rawLine.startsWith('+')) continue

    const lineContent = rawLine.slice(1)
    for (const comment of extractCommentSegments(lineContent, currentFile)) {
      const trimmedComment = comment.trim()
      const match = SUPPRESSION_DIRECTIVE_PATTERN.exec(trimmedComment)
      if (!match) continue

      findings.push({
        file: currentFile,
        line: newLine,
        kind: classifyDirective(match[1]!),
        text: lineContent.trim(),
      })
      break
    }

    newLine++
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

function main() {
  const baseRev = parseBaseArg(process.argv.slice(2))
  if (!baseRev) {
    console.warn('[audit-inline-suppressions] Missing --base <rev>; skipping audit.')
    return
  }

  const diffText = runGitDiff(baseRev)
  if (diffText === null) return

  const findings = parseDiffForSuppressions(diffText)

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
