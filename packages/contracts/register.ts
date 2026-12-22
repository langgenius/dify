import type { ContractModule } from './load.ts'
import { registerHooks, stripTypeScriptTypes } from 'node:module'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { contractsRoot, contractSource, parseContractSpecifier, siblingModule } from './load.ts'

const base = pathToFileURL(join(contractsRoot, 'virtual/')).href

const moduleUrl = ({ surface, module }: ContractModule) => `${base}${surface}/${module}.ts`

function parseUrl(url: string): ContractModule | undefined {
  if (!url.startsWith(base)) return undefined
  const [surface, ...module] = url.slice(base.length).replace(/\.ts$/, '').split('/')
  return { surface: surface as ContractModule['surface'], module: module.join('/') }
}

// Node loads the same rendered modules as Vite: `node --import @dify/contracts/register app.ts`.
registerHooks({
  resolve(specifier, context, nextResolve) {
    const requested = parseContractSpecifier(specifier)
    if (requested) return { shortCircuit: true, url: moduleUrl(requested) }
    const parent =
      specifier.startsWith('./') && context.parentURL ? parseUrl(context.parentURL) : undefined
    if (parent) return { shortCircuit: true, url: moduleUrl(siblingModule(parent, specifier)) }
    return nextResolve(specifier, context)
  },
  load(url, context, nextLoad) {
    const requested = parseUrl(url)
    if (!requested) return nextLoad(url, context)
    return {
      format: 'module',
      shortCircuit: true,
      source: stripTypeScriptTypes(contractSource(requested)),
    }
  },
})
