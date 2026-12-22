import type { SwaggerDocument } from './api-documents.ts'
import type { RenderedDocument, RenderedSurface, Surface } from './render.ts'
import { execFile, execFileSync } from 'node:child_process'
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
import { promisify } from 'node:util'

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
  'declarations.ts',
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
  const configuration = ['api/pyproject.toml', 'api/uv.lock', 'dify-agent/pyproject.toml']
  return [...rendererFiles, ...[...python, ...configuration].sort().map((file) => join(repo, file))]
}

function writeAtomically(file: string, value: unknown) {
  mkdirSync(dirname(file), { recursive: true })
  const temporary = `${file}.${randomUUID()}.tmp`
  writeFileSync(temporary, JSON.stringify(value))
  // Parallel processes may write the same file; a rename never exposes a partial one.
  renameSync(temporary, file)
}

const readJson = <T>(file: string): T | undefined =>
  existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : undefined

function hashFiles(files: string[]) {
  const hash = createHash('sha256')
  for (const file of files) {
    hash.update(`${file.replace(repo, '')}\0`)
    hash.update(existsSync(file) ? readFileSync(file) : '\0missing')
  }
  return hash.digest('hex').slice(0, 32)
}

/**
 * Identifies the rendered result by the content of its inputs. The file attributes tell whether the
 * last answer still holds, because reading thousands of Python files takes most of a cached load.
 */
function surfaceRevision(surface: Surface) {
  const inputs = surfaceInputs(surface)
  const attributes = createHash('sha256')
  let changed = 0
  // Read the attributes before the content, so an edit in between makes them outdated.
  for (const file of inputs) {
    const stat = statSync(file, { throwIfNoEntry: false })
    changed = Math.max(changed, stat?.ctimeMs ?? 0)
    attributes.update(JSON.stringify([file, stat?.mtimeMs, stat?.ctimeMs, stat?.size]))
  }
  const stamp = attributes.digest('hex')
  const file = join(cacheDirectory, `${surface}.revision`)
  const known = readJson<{ revision: string; stamp: string }>(file)
  if (known?.stamp === stamp) return known.revision
  const revision = hashFiles(inputs)
  // Another edit within the timestamp resolution of the file system would keep the attributes.
  if (Date.now() - changed > 1000) writeAtomically(file, { revision, stamp })
  return revision
}

/**
 * Renders only documents that are not in `previous`. Most backend edits leave the documents of
 * nearly all Console segments unchanged.
 */
export function reuseDocuments(
  previous: Record<string, RenderedDocument>,
  renderer: string,
  render: (document: SwaggerDocument) => Promise<RenderedDocument>,
) {
  const current: Record<string, RenderedDocument> = {}
  return {
    current,
    render: async (document: SwaggerDocument) => {
      const key = createHash('sha256')
        .update(renderer)
        .update(JSON.stringify(document))
        .digest('hex')
      return (current[key] ??= previous[key] ?? (await render(document)))
    },
  }
}

const cacheFile = (surface: Surface, revision: string) =>
  join(cacheDirectory, surface, `${revision}.json`)

function writeCache(surface: Surface, revision: string, rendered: RenderedSurface) {
  const directory = join(cacheDirectory, surface)
  writeAtomically(cacheFile(surface, revision), rendered)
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
  const { renderApi, renderConsole, renderDocument, renderEnterprise } = await import('./render.ts')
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
  const renderer = hashFiles(rendererFiles)
  const renderCached = async (
    name: Surface,
    renderSurface: (render: typeof renderDocument) => Promise<RenderedSurface>,
  ) => {
    const file = join(cacheDirectory, `${name}.documents`)
    const { current, render } = reuseDocuments(readJson(file) ?? {}, renderer, renderDocument)
    writeCache(name, revision, await renderSurface(render))
    writeAtomically(file, current)
  }
  if (surface === 'console') {
    await renderCached(surface, (render) =>
      renderConsole(
        document('console-openapi.json'),
        document('fastopenapi-console-openapi.json'),
        render,
      ),
    )
    return
  }
  // One export contains these documents, so render them together.
  for (const name of communitySurfaces)
    if (name !== 'console')
      await renderCached(name, (render) => renderApi(document(`${name}-openapi.json`), render))
}

const loaded = new Map<Surface, RenderedSurface>()

function readCache(surface: Surface): RenderedSurface | undefined {
  return readJson(cacheFile(surface, surfaceRevision(surface)))
}

const renderArguments = (surface: Surface) => [fileURLToPath(import.meta.url), surface]
// A source edited before the renderer reads it gives the result a newer revision than requested.
const unstableSources = (surface: Surface) =>
  new Error(`The ${surface} schemas kept changing while their contracts were rendered`)

/** Contracts of one surface, rendered from the current schemas and cached by content. */
export function loadSurface(surface: Surface): RenderedSurface {
  let rendered = loaded.get(surface)
  for (let attempt = 0; !rendered && attempt < renderAttempts; attempt++) {
    rendered = readCache(surface)
    if (!rendered)
      execFileSync(process.execPath, renderArguments(surface), {
        stdio: ['ignore', 'ignore', 'inherit'],
      })
  }
  if (!rendered) throw unstableSources(surface)
  loaded.set(surface, rendered)
  return rendered
}

/**
 * Renders a loaded surface again without blocking, and returns the names of its changed modules.
 * The previous contracts stay available until then, and remain if the backend cannot be exported.
 */
export async function refreshSurface(surface: Surface): Promise<string[]> {
  for (let attempt = 0; attempt < renderAttempts; attempt++) {
    const rendered = readCache(surface)
    if (rendered) {
      const previous = loaded.get(surface)?.modules ?? {}
      loaded.set(surface, rendered)
      return Object.keys({ ...previous, ...rendered.modules }).filter(
        (module) => previous[module] !== rendered.modules[module],
      )
    }
    await promisify(execFile)(process.execPath, renderArguments(surface))
  }
  throw unstableSources(surface)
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
