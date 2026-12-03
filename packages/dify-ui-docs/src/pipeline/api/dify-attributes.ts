import type * as AvatarModule from '@langgenius/dify-ui/avatar'

type DifyOwnedAttribute = {
  name: string
  type: string | null
  description: string
}

type DifyOwnedPartAttributes = {
  dataAttributes?: readonly DifyOwnedAttribute[]
  cssVariables?: readonly DifyOwnedAttribute[]
}

type ModuleAttributes<Module> = Partial<Record<keyof Module, DifyOwnedPartAttributes>>

type DifyOwnedAttributes = {
  avatar?: ModuleAttributes<typeof AvatarModule>
}

const difyOwnedAttributes = {
  avatar: {
    Avatar: {
      cssVariables: [
        {
          name: '--avatar-size',
          type: 'length',
          description:
            'The avatar diameter. The `size` prop sets it; override it for a size outside the scale.',
        },
        {
          name: '--avatar-font-size',
          type: 'length',
          description: 'The font size of the fallback initials, set together with `--avatar-size`.',
        },
      ],
    },
  },
} as const satisfies DifyOwnedAttributes

const registry: ReadonlyMap<string, Readonly<Record<string, DifyOwnedPartAttributes>>> = new Map(
  Object.entries(difyOwnedAttributes),
)

function difyOwnedAttributesFor(module: string, part: string): DifyOwnedPartAttributes {
  return registry.get(module)?.[part] ?? {}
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

function checkDifyAttributeCoverage(options: {
  module: string
  source: string
  parts: readonly string[]
  inherited: ReadonlySet<string>
}) {
  const problems: string[] = []
  const registered = new Set<string>()
  for (const [part, attributes] of Object.entries(registry.get(options.module) ?? {})) {
    if (!options.parts.includes(part))
      problems.push(`${options.module}: ${part} is registered but is not a documented part`)
    for (const attribute of [
      ...(attributes.dataAttributes ?? []),
      ...(attributes.cssVariables ?? []),
    ]) {
      registered.add(attribute.name)
      if (!options.source.includes(attribute.name))
        problems.push(
          `${options.module}: ${attribute.name} is registered but ${part} no longer defines it`,
        )
    }
  }
  for (const name of definedAttributes(options.source)) {
    if (name.startsWith('data-dify-') || registered.has(name) || options.inherited.has(name))
      continue
    problems.push(
      `${options.module}: ${name} is defined in source but not documented; register it in src/pipeline/api/dify-attributes.ts or rename it to data-dify-*`,
    )
  }
  return problems
}

export { checkDifyAttributeCoverage, difyOwnedAttributesFor }

export type { DifyOwnedAttribute }
