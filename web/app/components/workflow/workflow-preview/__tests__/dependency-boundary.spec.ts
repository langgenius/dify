// @vitest-environment node

import fs from 'node:fs'
import path from 'node:path'
import ts from 'typescript'

const WEB_ROOT = path.resolve(import.meta.dirname, '../../../../..')
const ENTRY_FILE = path.resolve(import.meta.dirname, '../index.tsx')
const RESOLVABLE_EXTENSIONS = ['.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.json'] as const

const FORBIDDEN_INTERNAL_PREFIXES = [
  'app/components/workflow/store/',
  'service/',
  'config/',
  'env.ts',
  'models/',
  'app/components/base/form/',
  'features/agent-v2/',
  'app/components/workflow/collaboration/',
  'app/components/tools/',
  'app/components/rag-pipeline/',
] as const

const FORBIDDEN_PACKAGES = ['@dify/contracts', '@tanstack/react-query', '@orpc/', 'zundo'] as const

const isTestFile = (filePath: string) =>
  filePath.includes('/__tests__/') || /\.(?:spec|test)\.[cm]?[jt]sx?$/.test(filePath)

const isAssetSpecifier = (specifier: string) =>
  /\.(?:css|scss|sass|less|svg|png|jpe?g|gif|webp|woff2?)$/.test(specifier)

const isInternalSpecifier = (specifier: string) =>
  specifier.startsWith('@/') ||
  specifier.startsWith('~@/') ||
  specifier.startsWith('./') ||
  specifier.startsWith('../') ||
  specifier === '.' ||
  specifier === '..'

const toPackageName = (specifier: string) => {
  if (specifier.startsWith('@')) return specifier.split('/').slice(0, 2).join('/')
  return specifier.split('/')[0]!
}

const resolveInternalSpecifier = (fromFile: string, specifier: string): string | null => {
  let candidateBase: string
  if (specifier.startsWith('@/')) candidateBase = path.join(WEB_ROOT, specifier.slice(2))
  else if (specifier.startsWith('~@/')) candidateBase = path.join(WEB_ROOT, specifier.slice(3))
  else candidateBase = path.resolve(path.dirname(fromFile), specifier)

  if (fs.existsSync(candidateBase) && fs.statSync(candidateBase).isFile()) return candidateBase

  for (const ext of RESOLVABLE_EXTENSIONS) {
    const withExt = `${candidateBase}${ext}`
    if (fs.existsSync(withExt) && fs.statSync(withExt).isFile()) return withExt
  }

  for (const ext of RESOLVABLE_EXTENSIONS) {
    const indexFile = path.join(candidateBase, `index${ext}`)
    if (fs.existsSync(indexFile) && fs.statSync(indexFile).isFile()) return indexFile
  }

  return null
}

const extractRuntimeSpecifiers = (filePath: string): string[] => {
  if (!/\.[cm]?[jt]sx?$/.test(filePath)) return []

  const source = fs.readFileSync(filePath, 'utf8')
  const sourceFile = ts.createSourceFile(filePath, source, ts.ScriptTarget.Latest, true)
  const specifiers: string[] = []

  const visit = (node: ts.Node) => {
    if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)) {
      const clause = node.importClause
      if (!clause) {
        specifiers.push(node.moduleSpecifier.text)
      } else if (clause.phaseModifier !== ts.SyntaxKind.TypeKeyword) {
        let hasRuntimeBinding = Boolean(clause.name)
        if (clause.namedBindings) {
          if (ts.isNamespaceImport(clause.namedBindings)) hasRuntimeBinding = true
          else if (ts.isNamedImports(clause.namedBindings))
            hasRuntimeBinding =
              hasRuntimeBinding || clause.namedBindings.elements.some((el) => !el.isTypeOnly)
        }
        if (hasRuntimeBinding) specifiers.push(node.moduleSpecifier.text)
      }
    } else if (
      ts.isExportDeclaration(node) &&
      node.moduleSpecifier &&
      ts.isStringLiteral(node.moduleSpecifier)
    ) {
      if (!node.isTypeOnly) {
        let hasRuntimeExport = !node.exportClause || ts.isNamespaceExport(node.exportClause)
        if (node.exportClause && ts.isNamedExports(node.exportClause))
          hasRuntimeExport = node.exportClause.elements.some((el) => !el.isTypeOnly)

        if (hasRuntimeExport) specifiers.push(node.moduleSpecifier.text)
      }
    } else if (
      ts.isCallExpression(node) &&
      node.expression.kind === ts.SyntaxKind.ImportKeyword &&
      node.arguments.length === 1 &&
      ts.isStringLiteral(node.arguments[0]!)
    ) {
      specifiers.push(node.arguments[0]!.text)
    } else if (
      ts.isCallExpression(node) &&
      ts.isIdentifier(node.expression) &&
      node.expression.text === 'require' &&
      node.arguments.length === 1 &&
      ts.isStringLiteral(node.arguments[0]!)
    ) {
      specifiers.push(node.arguments[0]!.text)
    }

    ts.forEachChild(node, visit)
  }

  visit(sourceFile)
  return specifiers
}

const formatChain = (target: string, parentByNode: Map<string, string | null>): string => {
  const chain: string[] = []
  let current: string | null | undefined = target
  while (current) {
    chain.push(current)
    current = parentByNode.get(current)
  }
  return chain.reverse().join(' -> ')
}

describe('workflow-preview runtime dependency boundary', () => {
  it('does not transitively reach forbidden app runtime modules or packages', () => {
    const visited = new Set<string>([ENTRY_FILE])
    const parentByFile = new Map<string, string | null>([
      [path.relative(WEB_ROOT, ENTRY_FILE).replaceAll(path.sep, '/'), null],
    ])
    const packageImporters = new Map<string, string>()
    const unresolvedInternal: string[] = []
    const queue = [ENTRY_FILE]

    while (queue.length > 0) {
      const currentFile = queue.shift()!
      const currentRel = path.relative(WEB_ROOT, currentFile).replaceAll(path.sep, '/')

      for (const specifier of extractRuntimeSpecifiers(currentFile)) {
        if (isAssetSpecifier(specifier)) continue

        if (isInternalSpecifier(specifier)) {
          const resolved = resolveInternalSpecifier(currentFile, specifier)
          if (!resolved) {
            unresolvedInternal.push(`${currentRel} -> ${specifier}`)
            continue
          }

          const resolvedRel = path.relative(WEB_ROOT, resolved).replaceAll(path.sep, '/')
          if (isTestFile(resolvedRel)) continue

          if (!visited.has(resolved)) {
            visited.add(resolved)
            parentByFile.set(resolvedRel, currentRel)
            queue.push(resolved)
          }
          continue
        }

        const pkg = toPackageName(specifier)
        if (!packageImporters.has(pkg)) packageImporters.set(pkg, currentRel)
      }
    }

    expect(unresolvedInternal).toEqual([])

    const forbiddenInternalViolations = [...visited]
      .map((file) => path.relative(WEB_ROOT, file).replaceAll(path.sep, '/'))
      .filter((relPath) =>
        FORBIDDEN_INTERNAL_PREFIXES.some(
          (prefix) => relPath === prefix || relPath.startsWith(prefix),
        ),
      )
      .map((relPath) => formatChain(relPath, parentByFile))

    const forbiddenPackageViolations = [...packageImporters.entries()]
      .filter(([pkg]) =>
        FORBIDDEN_PACKAGES.some((forbidden) => pkg === forbidden || pkg.startsWith(forbidden)),
      )
      .map(([pkg, importer]) => `${formatChain(importer, parentByFile)} -> ${pkg}`)

    expect(forbiddenInternalViolations).toEqual([])
    expect(forbiddenPackageViolations).toEqual([])
  })
})
