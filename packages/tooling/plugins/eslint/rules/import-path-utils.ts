import type { Rule } from 'eslint'
import path from 'node:path'
import { repositoryRoot } from '../../../paths.ts'

const webRoot = path.posix.join(repositoryRoot.split(path.sep).join('/'), 'web')

/** Returns the POSIX path of `filename` relative to `web/`, or `undefined` when the file lives outside `web/`. */
export function toWebRelativePath(filename: string, cwd: string) {
  const posixFilename = path.resolve(cwd, filename).split(path.sep).join('/')
  for (const root of [webRoot, path.posix.join(cwd.split(path.sep).join('/'), 'web')]) {
    if (posixFilename.startsWith(`${root}/`)) return posixFilename.slice(root.length + 1)
  }
  return undefined
}

/** Resolves an `@/` alias or relative specifier to a normalized POSIX path relative to `web/`. */
export function resolveWebSpecifier(specifier: string, currentFile: string) {
  if (specifier.startsWith('@/')) return path.posix.normalize(specifier.slice(2))
  if (specifier.startsWith('~@/')) return path.posix.normalize(specifier.slice(3))
  if (specifier === '.' || specifier === '..' || /^\.\.?\//.test(specifier))
    return path.posix.join(path.posix.dirname(currentFile), specifier)
  return undefined
}

type SourceLiteral = Extract<Rule.Node, { type: 'Literal' }> & { value: string }

/** Visits the static string source of every import, re-export, and literal dynamic import. */
export function createImportSourceVisitor(
  visit: (source: SourceLiteral) => void,
): Rule.RuleListener {
  const check = (source: { type: string; value?: unknown } | null | undefined) => {
    if (source?.type === 'Literal' && typeof source.value === 'string')
      visit(source as SourceLiteral)
  }
  return {
    ImportDeclaration: (node) => check(node.source),
    ExportNamedDeclaration: (node) => check(node.source),
    ExportAllDeclaration: (node) => check(node.source),
    ImportExpression: (node) => check(node.source),
  }
}

/** Replaces a string literal's contents while keeping its original quote style. */
export function replaceSpecifier(fixer: Rule.RuleFixer, source: SourceLiteral, specifier: string) {
  const quote = source.raw?.[0] === '"' ? '"' : "'"
  return fixer.replaceText(source, `${quote}${specifier}${quote}`)
}
