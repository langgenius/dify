import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'

function findPackageRoot(file: string) {
  let directory = path.dirname(file)
  while (!fs.existsSync(path.join(directory, 'package.json'))) {
    const parent = path.dirname(directory)
    if (parent === directory) throw new Error(`No package.json above ${file}`)
    directory = parent
  }
  return directory
}

type DifyUiPaths = {
  root: string
  source: string
  tsconfig: string
}

let paths: DifyUiPaths | undefined

function difyUiPaths() {
  if (!paths) {
    const root = findPackageRoot(
      createRequire(import.meta.url).resolve('@langgenius/dify-ui/styles.css'),
    )
    paths = { root, source: path.join(root, 'src'), tsconfig: path.join(root, 'tsconfig.json') }
  }
  return paths
}

const difyUiSourceRoot = difyUiPaths().source

function readExportTargets(): ReadonlyMap<string, string> {
  const difyUiRoot = difyUiPaths().root
  const manifest: unknown = JSON.parse(
    fs.readFileSync(path.join(difyUiRoot, 'package.json'), 'utf8'),
  )
  const targets = new Map<string, string>()
  if (typeof manifest !== 'object' || manifest === null || !('exports' in manifest)) return targets
  const { exports } = manifest
  if (typeof exports !== 'object' || exports === null) return targets
  const entries: [string, unknown][] = Object.entries(exports)
  for (const [subpath, target] of entries) {
    if (typeof target === 'string' && /\.tsx?$/.test(target))
      targets.set(subpath.replace(/^\.\//, ''), path.join(difyUiRoot, target))
  }
  return targets
}

let exportTargets: ReadonlyMap<string, string> | undefined

function resolveDifyUiModule(module: string) {
  exportTargets ??= readExportTargets()
  const file = exportTargets.get(module)
  if (!file) throw new Error(`@langgenius/dify-ui/${module} is not a public subpath`)
  return file
}

function manifestNames(source: string, pattern: RegExp) {
  return Array.from(source.matchAll(pattern)).flatMap(([, list = '']) =>
    list
      .split(',')
      .map(
        (specifier) =>
          specifier
            .trim()
            .split(/\s+as\s+/)
            .at(-1) ?? '',
      )
      .filter(Boolean),
  )
}

function readExportManifest(source: string) {
  return {
    values: manifestNames(source, /export\s*\{([^}]*)\}/g),
    types: manifestNames(source, /export\s+type\s*\{([^}]*)\}/g),
  }
}

function componentParts(source: string) {
  const { values, types } = readExportManifest(source)
  const typeNames = new Set(types)
  return values.filter((name) => typeNames.has(`${name}Props`))
}

let entryFiles: ReadonlySet<string> | undefined

const sourceExtensions = ['.ts', '.tsx', '/index.ts', '/index.tsx']

function resolveRelative(from: string, specifier: string) {
  const base = path.resolve(path.dirname(from), specifier)
  if (fs.existsSync(base) && fs.statSync(base).isFile()) return base
  return sourceExtensions
    .map((extension) => `${base}${extension}`)
    .find((file) => fs.existsSync(file))
}

type ModuleFile = {
  file: string
  source: string
}

type ReadModuleGraphOptions = {
  includePublicEntries?: boolean
  publicEntries?: ReadonlySet<string>
}

function comparePaths(a: string, b: string) {
  if (a < b) return -1
  if (a > b) return 1
  return 0
}

function getEntryFiles(): ReadonlySet<string> {
  exportTargets ??= readExportTargets()
  entryFiles ??= new Set(exportTargets.values())
  return entryFiles
}

function readModuleGraph(entry: string, options: ReadModuleGraphOptions = {}): ModuleFile[] {
  const { includePublicEntries = false, publicEntries } = options
  const entries = includePublicEntries ? undefined : (publicEntries ?? getEntryFiles())
  const files: ModuleFile[] = []
  const seen = new Set<string>()
  const queue = [path.resolve(entry)]
  for (let file = queue.shift(); file !== undefined; file = queue.shift()) {
    if (seen.has(file)) continue
    seen.add(file)
    const source = fs.readFileSync(file, 'utf8')
    files.push({ file, source })
    for (const [, specifier = ''] of source.matchAll(
      /(?:from|import)\s*['"](\.{1,2}(?:\/[^'"]*)?)['"]/g,
    )) {
      const resolved = resolveRelative(file, specifier)
      if (
        resolved &&
        !seen.has(resolved) &&
        (includePublicEntries || !entries?.has(resolved)) &&
        !/\.(?:spec|test)\.tsx?$/.test(resolved)
      )
        queue.push(resolved)
    }
  }
  return files.sort((a, b) => comparePaths(a.file, b.file))
}

let publicNames: ReadonlySet<string> | undefined

function publicExportNames() {
  exportTargets ??= readExportTargets()
  publicNames ??= new Set(
    Array.from(exportTargets.values()).flatMap((file) => {
      const { values, types } = readExportManifest(fs.readFileSync(file, 'utf8'))
      return [...values, ...types]
    }),
  )
  return publicNames
}

export {
  componentParts,
  difyUiPaths,
  difyUiSourceRoot,
  publicExportNames,
  readExportManifest,
  readExportTargets,
  readModuleGraph,
  resolveDifyUiModule,
}
