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
  utimesSync,
  writeFileSync,
} from 'node:fs'
import { dirname, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

export const contractsRoot = import.meta.dirname
const repo = resolve(contractsRoot, '../..')
const communitySurfaces = ['console', 'web', 'service', 'openapi'] as const
const enterpriseSurfaces = ['enterprise', 'enterprise-app-deploy'] as const
const surfaces: readonly Surface[] = [...communitySurfaces, ...enterpriseSurfaces]
const cachedRevisions = 4
const renderAttempts = 4

/** Set for commands whose caller shows the previous contracts and asks for current ones later. */
const allowsOutdated = () => process.env.OPENAPI_ALLOW_OUTDATED === '1'

const isEnterprise = (surface: Surface) => surface.startsWith('enterprise')

/**
 * A JSON file with the backend's documents, for builds without Python. The Web image exports it in
 * a separate stage. Otherwise the documents come from the Python sources in this checkout.
 */
const documentsFile = () => process.env.DIFY_OPENAPI_DOCUMENTS

// An exported file can describe another revision, so it never provides this checkout's previous contracts.
const cacheDirectory = () =>
  join(contractsRoot, 'node_modules/.cache', documentsFile() ? 'contracts-from-file' : 'contracts')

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
const isIgnored = (path: string) =>
  ignoredDirectories.has(path) || ignoredDirectories.has(path.split('/').at(-1)!)

/** Directories whose new Python files are inputs too, although `surfaceInputs` cannot list them yet. */
export function inputDirectories(surface: Surface): string[] {
  if (isEnterprise(surface) || documentsFile()) return []
  // Leave out the virtual environment, which has far more files than the backend.
  const api = readdirSync(join(repo, 'api'), { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && !isIgnored(`api/${entry.name}`))
    .map((entry) => `api/${entry.name}`)
  return [...api, 'dify-agent/src'].map((directory) => join(repo, directory))
}

/** Every file whose content can change the rendered contracts of a surface. */
export function surfaceInputs(surface: Surface): string[] {
  if (isEnterprise(surface)) return [...rendererFiles, enterpriseSnapshot(surface)]
  const documents = documentsFile()
  if (documents) return [...rendererFiles, documents]
  const python = globSync(['api/**/*.py', 'dify-agent/src/**/*.py'], {
    cwd: repo,
    exclude: isIgnored,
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

/** The content of each input, by its path in the repository. */
function digestFiles(files: string[]) {
  const digests = new Map<string, string>()
  for (const file of files)
    digests.set(
      relative(repo, file).replaceAll('\\', '/'),
      existsSync(file) ? createHash('sha256').update(readFileSync(file)).digest('hex') : 'missing',
    )
  return digests
}

/**
 * Identifies a set of inputs. An unread file counts only by its path: its content cannot change the
 * result, but a file that is added or removed can change what Python imports.
 */
export function inputsRevision(digests: Map<string, string>, unread = new Set<string>()) {
  const hash = createHash('sha256')
  for (const [file, digest] of digests)
    hash.update(`${file}\0${unread.has(file) ? 'unread' : digest}\0`)
  return hash.digest('hex').slice(0, 32)
}

const hashFiles = (files: string[]) => inputsRevision(digestFiles(files))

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
  const file = join(cacheDirectory(), `${surface}.revision`)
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

/** The Python files an export did not read, and the revision of its inputs without their content. */
type ReadSources = { unread: string[]; revision: string }
type CachedSurface = RenderedSurface & { sources?: ReadSources }

function readSources(digests: Map<string, string>, sources: string[]): ReadSources {
  const read = new Set(sources)
  const unread = [...digests.keys()].filter((file) => file.endsWith('.py') && !read.has(file))
  return { unread, revision: inputsRevision(digests, new Set(unread)) }
}

// Results of another renderer can have another structure, so they never serve as previous contracts.
const cacheFormat = hashFiles(
  ['declarations.ts', 'load.ts', 'render.ts'].map((file) => join(contractsRoot, file)),
).slice(0, 8)

const cacheFile = (surface: Surface, revision: string) =>
  join(cacheDirectory(), surface, `${cacheFormat}-${revision}.json`)

/** The cached results of a surface, latest first. */
function cachedResults(surface: Surface) {
  const directory = join(cacheDirectory(), surface)
  if (!existsSync(directory)) return []
  return readdirSync(directory)
    .filter((name) => name.endsWith('.json'))
    .map((name) => ({
      file: join(directory, name),
      current: name.startsWith(`${cacheFormat}-`),
      // Another process may have removed the entry since it was listed.
      time: statSync(join(directory, name), { throwIfNoEntry: false })?.mtimeMs ?? 0,
    }))
    .sort((left, right) => right.time - left.time)
}

function writeCache(surface: Surface, revision: string, rendered: CachedSurface) {
  writeAtomically(cacheFile(surface, revision), rendered)
  for (const { file } of cachedResults(surface).slice(cachedRevisions))
    rmSync(file, { force: true })
}

type BackendExport = {
  documents: Record<string, SwaggerDocument>
  /** The Python files that were read, by their path in the repository. */
  sources?: string[]
}

function exportBackend(): BackendExport {
  const file = documentsFile()
  if (file) return { documents: JSON.parse(readFileSync(file, 'utf8')) }
  const script = ['api/dev/export_contract_documents.py', '--with-sources']
  return JSON.parse(
    execFileSync('uv', ['run', '--frozen', '--project', 'api', 'python', ...script], {
      cwd: repo,
      encoding: 'utf8',
      maxBuffer: 64 * 1024 * 1024,
      stdio: ['ignore', 'pipe', 'inherit'],
      timeout: 180_000,
    }),
  )
}

/** Runs in its own process because the generator is asynchronous and module loaders are not. */
async function render(surface: Surface) {
  // Hash first: a source edited during the export then invalidates this result.
  const digests = digestFiles(surfaceInputs(surface))
  const revision = inputsRevision(digests)
  const { renderApi, renderConsole, renderDocument, renderEnterprise } = await import('./render.ts')
  if (isEnterprise(surface)) {
    const document = JSON.parse(readFileSync(enterpriseSnapshot(surface), 'utf8'))
    writeCache(surface, revision, await renderEnterprise(document))
    return
  }
  const { documents, sources } = exportBackend()
  const read = sources && readSources(digests, sources)
  const document = (name: string) => {
    if (!documents[name]) throw new Error(`The backend export has no ${name}`)
    return documents[name]
  }
  const renderer = hashFiles(rendererFiles)
  const renderCached = async (
    name: Surface,
    renderSurface: (render: typeof renderDocument) => Promise<RenderedSurface>,
  ) => {
    const file = join(cacheDirectory(), `${name}.documents`)
    const { current, render } = reuseDocuments(readJson(file) ?? {}, renderer, renderDocument)
    writeCache(name, revision, { ...(await renderSurface(render)), sources: read })
    writeAtomically(file, current)
  }
  // Importing the backend takes most of the time, so use its one export for every surface.
  for (const name of communitySurfaces) {
    if (name !== surface && !documents[`${name}-openapi.json`]) continue
    await renderCached(name, (render) =>
      name === 'console'
        ? renderConsole(
            document('console-openapi.json'),
            document('fastopenapi-console-openapi.json'),
            render,
          )
        : renderApi(document(`${name}-openapi.json`), render),
    )
  }
}

const loaded = new Map<Surface, RenderedSurface>()
const outdated = new Set<Surface>()

/** Whether the loaded contracts may differ from the current schemas until `refreshSurface` runs. */
export const isOutdated = (surface: Surface) => outdated.has(surface)

/** A cached result that differs from the current inputs only in files its export did not read. */
function readEquivalent(surface: Surface, revision: string): RenderedSurface | undefined {
  if (isEnterprise(surface) || documentsFile()) return undefined
  const digests = digestFiles(surfaceInputs(surface))
  // Another edit happened since, so the caller has to start over.
  if (inputsRevision(digests) !== revision) return undefined
  for (const { file, current } of cachedResults(surface)) {
    const rendered = current ? readJson<CachedSurface>(file) : undefined
    if (!rendered?.sources) continue
    const { sources } = rendered
    if (inputsRevision(digests, new Set(sources.unread)) !== sources.revision) continue
    try {
      // Moving it keeps the other results, and the earlier inputs find it the same way.
      renameSync(file, cacheFile(surface, revision))
    } catch {
      // Another process moved it after this one read it.
    }
    return rendered
  }
  return undefined
}

function readCache(surface: Surface): RenderedSurface | undefined {
  const revision = surfaceRevision(surface)
  const file = cacheFile(surface, revision)
  const rendered = readJson<RenderedSurface>(file) ?? readEquivalent(surface, revision)
  if (rendered) {
    const now = new Date()
    try {
      // The entry in use is the latest one, also after switching back to an earlier branch.
      utimesSync(file, now, now)
    } catch {
      // Another process removed it after this one read it.
    }
  }
  return rendered
}

function readPreviousCache(surface: Surface): RenderedSurface | undefined {
  const previous = cachedResults(surface).find(({ current }) => current)
  return previous && readJson(previous.file)
}

const renderArguments = (surface: Surface) => [fileURLToPath(import.meta.url), surface]
// A source edited before the renderer reads it gives the result a newer revision than requested.
const unstableSources = (surface: Surface) =>
  new Error(`The ${surface} schemas kept changing while their contracts were rendered`)

/**
 * Contracts of one surface, rendered from the current schemas and cached by content. With
 * `allowOutdated`, changed schemas do not block: the previous contracts load until a refresh.
 */
export function loadSurface(surface: Surface, allowOutdated = allowsOutdated()): RenderedSurface {
  let rendered = loaded.get(surface)
  if (!rendered && allowOutdated) {
    rendered = readCache(surface)
    if (!rendered) {
      rendered = readPreviousCache(surface)
      if (rendered) outdated.add(surface)
    }
  }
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
      outdated.delete(surface)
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

export function contractSource(
  { surface, module }: ContractModule,
  allowOutdated?: boolean,
): string {
  let source = loadSurface(surface, allowOutdated).modules[module]
  if (source === undefined && outdated.has(surface)) {
    // The schemas gained this module after the previous contracts were rendered.
    loaded.delete(surface)
    outdated.delete(surface)
    source = loadSurface(surface, false).modules[module]
  }
  if (source === undefined) throw new Error(`Unknown contract module: ${surface}/${module}`)
  return source
}

if (import.meta.main) {
  const surface = process.argv[2] as Surface
  if (!surfaces.includes(surface)) throw new Error(`Expected one of ${surfaces.join(', ')}`)
  await render(surface)
}
