import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { z } from 'zod'

const attributeSchema = z.strictObject({
  name: z.string().regex(/^(?:data-|--)[a-z][\w-]*$/),
  type: z.string().nullable(),
  description: z.string().min(1),
})

const internalAttributeSchema = z.strictObject({
  name: attributeSchema.shape.name,
  reason: z.string().min(1),
})

const partAttributesSchema = z.strictObject({
  dataAttributes: z.array(attributeSchema).readonly().optional(),
  cssVariables: z.array(attributeSchema).readonly().optional(),
  internal: z.array(internalAttributeSchema).readonly().optional(),
})

const moduleAttributesSchema = z.record(z.string(), partAttributesSchema)

type DifyOwnedAttribute = z.infer<typeof attributeSchema>

type DifyOwnedPartAttributes = z.infer<typeof partAttributesSchema>

type ModuleAttributes = Readonly<Record<string, DifyOwnedPartAttributes>>

/**
 * The shape of `attributes.ts` beside a component page: Dify-owned data attributes and CSS
 * variables keyed by the parts of the module the page documents. `internal` lists definitions
 * that consumers do not use, each with the reason, so the coverage check accepts them.
 */
type DifyOwnedAttributes<Module> = Partial<Record<keyof Module & string, DifyOwnedPartAttributes>>

const attributesFileName = 'attributes.ts'

function parseModuleAttributes(value: unknown, file: string): ModuleAttributes {
  const parsed = moduleAttributesSchema.safeParse(value)
  if (!parsed.success)
    throw new Error(`${file} must export \`attributes\`: ${z.prettifyError(parsed.error)}`)
  return parsed.data
}

async function loadModuleAttributes(pageDirectory: string) {
  const file = path.join(pageDirectory, attributesFileName)
  if (!fs.existsSync(file)) return { file: null, attributes: {} }
  const { mtimeMs } = fs.statSync(file)
  const version = String(mtimeMs).replace('.', '-')
  const module: unknown = await import(
    /* @vite-ignore */ `${pathToFileURL(file).href}?t=${version}`
  )
  const attributes =
    typeof module === 'object' && module !== null && 'attributes' in module
      ? module.attributes
      : undefined
  return { file, attributes: parseModuleAttributes(attributes, file) }
}

const definitionPatterns = [
  /\b(data-[a-z][\w-]*)=/g,
  /['"](data-[a-z][\w-]*)['"]\s*:/g,
  /\[(--[a-z][\w-]*):/g,
  /['"](--[a-z][\w-]*)['"]\s*:/g,
  /setProperty\(\s*['"](--[a-z][\w-]*)['"]/g,
]

function definedAttributes(source: string) {
  const names = new Set<string>()
  for (const pattern of definitionPatterns)
    for (const match of source.matchAll(pattern)) if (match[1]) names.add(match[1])
  return names
}

function undocumentedHint(name: string) {
  return name.startsWith('--')
    ? 'add it to cssVariables in attributes.ts beside the page, or to internal with a reason if consumers should not read or set it'
    : 'add it to dataAttributes in attributes.ts beside the page, list it under internal with a reason, or rename it to data-dify-*'
}

function checkDifyAttributeCoverage(options: {
  module: string
  sources: readonly string[]
  parts: readonly string[]
  registered: ModuleAttributes
  inherited: ReadonlySet<string>
}) {
  const problems: string[] = []
  const registered = new Set<string>()
  const defined = new Set(options.sources.flatMap((source) => [...definedAttributes(source)]))
  const mentioned = (name: string) => options.sources.some((source) => source.includes(name))
  for (const [part, attributes] of Object.entries(options.registered)) {
    if (!options.parts.includes(part))
      problems.push(`${options.module}: ${part} is registered but is not a documented part`)
    for (const attribute of [
      ...(attributes.dataAttributes ?? []),
      ...(attributes.cssVariables ?? []),
      ...(attributes.internal ?? []),
    ]) {
      registered.add(attribute.name)
      if (!mentioned(attribute.name))
        problems.push(
          `${options.module}: ${attribute.name} is registered but ${part} no longer defines it`,
        )
    }
  }
  for (const name of defined) {
    if (
      name.startsWith('data-dify-') ||
      name.startsWith('--tw-') ||
      registered.has(name) ||
      options.inherited.has(name)
    )
      continue
    problems.push(
      `${options.module}: ${name} is defined in source but not documented; ${undocumentedHint(name)}`,
    )
  }
  return problems
}

export { checkDifyAttributeCoverage, loadModuleAttributes, parseModuleAttributes }

export type { DifyOwnedAttribute, DifyOwnedAttributes, ModuleAttributes }
