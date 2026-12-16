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

/** A statically known import specifier, from a string literal or an expression-free template literal. */
export type ImportSource = {
  node: Rule.Node
  value: string
  /** Delimiter the specifier was written with: `'`, `"`, or a backtick. */
  delimiter: string
}

type SourceNode = {
  type: string
  value?: unknown
  raw?: string
  expressions?: unknown[]
  quasis?: { value: { cooked?: string | null } }[]
}

function toImportSource(source: SourceNode | null | undefined): ImportSource | undefined {
  if (!source) return undefined
  if (source.type === 'Literal' && typeof source.value === 'string')
    return {
      node: source as Rule.Node,
      value: source.value,
      delimiter: source.raw?.[0] === '"' ? '"' : "'",
    }
  if (source.type === 'TemplateLiteral' && source.expressions?.length === 0) {
    const cooked = source.quasis?.[0]?.value.cooked
    if (typeof cooked === 'string')
      return { node: source as Rule.Node, value: cooked, delimiter: '`' }
  }
  return undefined
}

/** Visits the static source of every import, re-export, and statically known dynamic import. */
export function createImportSourceVisitor(
  visit: (source: ImportSource) => void,
): Rule.RuleListener {
  const check = (source: SourceNode | null | undefined) => {
    const importSource = toImportSource(source)
    if (importSource) visit(importSource)
  }
  return {
    ImportDeclaration: (node) => check(node.source),
    ExportNamedDeclaration: (node) => check(node.source),
    ExportAllDeclaration: (node) => check(node.source),
    ImportExpression: (node) => check(node.source),
  }
}

/** Replaces an import source's contents while keeping its original delimiter. */
export function replaceSpecifier(fixer: Rule.RuleFixer, source: ImportSource, specifier: string) {
  return fixer.replaceText(source.node, `${source.delimiter}${specifier}${source.delimiter}`)
}
