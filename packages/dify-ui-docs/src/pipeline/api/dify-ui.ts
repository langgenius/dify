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

const difyUiRoot = findPackageRoot(
  createRequire(import.meta.url).resolve('@langgenius/dify-ui/styles.css'),
)

const difyUiSourceRoot = path.join(difyUiRoot, 'src')

const difyUiTsconfig = path.join(difyUiRoot, 'tsconfig.json')

function readExportTargets(): ReadonlyMap<string, string> {
  const manifest: unknown = JSON.parse(
    fs.readFileSync(path.join(difyUiRoot, 'package.json'), 'utf8'),
  )
  const targets = new Map<string, string>()
  if (typeof manifest !== 'object' || manifest === null || !('exports' in manifest)) return targets
  const { exports } = manifest
  if (typeof exports !== 'object' || exports === null) return targets
  for (const [subpath, target] of Object.entries(exports)) {
    if (
      typeof target === 'object' &&
      target !== null &&
      'types' in target &&
      typeof target.types === 'string'
    )
      targets.set(subpath.replace(/^\.\//, ''), path.join(difyUiRoot, target.types))
  }
  return targets
}

const exportTargets = readExportTargets()

function resolveDifyUiModule(module: string) {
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

export { componentParts, difyUiSourceRoot, difyUiTsconfig, resolveDifyUiModule }
