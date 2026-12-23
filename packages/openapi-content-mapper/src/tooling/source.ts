import { execFile, execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, globSync, readFileSync, statSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { setTimeout } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { record } from '../document.js'

/** Exports by descriptor. An `undefined` identity marks one that may not match its inputs. */
const sources = new Map<string, { identity: string | undefined; content: string }>()
/** The latest result of each command whose descriptors `select` different documents. */
const sharedExports = new Map<string, { identity: string; output: string }>()
const physicalPath = (file: string) => (file.startsWith('file:') ? fileURLToPath(file) : file)
export const isTypeSource = (file: string) => file.endsWith('.openapi-types')
export const isSource = (file: string) => file.endsWith('.openapi-source') || isTypeSource(file)

function strings(value: unknown, name: string): string[] {
  if (!Array.isArray(value) || value.some((item) => typeof item !== 'string' || !item))
    throw new Error(`${name} must be an array of non-empty strings`)
  return value as string[]
}

type SourceConfig = {
  config: Record<string, unknown>
  cwd: string
  descriptors: Map<string, string>
}

/** Resolve extends and cwd relative to the descriptor that defines them. */
function sourceConfig(
  content: string,
  file: string,
  watched: Set<string>,
  parents = new Set<string>(),
): SourceConfig {
  if (parents.has(file)) throw new Error(`Circular source descriptor inheritance: ${file}`)
  parents.add(file)
  const own = record(JSON.parse(content))
  if (own.cwd !== undefined && typeof own.cwd !== 'string')
    throw new Error('cwd must be a string relative to the source descriptor')
  let inherited: SourceConfig = { config: {}, cwd: dirname(file), descriptors: new Map() }
  if (own.extends !== undefined) {
    if (typeof own.extends !== 'string' || !own.extends)
      throw new Error('extends must be a non-empty relative descriptor path')
    const parent = resolve(dirname(file), own.extends)
    watched.add(parent)
    inherited = sourceConfig(readFileSync(parent, 'utf8'), parent, watched, parents)
  }
  inherited.descriptors.set(file, content)
  return {
    config: { ...inherited.config, ...own },
    cwd: own.cwd === undefined ? inherited.cwd : resolve(dirname(file), own.cwd),
    descriptors: inherited.descriptors,
  }
}

/** The directory to watch for files newly matching a glob. */
function globDirectory(pattern: string, cwd: string): string | undefined {
  const wildcard = pattern.search(/[*?{[]/)
  if (wildcard < 0) return undefined
  const prefix = pattern.slice(0, wildcard)
  return resolve(cwd, /[/\\]$/.test(prefix) ? prefix : dirname(prefix))
}

export type InputSnapshot = { dependencies: string[]; identity: string }

function inspectInputs(
  config: Record<string, unknown>,
  cwd: string,
  watched: Set<string>,
): InputSnapshot {
  const inputs = strings(config.inputs, 'inputs')
  const exclude = strings(config.exclude ?? [], 'exclude')
  if (!inputs.length) throw new Error('inputs must declare the files used by the exporter')
  const envFiles = strings(config.envFiles ?? [], 'envFiles')
  const env = [...strings(config.env ?? [], 'env'), ...envFiles]
  const dependencies = new Set<string>()
  const optional = new Set(
    [
      ...strings(config.optionalInputs ?? [], 'optionalInputs'),
      // The variable selects the file, so its content matters as well as its path.
      ...envFiles.flatMap((name) => process.env[name] || []),
    ].map((input) => resolve(cwd, input)),
  )
  for (const input of optional) {
    dependencies.add(input)
    dependencies.add(dirname(input))
  }
  for (const input of inputs) {
    const matches = globSync(input, {
      cwd,
      exclude: ['**/node_modules/**', '**/.venv/**', '**/.git/**', '**/__pycache__/**', ...exclude],
    })
    // A branch switch may remove a file between the scan and this check.
    const matchedFiles = matches.filter((match) =>
      statSync(resolve(cwd, match), { throwIfNoEntry: false })?.isFile(),
    )
    const directory = globDirectory(input, cwd)
    if (!matchedFiles.length) {
      watched.add(directory ?? resolve(cwd, input))
      throw new Error(`No source input files match ${input} in ${cwd}`)
    }
    if (directory) dependencies.add(directory)
    for (const match of matchedFiles) {
      const dependency = resolve(cwd, match)
      dependencies.add(dependency)
      // Watch parent directories too, so newly added and removed source files invalidate caches.
      dependencies.add(dirname(dependency))
    }
  }
  const files = [...dependencies].sort()
  const hash = createHash('sha256')
  for (const name of env) hash.update(JSON.stringify([name, process.env[name] ?? null]))
  for (const dependency of files) {
    const stat = statSync(dependency, { throwIfNoEntry: false })
    if (!stat) {
      hash.update(JSON.stringify([dependency, 'missing']))
      continue
    }
    // Tiny optional configuration files can be rewritten within one filesystem
    // timestamp tick. Their contents must distinguish same-size rapid edits.
    if (optional.has(dependency) && stat.isFile()) {
      hash.update(dependency).update(readFileSync(dependency))
      continue
    }
    hash.update(
      JSON.stringify(
        stat.isDirectory()
          ? [dependency, 'directory']
          : [dependency, stat.mtimeMs, stat.ctimeMs, stat.size],
      ),
    )
  }
  return { dependencies: files, identity: hash.digest('hex') }
}

/** Source descriptors are authored inputs; the exported OpenAPI document stays in memory. */
export function inspectSource(
  content: string,
  fileName: string,
  inputSnapshots?: Map<string, InputSnapshot>,
  /** Collects the files whose changes may fix a failed inspection. */
  watched = new Set<string>(),
) {
  const file = physicalPath(fileName)
  const { config, cwd, descriptors } = sourceConfig(content, file, watched)
  const command = strings(config.command, 'command')
  if (!command.length) throw new Error('command must contain an executable')
  const args = strings(config.args ?? [], 'args')
  const { select } = config
  if (select !== undefined && (typeof select !== 'string' || !select))
    throw new Error('select must be a non-empty property name')
  const allowOutdated = config.allowOutdated ?? false
  if (typeof allowOutdated !== 'boolean') throw new TypeError('allowOutdated must be a boolean')
  const timeout = config.timeoutMs ?? 60000
  if (typeof timeout !== 'number' || !Number.isSafeInteger(timeout) || timeout <= 0)
    throw new Error('timeoutMs must be a positive integer')
  // This cache lives for one project registration only. Modules sharing input
  // globs reuse the scan, while every project refresh reads fresh filesystem state.
  const key = JSON.stringify([
    cwd,
    config.inputs,
    config.exclude,
    config.optionalInputs,
    config.env,
    config.envFiles,
  ])
  let inputs = inputSnapshots?.get(key)
  if (!inputs) {
    inputs = inspectInputs(config, cwd, watched)
    inputSnapshots?.set(key, inputs)
  }
  const hash = createHash('sha256').update(content).update(cwd).update(inputs.identity)
  for (const [descriptor, text] of descriptors) hash.update(descriptor).update(text)
  return {
    command: [...command, ...args],
    cwd,
    select,
    allowOutdated,
    inputs: inputs.identity,
    timeout,
    dependencies: [...new Set([...descriptors.keys(), ...inputs.dependencies])].sort(),
    identity: hash.digest('hex'),
  }
}

type Source = ReturnType<typeof inspectSource>

function exporter(source: Source, outdated = false) {
  const [executable, ...args] = source.command
  return {
    file: executable === 'node' ? process.execPath : executable!,
    args,
    options: {
      cwd: source.cwd,
      encoding: 'utf8' as const,
      timeout: source.timeout,
      maxBuffer: 64 * 1024 * 1024,
      env: outdated ? { ...process.env, OPENAPI_ALLOW_OUTDATED: '1' } : process.env,
    },
  }
}

const exportError = (fileName: string, error: unknown) =>
  new Error(
    `OpenAPI export failed for ${fileName}: ${error instanceof Error ? error.message : String(error)}`,
  )

function selectDocument(output: string, select: string | undefined, fileName: string) {
  if (select === undefined) return output
  const document = record(JSON.parse(output))[select]
  if (!document) throw new Error(`The exporter for ${fileName} wrote no ${select} document`)
  return JSON.stringify(document)
}

/** Descriptors that select documents of one command reuse its output while the inputs match. */
const sharedCommand = (source: Source) =>
  source.select === undefined ? undefined : JSON.stringify([source.cwd, source.command])

/** Never cache empty/invalid stdout; exporter logs belong on stderr. */
function cacheExport(fileName: string, identity: string | undefined, content: string) {
  const document = record(JSON.parse(content))
  if (isTypeSource(fileName)) {
    if (typeof document.typescript !== 'string' || !document.typescript.trim())
      throw new Error(
        `Type exporter for ${fileName} must write a non-empty typescript string in JSON`,
      )
  } else if (typeof document.openapi !== 'string' || !document.paths)
    throw new Error(`OpenAPI exporter for ${fileName} must write an OpenAPI document to stdout`)
  sources.set(fileName, { identity, content })
}

export function resolveDocument(
  content: string,
  fileName: string,
  /** Accept an export of older inputs, because the caller refreshes an outdated result. */
  allowOutdated = false,
  inputSnapshots?: Map<string, InputSnapshot>,
) {
  if (!isSource(fileName)) return { content, dependencies: [] as string[], outdated: false }
  const source = inspectSource(content, fileName, inputSnapshots)
  const cached = sources.get(fileName)
  if (cached && (allowOutdated || cached.identity === source.identity))
    return {
      content: cached.content,
      dependencies: source.dependencies,
      outdated: cached.identity !== source.identity,
    }
  // The exporter may then write its previous document instead of waiting for a current one.
  const outdated = allowOutdated && source.allowOutdated
  const { file, args, options } = exporter(source, outdated)
  const command = sharedCommand(source)
  const inputs = outdated ? `outdated ${source.inputs}` : source.inputs
  const shared = command === undefined ? undefined : sharedExports.get(command)
  let output: string
  if (shared?.identity === inputs) output = shared.output
  else {
    try {
      output = execFileSync(file, args, { ...options, stdio: ['ignore', 'pipe', 'pipe'] })
    } catch (error) {
      throw exportError(fileName, error)
    }
    if (command !== undefined) sharedExports.set(command, { identity: inputs, output })
  }
  const selected = selectDocument(output, source.select, fileName)
  cacheExport(fileName, outdated ? undefined : source.identity, selected)
  return { content: selected, dependencies: source.dependencies, outdated }
}

/** Runs a command source again without blocking. Returns whether its document changed. */
async function refreshDocument(source: Source, fileName: string): Promise<boolean> {
  const cached = sources.get(fileName)
  if (cached?.identity === source.identity) return false
  const command = sharedCommand(source)
  const shared = command === undefined ? undefined : sharedExports.get(command)
  let output: string
  if (shared?.identity === source.inputs) output = shared.output
  else {
    const { file, args, options } = exporter(source)
    const result = await promisify(execFile)(file, args, options).catch((error: unknown) => {
      throw exportError(fileName, error)
    })
    output = result.stdout
    if (command !== undefined) sharedExports.set(command, { identity: source.inputs, output })
  }
  const selected = selectDocument(output, source.select, fileName)
  cacheExport(fileName, source.identity, selected)
  return cached?.content !== selected
}

/**
 * An exporter can take seconds, so run it in the background. The caller keeps the previous document
 * until a different one is ready, and also when the export fails.
 */
export function backgroundRefresh({
  onInputs,
  onChange,
  onError,
}: {
  /** Reports the current inputs before each export, because a changed descriptor can select others. */
  onInputs?: (fileName: string, dependencies: string[]) => void
  onChange: (fileName: string) => Promise<void> | void
  onError: (error: unknown) => void
}) {
  const queue = new Set<string>()
  let running = false
  return async (fileName: string) => {
    queue.add(fileName)
    if (running) return
    running = true
    while (queue.size) {
      // Collect the other files of a branch switch or a formatter run.
      await setTimeout(100)
      const files = [...queue]
      queue.clear()
      const inputSnapshots = new Map<string, InputSnapshot>()
      for (const file of files) {
        try {
          const source = inspectSource(await readFile(file, 'utf8'), file, inputSnapshots)
          onInputs?.(file, source.dependencies)
          if (await refreshDocument(source, file)) await onChange(file)
        } catch (error) {
          onError(error)
        }
      }
    }
    running = false
  }
}

type OptionDiagnostic = { path: (string | number)[]; messageText: string; code: number }

/**
 * TS must know external inputs before transforming files, including on incremental builds. Problems
 * become diagnostics: after a failed request TS would watch nothing, and miss the change that fixes it.
 */
export function sourceProject(
  configFileName: unknown,
  options: unknown,
  bundledDirectory?: string,
) {
  const optionDiagnostics: OptionDiagnostic[] = []
  const report = (path: OptionDiagnostic['path'], messageText: string) =>
    optionDiagnostics.push({ path, messageText, code: 1003 })
  function attempt(path: OptionDiagnostic['path'], run: () => void, prefix = '') {
    try {
      run()
    } catch (error) {
      report(path, prefix + (error instanceof Error ? error.message : String(error)))
    }
  }
  let entries: string[] = []
  attempt(['sources'], () => {
    const sources = strings(record(options).sources ?? [], 'options.sources')
    if (sources.length && (typeof configFileName !== 'string' || !configFileName))
      throw new Error('Command sources require a tsconfig file')
    entries = sources
  })
  const directory =
    typeof configFileName === 'string' && configFileName ? dirname(configFileName) : process.cwd()
  const registered = new Set<string>()
  const optionPaths = new Map<string, OptionDiagnostic['path']>()
  const watchedFiles = new Set<string>()
  // Workspace-only contract sources belong to this package, never the consumer.
  // The published SDK has no contracts directory and needs no repository inputs.
  if (bundledDirectory && existsSync(bundledDirectory)) {
    watchedFiles.add(bundledDirectory)
    for (const file of globSync('**/*.openapi-types', { cwd: bundledDirectory }).sort()) {
      registered.add(resolve(bundledDirectory, file))
      let parent = dirname(resolve(bundledDirectory, file))
      while (parent !== bundledDirectory && parent !== dirname(parent)) {
        watchedFiles.add(parent)
        parent = dirname(parent)
      }
    }
  }
  for (const [index, entry] of entries.entries()) {
    const path = ['sources', index]
    const register = (file: string) => {
      registered.add(file)
      optionPaths.set(file, path)
    }
    const base = globDirectory(entry, directory)
    if (base) {
      watchedFiles.add(base)
      const matches = globSync(entry, { cwd: directory }).sort()
      if (!matches.length) report(path, `No source descriptors match ${entry}`)
      for (const match of matches) {
        register(resolve(directory, match))
        let parent = dirname(resolve(directory, match))
        while (parent !== base && parent !== dirname(parent)) {
          watchedFiles.add(parent)
          parent = dirname(parent)
        }
      }
    } else register(resolve(directory, entry))
  }
  const hash = createHash('sha256')
  const documentHash = createHash('sha256')
  const refreshable = new Set<string>()
  const inputSnapshots = new Map<string, InputSnapshot>()
  for (const file of registered) {
    watchedFiles.add(file)
    const inspect = () => {
      const content = readFileSync(file, 'utf8')
      const source = inspectSource(content, file, inputSnapshots, watchedFiles)
      hash.update(source.identity)
      if (source.allowOutdated) refreshable.add(file)
      documentHash.update(
        source.allowOutdated ? content + sources.get(file)?.content : source.identity,
      )
      for (const dependency of source.dependencies) watchedFiles.add(dependency)
    }
    attempt(optionPaths.get(file) ?? [], inspect, `${file}: `)
  }
  hash.update(JSON.stringify(optionDiagnostics))
  documentHash.update(JSON.stringify(optionDiagnostics))
  return {
    registered,
    configIdentity: hash.digest('hex'),
    /** Changes with the exported documents instead of the inputs of `refreshable` sources. */
    documentIdentity: documentHash.digest('hex'),
    /** Sources that may show their previous document while a current one is exported. */
    refreshable,
    watchedFiles: [...watchedFiles],
    optionDiagnostics,
    inputSnapshots,
  }
}
