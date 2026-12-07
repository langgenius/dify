import { readFileSync } from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { exportPackageDocs, verifyPackageDocs } from '../src/pipeline/package-docs'
import { resolveSiteUrl } from '../src/site/seo'

const docsRoot = path.resolve(import.meta.dirname, '..')
const contentDir = path.join(docsRoot, 'content')
const distDir = path.join(docsRoot, 'dist/client')
const difyUiRoot = path.resolve(docsRoot, '../dify-ui')

function parseOutDir(argv: readonly string[]): string {
  const flagIndex = argv.indexOf('--out')
  if (flagIndex === -1) return path.join(difyUiRoot, 'docs')
  const value = argv[flagIndex + 1]
  if (!value) throw new Error('Expected a directory path after --out')
  return path.resolve(process.cwd(), value)
}

const outDir = parseOutDir(process.argv.slice(2))
const difyUiPackage = JSON.parse(readFileSync(path.join(difyUiRoot, 'package.json'), 'utf8')) as {
  name?: unknown
  version?: unknown
}
const packageName = difyUiPackage.name
if (typeof packageName !== 'string' || packageName.trim() === '') {
  throw new Error('Missing package name in packages/dify-ui/package.json')
}
const version = typeof difyUiPackage.version === 'string' ? difyUiPackage.version : undefined
const origin = resolveSiteUrl()

const result = exportPackageDocs({
  contentDir,
  distDir,
  outDir,
  origin,
  packageName,
  version,
})
verifyPackageDocs({ outDir, expectedPages: result.pages })

console.log(
  `Exported and verified ${result.files.length} package doc files in ${path.relative(process.cwd(), outDir)}`,
)
