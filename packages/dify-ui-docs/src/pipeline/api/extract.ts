import type { DocEntry, GenerateOptions } from 'fumadocs-typescript'
import type { Node } from 'typescript/ast'
import type { Checker, Type } from 'typescript/sync'
import type { ApiAttribute, ApiPart, ApiProp, ApiPropCombination } from '../../data/api-reference'
import type { BaseUiConstant, BaseUiPart } from './base-ui'
import type { DifyOwnedAttribute } from './dify-attributes'
import fs from 'node:fs'
import path from 'node:path'
import { createGenerator } from 'fumadocs-typescript'
import { SymbolFlags, TypeFlags, TypeFormatFlags } from 'typescript/sync'
import { parseRichText } from '../rich-text'
import {
  baseUiPartLabel,
  baseUiPartUrl,
  readBaseUiCssVariables,
  readBaseUiDataAttributes,
  readBaseUiDescription,
  resolveBaseUiPart,
} from './base-ui'
import { checkDifyAttributeCoverage, difyOwnedAttributesFor } from './dify-attributes'
import { componentParts, difyUiSourceRoot, difyUiTsconfig, resolveDifyUiModule } from './dify-ui'
import { readDeclarationComment } from './jsdoc'

type PropOrigin = 'dify' | 'base-ui' | 'native'

type TypeContext = {
  checker: Checker
  location: Node
}

type PartAnalysis = {
  baseUiParts: BaseUiPart[]
  combinations: ApiPropCombination[]
}

const difyUiSourceKey = `${difyUiSourceRoot.toLowerCase()}/`

const formatFlags =
  TypeFormatFlags.NoTruncation | TypeFormatFlags.UseAliasDefinedOutsideCurrentScope

let generator: ReturnType<typeof createGenerator> | undefined

function getGenerator() {
  generator ??= createGenerator({ tsconfigPath: difyUiTsconfig })
  return generator
}

function propOrigin(declarationPaths: readonly string[]): PropOrigin {
  if (declarationPaths.some((declarationPath) => declarationPath.startsWith(difyUiSourceKey)))
    return 'dify'
  if (declarationPaths.some((declarationPath) => declarationPath.includes('/@base-ui/react/')))
    return 'base-ui'
  return 'native'
}

function isLiteralMember(type: Type) {
  return (
    type.isLiteralType() ||
    (type.flags & (TypeFlags.BooleanLiteral | TypeFlags.Undefined | TypeFlags.Null)) !== 0
  )
}

function formatMember(type: Type, context: TypeContext) {
  if (type.isStringLiteralType()) return `'${type.value}'`
  return context.checker.typeToString(type, context.location, formatFlags)
}

function formatType(type: Type, context: TypeContext, optional: boolean): string {
  if (!type.isUnionType()) return formatMember(type, context)
  const members = (type.getTypes() ?? []).filter(
    (member) => !optional || (member.flags & TypeFlags.Undefined) === 0,
  )
  if (!members.every(isLiteralMember)) {
    const formatted = formatMember(type, context)
    return optional ? formatted.replace(/ \| undefined$/, '') : formatted
  }
  const formatted = members.map((member) => formatMember(member, context))
  const hasBoolean = formatted.includes('true') && formatted.includes('false')
  const output: string[] = []
  for (const member of formatted) {
    const value = hasBoolean && (member === 'true' || member === 'false') ? 'boolean' : member
    if (!output.includes(value)) output.push(value)
  }
  return output.join(' | ')
}

function traceBaseUiParts(type: Type) {
  const parts = new Map<string, BaseUiPart>()
  const visited = new Set<number>()
  function visit(current: Type, depth: number) {
    if (depth > 4 || visited.has(current.id)) return
    visited.add(current.id)
    for (const symbol of [current.getAliasSymbol(), current.getSymbol()]) {
      for (const declaration of symbol?.declarations ?? []) {
        const part = resolveBaseUiPart(declaration.path)
        if (part) {
          parts.set(part.name, part)
          return
        }
      }
    }
    if (current.isUnionType() || current.isIntersectionType())
      for (const member of current.getTypes() ?? []) visit(member, depth + 1)
    for (const argument of current.getAliasTypeArguments()) visit(argument, depth + 1)
  }
  visit(type, 0)
  return Array.from(parts.values())
}

function unionCombinations(type: Type, context: TypeContext): ApiPropCombination[] {
  if (!type.isUnionType()) return []
  const branches = (type.getTypes() ?? []).map((branch) =>
    context.checker.getPropertiesOfType(branch).map((property) => {
      const optional = (property.flags & SymbolFlags.Optional) !== 0
      const propertyType = context.checker.getTypeOfSymbolAtLocation(property, context.location)
      return {
        name: property.name,
        required: !optional,
        type: formatType(propertyType, context, optional),
      }
    }),
  )
  const signature = (prop: { name: string; required: boolean; type: string }) =>
    `${prop.name}:${prop.required}:${prop.type}`
  const differing = new Set<string>()
  for (const branch of branches) {
    for (const prop of branch) {
      if (
        !branches.every((other) =>
          other.some((candidate) => signature(candidate) === signature(prop)),
        )
      )
        differing.add(prop.name)
    }
  }
  if (differing.size === 0) return []
  return branches.map((branch) => ({
    props: branch
      .filter((prop) => differing.has(prop.name))
      .map((prop) => ({
        ...prop,
        default: null,
        description: [],
        deprecated: false,
      })),
  }))
}

function toApiProp(entry: DocEntry, type: string): ApiProp {
  const defaultTag = entry.tags.find((tag) => tag.name === 'default')
  return {
    name: entry.name,
    type,
    default: defaultTag?.text.trim() || null,
    description: parseRichText(entry.description),
    required: entry.required,
    deprecated: entry.deprecated,
  }
}

function toAttribute(constant: BaseUiConstant | DifyOwnedAttribute): ApiAttribute {
  return {
    name: 'value' in constant ? constant.value : constant.name,
    type: constant.type,
    description: parseRichText(constant.description),
  }
}

function dedupeAttributes(attributes: ApiAttribute[]) {
  const seen = new Set<string>()
  return attributes.filter((attribute) => {
    if (seen.has(attribute.name)) return false
    seen.add(attribute.name)
    return true
  })
}

async function readNativeEventNames() {
  const [doc] = await getGenerator().generateDocumentation(
    {
      path: path.join(difyUiSourceRoot, 'docs-native-events.ts'),
      content:
        "import type * as React from 'react'\nexport type NativeEvents = React.DOMAttributes<HTMLElement>\n",
    },
    'NativeEvents',
  )
  return new Set(doc?.entries.map((entry) => entry.name).filter((name) => /^on[A-Z]/.test(name)))
}

async function extractPart(
  module: string,
  file: string,
  source: string,
  part: string,
  nativeEvents: ReadonlySet<string>,
): Promise<ApiPart> {
  const difyProps: ApiProp[] = []
  const inheritedProps: string[] = []
  const propBaseUiParts: BaseUiPart[] = []
  let analysis: PartAnalysis | undefined
  const options: GenerateOptions = {
    transform(entry, propertyType, propertySymbol) {
      const context = { checker: this.checker, location: this.declaration }
      analysis ??= {
        baseUiParts: traceBaseUiParts(this.type),
        combinations: unionCombinations(this.type, context),
      }
      const declarationPaths = propertySymbol.declarations.map((declaration) => declaration.path)
      switch (propOrigin(declarationPaths)) {
        case 'dify':
          difyProps.push(toApiProp(entry, formatType(propertyType, context, !entry.required)))
          break
        case 'base-ui':
          if (nativeEvents.has(entry.name)) break
          inheritedProps.push(entry.name)
          for (const declarationPath of declarationPaths) {
            const declaredPart = resolveBaseUiPart(declarationPath)
            if (declaredPart) propBaseUiParts.push(declaredPart)
          }
          break
        case 'native':
          break
      }
    },
  }
  const [propsDoc] = await getGenerator().generateDocumentation(
    { path: file },
    `${part}Props`,
    options,
  )
  if (!propsDoc) throw new Error(`${module}: ${part}Props is not exported`)
  const baseUiParts = analysis?.baseUiParts.length
    ? analysis.baseUiParts
    : propBaseUiParts.slice(0, 1)
  const [primary] = baseUiParts
  const description =
    readDeclarationComment(source, `(?:function|const) ${part}`) ||
    (primary ? readBaseUiDescription(primary) : '')
  const difyOwned = difyOwnedAttributesFor(module, part)
  return {
    name: part,
    description: parseRichText(description),
    props: difyProps,
    combinations: analysis?.combinations ?? [],
    inherited:
      primary && inheritedProps.length > 0
        ? { part: baseUiPartLabel(primary), url: baseUiPartUrl(primary), props: inheritedProps }
        : null,
    dataAttributes: dedupeAttributes([
      ...(difyOwned.dataAttributes ?? []).map(toAttribute),
      ...(primary ? readBaseUiDataAttributes(primary).map(toAttribute) : []),
    ]),
    cssVariables: dedupeAttributes([
      ...(difyOwned.cssVariables ?? []).map(toAttribute),
      ...baseUiParts.flatMap((baseUiPart) => readBaseUiCssVariables(baseUiPart).map(toAttribute)),
    ]),
  }
}

async function extractModule(module: string) {
  const file = resolveDifyUiModule(module)
  const source = fs.readFileSync(file, 'utf8')
  const partNames = componentParts(source)
  const nativeEvents = await readNativeEventNames()
  const parts: ApiPart[] = []
  for (const part of partNames)
    parts.push(await extractPart(module, file, source, part, nativeEvents))
  const problems = checkDifyAttributeCoverage({
    module,
    source,
    parts: partNames,
    inherited: new Set(
      parts.flatMap((part) =>
        [...part.dataAttributes, ...part.cssVariables].map((item) => item.name),
      ),
    ),
  })
  if (problems.length > 0) throw new Error(problems.join('\n'))
  return parts
}

const cache = new Map<string, Promise<ApiPart[]>>()

function extractApiReference(module: string) {
  let parts = cache.get(module)
  if (!parts) {
    parts = extractModule(module)
    cache.set(module, parts)
  }
  return parts
}

export { extractApiReference }
