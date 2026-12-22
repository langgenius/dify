import type { SwaggerDocument } from './api-documents.ts'
import type { RenderedSurface, Surface } from './render.ts'
import { execFileSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import {
  existsSync,
  globSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  renameSync,
  rmSync,
  statSync,
  writeFileSync,
} from 'node:fs'
import { dirname, join, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

export const contractsRoot = import.meta.dirname
const repo = resolve(contractsRoot, '../..')
const cacheDirectory = join(contractsRoot, 'node_modules/.cache/contracts')
const communitySurfaces = ['console', 'web', 'service', 'openapi'] as const
const enterpriseSurfaces = ['enterprise', 'enterprise-app-deploy'] as const
const surfaces: readonly Surface[] = [...communitySurfaces, ...enterpriseSurfaces]
const cachedRevisions = 4
const renderAttempts = 4

const isEnterprise = (surface: Surface) => surface.startsWith('enterprise')

/**
 * A JSON file with the backend's documents, for builds without Python. The Web image exports it in
 * a separate stage. Otherwise the documents come from the Python sources in this checkout.
 */
const documentsFile = () => process.env.DIFY_OPENAPI_DOCUMENTS

// The lockfile and catalog select the generator versions.
const rendererFiles = [
  '../../pnpm-lock.yaml',
  '../../pnpm-workspace.yaml',
  'api-documents.ts',
  'api-generation.ts',
  'enterprise-generation.ts',
  'event-streams.ts',
  'load.ts',
  'package.json',
  'render.ts',
  'typescript-generation.ts',
].map((file) => join(contractsRoot, file))

const enterpriseSnapshot = (surface: Surface) =>
  join(contractsRoot, 'generated', surface, 'openapi.gen.json')

const ignoredDirectories = new Set(['.venv', 'node_modules', '__pycache__', 'api/tests'])

/** Every file whose content can change the rendered contracts of a surface. */
export function surfaceInputs(surface: Surface): string[] {
  if (isEnterprise(surface)) return [...rendererFiles, enterpriseSnapshot(surface)]
  const documents = documentsFile()
  if (documents) return [...rendererFiles, documents]
  const python = globSync(['api/**/*.py', 'dify-agent/src/**/*.py'], {
    cwd: repo,
    exclude: (path) =>
      ignoredDirectories.has(path) || ignoredDirectories.has(path.split('/').at(-1)!),
  })
  const configuration = [
    'api/pyproject.toml',
    'api/uv.lock',
    'dify-agent/pyproject.toml',
    '.env',
    'api/.env',
  ]
  return [...rendererFiles, ...[...python, ...configuration].sort().map((file) => join(repo, file))]
}

/** Settings that backend models read while they define their schemas. */
export const schemaVariables = ['DATASET_DESCRIPTION_MAX_LENGTH']

/** Identifies the rendered result by the content of its inputs. */
function surfaceRevision(surface: Surface) {
  const hash = createHash('sha256')
  for (const name of schemaVariables) hash.update(`${name}=${process.env[name] ?? ''}\0`)
  for (const file of surfaceInputs(surface)) {
    hash.update(`${file.replace(repo, '')}\0`)
    hash.update(existsSync(file) ? readFileSync(file) : '\0missing')
  }
  return hash.digest('hex').slice(0, 32)
}

const cacheFile = (surface: Surface, revision: string) =>
  join(cacheDirectory, surface, `${revision}.json`)

function writeCache(surface: Surface, revision: string, rendered: RenderedSurface) {
  const directory = join(cacheDirectory, surface)
  mkdirSync(directory, { recursive: true })
  const temporary = join(directory, `${randomUUID()}.tmp`)
  writeFileSync(temporary, JSON.stringify(rendered))
  // Parallel processes may render the same revision; a rename never exposes a partial file.
  renameSync(temporary, cacheFile(surface, revision))
  const outdated = readdirSync(directory)
    .filter((name) => name.endsWith('.json'))
    .map((name) => ({
      name,
      // Another process may have removed the entry since it was listed.
      time: statSync(join(directory, name), { throwIfNoEntry: false })?.mtimeMs ?? 0,
    }))
    .sort((left, right) => right.time - left.time)
    .slice(cachedRevisions)
  for (const { name } of outdated) rmSync(join(directory, name), { force: true })
}

function exportPython(script: string): Record<string, SwaggerDocument> {
  return JSON.parse(
    execFileSync('uv', ['run', '--frozen', '--project', 'api', 'python', script], {
      cwd: repo,
      encoding: 'utf8',
      maxBuffer: 64 * 1024 * 1024,
      stdio: ['ignore', 'pipe', 'inherit'],
      timeout: 180_000,
    }),
  )
}

function backendDocuments(surface: Surface): Record<string, SwaggerDocument> {
  const file = documentsFile()
  if (file) return JSON.parse(readFileSync(file, 'utf8'))
  if (surface !== 'console') return exportPython('api/dev/export_contract_documents.py')
  const { console, fast } = exportPython('api/dev/cached_console_openapi.py')
  return { 'console-openapi.json': console!, 'fastopenapi-console-openapi.json': fast! }
}

/** Runs in its own process because the generator is asynchronous and module loaders are not. */
async function render(surface: Surface) {
  // Hash first: a source edited during the export then invalidates this result.
  const revision = surfaceRevision(surface)
  const { renderApi, renderConsole, renderEnterprise } = await import('./render.ts')
  if (isEnterprise(surface)) {
    const document = JSON.parse(readFileSync(enterpriseSnapshot(surface), 'utf8'))
    writeCache(surface, revision, await renderEnterprise(document))
    return
  }
  const documents = backendDocuments(surface)
  const document = (name: string) => {
    if (!documents[name]) throw new Error(`The backend export has no ${name}`)
    return documents[name]
  }
  if (surface === 'console') {
    const rendered = await renderConsole(
      document('console-openapi.json'),
      document('fastopenapi-console-openapi.json'),
    )
    writeCache(surface, revision, rendered)
    return
  }
  // One export contains these documents, so render them together.
  for (const name of communitySurfaces)
    if (name !== 'console')
      writeCache(name, revision, await renderApi(document(`${name}-openapi.json`)))
}

const loaded = new Map<Surface, RenderedSurface>()

/** Forgets loaded contracts after an input changed. */
export const resetSurfaces = () => loaded.clear()

/** Contracts of one surface, rendered from the current schemas and cached by content. */
export function loadSurface(surface: Surface): RenderedSurface {
  const known = loaded.get(surface)
  if (known) return known
  // A source edited before the renderer reads it gives the result a newer revision than requested.
  for (let attempt = 0; attempt < renderAttempts; attempt++) {
    const file = cacheFile(surface, surfaceRevision(surface))
    if (existsSync(file)) {
      const rendered: RenderedSurface = JSON.parse(readFileSync(file, 'utf8'))
      loaded.set(surface, rendered)
      return rendered
    }
    execFileSync(process.execPath, [fileURLToPath(import.meta.url), surface], {
      stdio: ['ignore', 'ignore', 'inherit'],
    })
  }
  throw new Error(`The ${surface} schemas kept changing while their contracts were rendered`)
}

const specifierPattern =
  /^@dify\/contracts\/(?:api\/(console|web|service|openapi)|(enterprise(?:-app-deploy)?))\/((?:[a-z\d-]+\/)?[a-z]+\.gen)$/

type ContractModule = { surface: Surface; module: string }

/** The rendered module a public specifier such as `@dify/contracts/api/web/zod.gen` names. */
export function parseContractSpecifier(specifier: string): ContractModule | undefined {
  const [, api, enterprise, module] = specifierPattern.exec(specifier) ?? []
  return module ? { surface: (api ?? enterprise) as Surface, module } : undefined
}

// Virtual files live inside the package, so their `zod` and `@orpc/contract` imports resolve there.
const virtualRoot = join(contractsRoot, 'virtual') + sep

/** The rendered module at a virtual file path. */
export function parseContractFile(file: string): ContractModule | undefined {
  if (!file.startsWith(virtualRoot)) return undefined
  const [surface, ...module] = file
    .slice(virtualRoot.length)
    .replace(/\.ts(?:\?.*)?$/, '')
    .split(sep)
  return { surface: surface as Surface, module: module.join('/') }
}

/** The virtual file of a public specifier, or of a relative import between rendered modules. */
export function resolveContract(specifier: string, importer: string | undefined) {
  const parent = importer && specifier.startsWith('./') ? parseContractFile(importer) : undefined
  const requested =
    parseContractSpecifier(specifier) ??
    (parent && { ...parent, module: join(dirname(parent.module), specifier) })
  return requested && join(virtualRoot, requested.surface, `${requested.module}.ts`)
}

export function contractSource({ surface, module }: ContractModule): string {
  const source = loadSurface(surface).modules[module]
  if (source === undefined) throw new Error(`Unknown contract module: ${surface}/${module}`)
  return source
}

if (import.meta.main) {
  const surface = process.argv[2] as Surface
  if (!surfaces.includes(surface)) throw new Error(`Expected one of ${surfaces.join(', ')}`)
  await render(surface)
}
