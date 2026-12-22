import { registerHooks, stripTypeScriptTypes } from 'node:module'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { contractSource, parseContractFile, resolveContract } from './load.ts'

const filePath = (url: string | undefined) =>
  url?.startsWith('file:') ? fileURLToPath(url) : undefined

// Node loads the same rendered modules as Vite: `node --import @dify/contracts/register app.ts`.
registerHooks({
  resolve(specifier, context, nextResolve) {
    const file = resolveContract(specifier, filePath(context.parentURL))
    if (!file) return nextResolve(specifier, context)
    return { shortCircuit: true, url: pathToFileURL(file).href }
  },
  load(url, context, nextLoad) {
    const requested = parseContractFile(filePath(url) ?? '')
    if (!requested) return nextLoad(url, context)
    return {
      format: 'module',
      shortCircuit: true,
      source: stripTypeScriptTypes(contractSource(requested)),
    }
  },
})
