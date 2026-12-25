import { readFileSync } from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { parseArgs } from 'node:util'
import { difyUiPaths } from '../src/pipeline/api/dify-ui'
import { exportPackageDocs, verifyPackageDocs } from '../src/pipeline/package-docs'

const docsRoot = path.resolve(import.meta.dirname, '..')
const contentDir = path.join(docsRoot, 'content')
const distDir = path.join(docsRoot, 'dist/client')
const difyUiRoot = difyUiPaths().root

const { values } = parseArgs({
  args: process.argv.slice(2),
  options: {
    out: { type: 'string' },
  },
})

const outDir = values.out ? path.resolve(process.cwd(), values.out) : path.join(difyUiRoot, 'docs')
const difyUiPackage = JSON.parse(readFileSync(path.join(difyUiRoot, 'package.json'), 'utf8')) as {
  name?: unknown
  version?: unknown
}
const packageName = typeof difyUiPackage.name === 'string' ? difyUiPackage.name.trim() : ''
if (!packageName) {
  throw new Error('Missing package name in packages/dify-ui/package.json')
}
const version =
  typeof difyUiPackage.version === 'string' && difyUiPackage.version.trim() !== ''
    ? difyUiPackage.version.trim()
    : undefined

const result = exportPackageDocs({
  contentDir,
  distDir,
  outDir,
  packageName,
  version,
})
verifyPackageDocs({ outDir, expectedPages: result.pages })

console.log(
  `Exported and verified ${result.files.length} package doc files in ${path.relative(process.cwd(), outDir)}`,
)
