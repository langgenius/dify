import { Buffer } from 'node:buffer'
import { execFileSync } from 'node:child_process'
import { utimes } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { record } from '../document.js'
import { readFrames } from './framing.js'
import { mapperTransform } from './mapper-cache.js'
import {
  backgroundRefresh,
  isSource,
  isTypeSource,
  resolveDocument,
  sourceProject,
} from './source.js'

// TS 7.1 content mapper JSON-RPC, framed with byte-counted Content-Length.
const projects = new Map<string, ReturnType<typeof sourceProject> & { forcesModules: boolean }>()
let initialized = false
const transform = mapperTransform()
const bundledDirectory = fileURLToPath(new URL('../../contracts', import.meta.url))

/**
 * An editor asks again after a refresh, but a command-line check reports only once and needs current
 * documents. The protocol does not tell them apart, so an unknown parent counts as the latter.
 */
function startedByEditor() {
  try {
    const parent = execFileSync('ps', ['-o', 'command=', '-p', String(process.ppid)], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    })
    return /\s--lsp(?:\s|$)/.test(parent)
  } catch {
    return false
  }
}
const editor = startedByEditor()

const refreshLater = backgroundRefresh({
  // TypeScript opens a project again when a watched file changes. The new time announces the
  // document without changing the descriptor.
  onChange: (file) => utimes(file, new Date(), new Date()),
  onError: (error) => process.stderr.write(`Kept the previous API document: ${String(error)}\n`),
})

/** TypeScript sends `moduleDetection` and `module` as enum values. */
function forcesModules(value: unknown) {
  const { moduleDetection, module } = record(value ?? {})
  const force = 3
  // `node16` to `nodenext` default to `force`.
  return moduleDetection === undefined
    ? typeof module === 'number' && module >= 100 && module <= 199
    : moduleDetection === force
}

/** Global `declare module` blocks would turn into augmentations and fail one by one. */
function assertDeclarations(content: string) {
  if (/^\s*declare module ['"]/.test(String(record(JSON.parse(content)).typescript)))
    throw new Error('Set "moduleDetection": "auto" in compilerOptions to use these declarations')
}

async function dispatch(method: string, params: Record<string, unknown>): Promise<string> {
  switch (method) {
    case 'initialize':
      if (!Array.isArray(params.positionEncodings) || !params.positionEncodings.includes('utf-16'))
        throw new Error('This mapper requires UTF-16 position support')
      initialized = true
      return JSON.stringify({ positionEncoding: 'utf-16', diagnosticSource: 'openapi' })
    case 'openProject': {
      if (!initialized || typeof params.projectHandle !== 'string')
        throw new Error('Initialize the mapper and supply a projectHandle first')
      const project = sourceProject(params.configFileName, params.options, bundledDirectory)
      projects.set(params.projectHandle, {
        ...project,
        forcesModules: forcesModules(params.compilerOptions),
      })
      if (editor) for (const file of project.refreshable) void refreshLater(file)
      return JSON.stringify({
        configIdentity: editor ? project.documentIdentity : project.configIdentity,
        watchedFiles: project.watchedFiles,
        optionDiagnostics: project.optionDiagnostics,
      })
    }
    case 'closeProject':
      projects.delete(String(params.projectHandle))
      return 'null'
    case 'transform': {
      if (!projects.has(String(params.projectHandle))) throw new Error('Unknown projectHandle')
      if (typeof params.content !== 'string' || typeof params.fileName !== 'string')
        throw new TypeError('Expected content and fileName strings')
      try {
        if (
          isSource(params.fileName) &&
          !projects.get(String(params.projectHandle))?.registered.has(params.fileName)
        )
          throw new Error(
            `Register ${params.fileName} in contentMappers options.sources to track its backend inputs`,
          )
        const { content, outdated } = resolveDocument(
          params.content,
          params.fileName,
          editor && projects.get(String(params.projectHandle))!.refreshable.has(params.fileName),
          // TypeScript opens the project again after a watched input changes.
          projects.get(String(params.projectHandle))?.inputSnapshots,
        )
        if (outdated) void refreshLater(params.fileName)
        if (
          projects.get(String(params.projectHandle))?.forcesModules &&
          isTypeSource(params.fileName)
        )
          assertDeclarations(content)
        return await transform(content, params.fileName)
      } catch (error) {
        return JSON.stringify({
          text: 'export {};',
          extension: '.ts',
          mappings: [],
          diagnostics: [
            {
              messageText: error instanceof Error ? error.message : String(error),
              start: 0,
              length: 0,
              code: 1002,
            },
          ],
        })
      }
    }
    default:
      throw new Error(`Unknown method: ${method}`)
  }
}

function respond(response: string) {
  const payload = Buffer.from(response)
  process.stdout.write(`Content-Length: ${payload.length}\r\n\r\n`)
  process.stdout.write(payload)
}

async function main() {
  for await (const payload of readFrames(process.stdin)) {
    let id: string | number | null = null
    try {
      const request = record(JSON.parse(payload.toString('utf8')))
      if (
        request.jsonrpc !== '2.0' ||
        typeof request.method !== 'string' ||
        !['string', 'number'].includes(typeof request.id)
      )
        throw new Error('Invalid JSON-RPC request')
      id = request.id as string | number
      const result = await dispatch(request.method, record(request.params))
      respond(`{"jsonrpc":"2.0","id":${JSON.stringify(id)},"result":${result}}`)
    } catch (error) {
      respond(
        JSON.stringify({ jsonrpc: '2.0', id, error: { code: -32603, message: String(error) } }),
      )
    }
  }
}

main().catch((error) => {
  process.stderr.write(`${String(error)}\n`)
  process.exitCode = 1
})
