import type { DocEntry, GenerateOptions, Project } from 'fumadocs-typescript'
import type { Node, ParameterDeclaration } from 'typescript/ast'
import type {
  Checker,
  Signature,
  Project as TsProject,
  Symbol as TsSymbol,
  Type,
} from 'typescript/sync'
import type {
  ApiAttribute,
  ApiFunction,
  ApiPart,
  ApiProp,
  ApiPropCombination,
  ApiReference,
  ApiReturn,
} from '../../data/api-reference'
import type { BaseUiConstant, BaseUiPart } from './base-ui'
import type { DifyOwnedAttribute, ModuleAttributes } from './dify-attributes'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import {
  createFileSystemGeneratorCache,
  createGenerator,
  createProject,
  generateHash,
} from 'fumadocs-typescript'
import { ModifierFlags, SyntaxKind } from 'typescript/ast'
import { SignatureKind, SymbolFlags, TypeFlags, TypeFormatFlags } from 'typescript/sync'
import { parseRichText } from '../rich-text'
import {
  baseUiPartLabel,
  baseUiPartUrl,
  readBaseUiCssVariables,
  readBaseUiDataAttributes,
  readBaseUiDescription,
  resolveBaseUiPart,
} from './base-ui'
import { checkDifyAttributeCoverage } from './dify-attributes'
import {
  componentParts,
  difyUiPaths,
  publicExportNames,
  readExportManifest,
  readModuleGraph,
  resolveDifyUiModule,
} from './dify-ui'
import { cleanDocumentation } from './jsdoc'

type PropOrigin = 'dify' | 'base-ui' | 'native'

type TypeContext = {
  checker: Checker
  location: Node
}

type PartAnalysis = {
  baseUiParts: BaseUiPart[]
  combinations: ApiPropCombination[]
  stateAttributes: StateAttribute[]
}

type StateAttribute = ApiAttribute & {
  documented: boolean
}

type PartSource = {
  description: string
}

type ModuleSymbols = {
  parts: ReadonlyMap<string, PartSource>
  functions: ApiFunction[]
}

type ApiInspection = ApiReference & {
  problems: string[]
  dependencies: string[]
}

type ModuleFile = ReturnType<typeof readModuleGraph>[number]

const formatFlags =
  TypeFormatFlags.NoTruncation | TypeFormatFlags.UseAliasDefinedOutsideCurrentScope

const signatureWrapLength = 72

let projectState:
  | {
      project: Promise<Project>
      nativeEvents: Promise<ReadonlySet<string>> | undefined
    }
  | undefined
let activeRuns = 0
let idleTimer: ReturnType<typeof setTimeout> | undefined

function acquireProject() {
  clearTimeout(idleTimer)
  activeRuns += 1
  if (!projectState) {
    const state = {
      project: createProject({ tsconfigPath: difyUiPaths().tsconfig }),
      nativeEvents: undefined,
    }
    state.project.catch(() => {
      if (projectState === state) projectState = undefined
    })
    projectState = state
  }
  return projectState
}

function releaseProject() {
  activeRuns -= 1
  if (activeRuns > 0) return
  idleTimer = setTimeout(() => {
    const state = projectState
    projectState = undefined
    void state?.project.then((project) => project.close())
  }, 1000)
  idleTimer.unref?.()
}

function propOrigin(declarationPaths: readonly string[]): PropOrigin {
  const difyUiSourceKey = `${difyUiPaths().source.toLowerCase()}/`
  if (declarationPaths.some((declarationPath) => declarationPath.startsWith(difyUiSourceKey)))
    return 'dify'
  if (declarationPaths.some((declarationPath) => declarationPath.includes('/@base-ui/react/')))
    return 'base-ui'
  return 'native'
}

function isPrivateDifyAlias(type: Type) {
  const alias = type.getAliasSymbol()
  if (!alias) return false
  return (
    propOrigin(alias.declarations.map((declaration) => declaration.path)) === 'dify' &&
    !publicExportNames().has(alias.name)
  )
}

function isLiteralMember(type: Type) {
  return (
    type.isLiteralType() ||
    (type.flags & (TypeFlags.BooleanLiteral | TypeFlags.Undefined | TypeFlags.Null)) !== 0
  )
}

function printType(type: Type, context: TypeContext) {
  const flags = isPrivateDifyAlias(type) ? formatFlags | TypeFormatFlags.InTypeAlias : formatFlags
  return context.checker.typeToString(type, context.location, flags)
}

function formatMember(type: Type, context: TypeContext) {
  if (type.isStringLiteralType()) return `'${type.value}'`
  return printType(type, context)
}

function isFunctionTypeText(text: string) {
  return /^(?:<[^>]*>)?\(.*\) => /s.test(text)
}

function joinUnion(members: string[]) {
  const hasBoolean = members.includes('true') && members.includes('false')
  const output: string[] = []
  for (const member of members) {
    const value = hasBoolean && (member === 'true' || member === 'false') ? 'boolean' : member
    if (!output.includes(value)) output.push(value)
  }
  if (output.length === 1) return output[0] ?? ''
  return output.map((member) => (isFunctionTypeText(member) ? `(${member})` : member)).join(' | ')
}

function formatType(type: Type, context: TypeContext, optional: boolean): string {
  if (!type.isUnionType()) return formatMember(type, context)
  const stripUndefined = (text: string) => (optional ? text.replace(/ \| undefined$/, '') : text)
  const members = (type.getTypes() ?? []).filter(
    (member) => !optional || (member.flags & TypeFlags.Undefined) === 0,
  )
  const formatted = members.map((member) => formatMember(member, context))
  if (members.every(isLiteralMember)) return joinUnion(formatted)
  if (isPrivateDifyAlias(type)) return stripUndefined(printType(type, context))
  const joined = joinUnion(formatted)
  const hasDuplicates = new Set(formatted).size < formatted.length
  const hasPrivateAlias = members.some(isPrivateDifyAlias)
  if (hasDuplicates || hasPrivateAlias) return joined
  return stripUndefined(printType(type, context))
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
  const seen = new Set<string>()
  return branches.flatMap((branch) => {
    const props = branch.filter((prop) => differing.has(prop.name))
    const key = props.map(signature).join(';')
    if (seen.has(key)) return []
    seen.add(key)
    return [
      {
        props: props.map((prop) => ({
          ...prop,
          default: null,
          description: [],
          deprecated: false,
        })),
      },
    ]
  })
}

function readStateType(type: Type, checker: Checker) {
  for (const member of type.isUnionType() ? (type.getTypes() ?? []) : [type]) {
    const [signature] = checker.getSignaturesOfType(member, SignatureKind.Call)
    if (signature && signature.getParameters().length > 0)
      return checker.getParameterType(signature, 0)
  }
  return null
}

function isBooleanState(type: Type) {
  const members = type.isUnionType() ? (type.getTypes() ?? []) : [type]
  return members.every(
    (member) => (member.flags & (TypeFlags.BooleanLike | TypeFlags.Undefined)) !== 0,
  )
}

function isPrimitiveState(type: Type) {
  const members = type.isUnionType() ? (type.getTypes() ?? []) : [type]
  return members.every(
    (member) =>
      (member.flags &
        (TypeFlags.StringLike | TypeFlags.NumberLike | TypeFlags.Undefined | TypeFlags.Null)) !==
      0,
  )
}

function stateDescription(documentation: string, boolean: boolean) {
  const text = cleanDocumentation(documentation)
  if (!boolean) return text
  return text.replace(/^Whether (.)/, (_, letter: string) => `Present when ${letter}`)
}

function readStateAttributes(state: Type, context: TypeContext): StateAttribute[] {
  return context.checker.getPropertiesOfType(state).flatMap((property): StateAttribute[] => {
    const type = context.checker.getTypeOfSymbolAtLocation(property, context.location)
    const boolean = isBooleanState(type)
    if (!boolean && !isPrimitiveState(type)) return []
    const description = stateDescription(
      context.checker.getDocumentationCommentOfSymbol(property),
      boolean,
    )
    return [
      {
        name: `data-${property.name.toLowerCase()}`,
        type: boolean ? null : formatType(type, context, true),
        description: parseRichText(description),
        documented: description !== '',
      },
    ]
  })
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

function dedupeAttributes(attributes: ApiAttribute[], hidden: ReadonlySet<string>) {
  const seen = new Set<string>()
  return attributes.filter((attribute) => {
    if (seen.has(attribute.name) || hidden.has(attribute.name)) return false
    seen.add(attribute.name)
    return true
  })
}

function readNativeEventNames(generator: ReturnType<typeof createGenerator>) {
  return generator
    .generateDocumentation(
      {
        path: path.join(difyUiPaths().source, 'docs-native-events.ts'),
        content:
          "import type * as React from 'react'\nexport type NativeEvents = React.DOMAttributes<HTMLElement>\n",
      },
      'NativeEvents',
    )
    .then(
      ([doc]) =>
        new Set(doc?.entries.map((entry) => entry.name).filter((name) => /^on[A-Z]/.test(name))),
    )
}

function isParameter(node: Node | undefined): node is ParameterDeclaration {
  return node?.kind === SyntaxKind.Parameter
}

function isHiddenMember(member: TsSymbol, checker: Checker, declaration: Node | undefined) {
  if (member.name.startsWith('__')) return true
  if (checker.getJsDocTagsOfSymbol(member).some((tag) => tag.name === 'internal')) return true
  if (!declaration || !('modifierFlags' in declaration)) return false
  const flags = declaration.modifierFlags
  return (
    typeof flags === 'number' && (flags & (ModifierFlags.Private | ModifierFlags.Protected)) !== 0
  )
}

function tagText(checker: Checker, symbol: TsSymbol, name: string) {
  return checker
    .getJsDocTagsOfSymbol(symbol)
    .filter((tag) => tag.name === name)
    .map((tag) => tag.text ?? '')
}

function formatSignature(
  name: string,
  typeParameters: string[],
  parameters: ApiProp[],
  returnType: string,
) {
  const generics = typeParameters.length > 0 ? `<${typeParameters.join(', ')}>` : ''
  const params = parameters.map(
    (parameter) => `${parameter.name}${parameter.required ? '' : '?'}: ${parameter.type}`,
  )
  const inline = `${name}${generics}(${params.join(', ')}): ${returnType}`
  if (inline.length <= signatureWrapLength || params.length === 0) return inline
  return `${name}${generics}(\n${params.map((param) => `  ${param},\n`).join('')}): ${returnType}`
}

function readParameters(
  signature: Signature,
  functionSymbol: TsSymbol,
  context: TypeContext,
  project: TsProject,
): ApiProp[] {
  const paramTags = new Map(
    tagText(context.checker, functionSymbol, 'param').map((text) => {
      const name = /^\S+/.exec(text)?.[0] ?? ''
      const description = name
        ? text.slice(name.length).trimStart().replace(/^-/, '').trimStart()
        : ''
      return [name, description]
    }),
  )
  return signature.getParameters().map((parameter) => {
    const declaration = parameter.valueDeclaration?.resolve(project)
    const rest = isParameter(declaration) && declaration.dotDotDotToken !== undefined
    const optional =
      !rest &&
      isParameter(declaration) &&
      (declaration.questionToken !== undefined || declaration.initializer !== undefined)
    const type = context.checker.getTypeOfSymbol(parameter)
    const description =
      context.checker.getDocumentationCommentOfSymbol(parameter) ||
      paramTags.get(parameter.name) ||
      ''
    return {
      name: rest ? `...${parameter.name}` : parameter.name,
      type: formatType(type, context, optional),
      default: null,
      description: parseRichText(cleanDocumentation(description)),
      required: !optional,
      deprecated: false,
    }
  })
}

function readReturn(
  signature: Signature,
  functionSymbol: TsSymbol,
  context: TypeContext,
  project: TsProject,
): ApiReturn | null {
  const { checker } = context
  const type = signature.getReturnType()
  const description = [
    ...tagText(checker, functionSymbol, 'returns'),
    ...tagText(checker, functionSymbol, 'return'),
  ].join('\n')
  if ((type.flags & TypeFlags.Void) !== 0 && !description) return null
  const isLibraryObject =
    (type.flags & TypeFlags.Object) !== 0 &&
    !checker.isArrayLikeType(type) &&
    propOrigin(
      [type.getAliasSymbol(), type.getSymbol()].flatMap(
        (symbol) => symbol?.declarations.map((declaration) => declaration.path) ?? [],
      ),
    ) !== 'native'
  const members = isLibraryObject
    ? checker.getPropertiesOfType(type).flatMap((member): ApiProp[] => {
        const memberDeclaration = member.valueDeclaration?.resolve(project)
        const documentation = cleanDocumentation(checker.getDocumentationCommentOfSymbol(member))
        if (!documentation || isHiddenMember(member, checker, memberDeclaration)) return []
        const optional = (member.flags & SymbolFlags.Optional) !== 0
        return [
          {
            name: member.name,
            type: formatType(
              checker.getTypeOfSymbolAtLocation(member, context.location),
              context,
              optional,
            ),
            default: null,
            description: parseRichText(documentation),
            required: !optional,
            deprecated: checker
              .getJsDocTagsOfSymbol(member)
              .some((tag) => tag.name === 'deprecated'),
          },
        ]
      })
    : []
  const callSignatures = isLibraryObject
    ? checker.getSignaturesOfType(type, SignatureKind.Call).map((call) => {
        const parameters = readParameters(call, functionSymbol, context, project)
        return `(${parameters
          .map(
            (parameter) => `${parameter.name}${parameter.required ? '' : '?'}: ${parameter.type}`,
          )
          .join(', ')}) => ${formatType(call.getReturnType(), context, false)}`
      })
    : []
  return {
    type: formatType(type, context, false),
    description: parseRichText(cleanDocumentation(description)),
    callSignatures,
    members,
  }
}

function readModuleSymbols(
  project: Project,
  file: string,
  source: string,
  partNames: readonly string[],
) {
  const loaded = project.getSourceFile(file, source)
  if (!loaded) throw new Error(`Failed to load ${file} into the TypeScript project`)
  const { checker } = loaded.project
  const moduleSymbol = checker.getSymbolAtLocation(loaded.sourceFile)
  const parts = new Map<string, PartSource>()
  const functions: ApiFunction[] = []
  for (const exported of moduleSymbol ? checker.getExportsOfModule(moduleSymbol) : []) {
    const symbol =
      (exported.flags & SymbolFlags.Alias) !== 0 ? checker.getAliasedSymbol(exported) : exported
    if ((symbol.flags & SymbolFlags.Value) === 0) continue
    const declaration = symbol.valueDeclaration?.resolve(loaded.project)
    const documentation = cleanDocumentation(checker.getDocumentationCommentOfSymbol(symbol))
    const type = checker.getTypeOfSymbol(symbol)
    const target = type.getSymbol()
    if (partNames.includes(exported.name)) {
      const isDifyTarget =
        target &&
        propOrigin(target.declarations.map((targetDeclaration) => targetDeclaration.path)) ===
          'dify'
      parts.set(exported.name, {
        description:
          documentation ||
          (isDifyTarget ? cleanDocumentation(checker.getDocumentationCommentOfSymbol(target)) : ''),
      })
      continue
    }
    const signatures = checker.getSignaturesOfType(type, SignatureKind.Call)
    if (signatures.length === 0 || !declaration) continue
    const documented = documentation || !target ? symbol : target
    const context = { checker, location: declaration }
    const overloads = signatures.map((signature) => {
      const parameters = readParameters(signature, documented, context, loaded.project)
      const returns = readReturn(signature, documented, context, loaded.project)
      const generics = signature.getTypeParameters().map((parameter) => {
        const constraint = parameter.getConstraint()
        const defaultType = parameter.getDefault()
        return [
          checker.typeToString(parameter, declaration, formatFlags),
          constraint && ` extends ${formatType(constraint, context, false)}`,
          defaultType && ` = ${formatType(defaultType, context, false)}`,
        ]
          .filter(Boolean)
          .join('')
      })
      return {
        signature: formatSignature(exported.name, generics, parameters, returns?.type ?? 'void'),
        parameters,
        returns,
      }
    })
    const [first] = overloads
    if (!first) continue
    let description =
      documentation || cleanDocumentation(checker.getDocumentationCommentOfSymbol(documented))
    if (exported.name === 'useMergedRefs') {
      description = description
        .replace(/If you need to merge more,[\s\S]*?use `useMergedRefsN` instead\./, '')
        .trim()
    }
    functions.push({
      name: exported.name,
      description: parseRichText(description),
      signature: overloads.map((overload) => overload.signature).join('\n\n'),
      // The signatures express overload-specific requirements; only show shared table entries.
      parameters: first.parameters.filter((parameter) =>
        overloads.every((overload) =>
          overload.parameters.some(
            (candidate) => JSON.stringify(candidate) === JSON.stringify(parameter),
          ),
        ),
      ),
      returns: overloads.every(
        (overload) => JSON.stringify(overload.returns) === JSON.stringify(first.returns),
      )
        ? first.returns
        : null,
    })
  }
  return { parts, functions } satisfies ModuleSymbols
}

type PartOptions = {
  module: string
  file: string
  content: string
  part: string
  source: PartSource | undefined
  nativeEvents: ReadonlySet<string>
  registered: ModuleAttributes
  hiddenProps: ReadonlySet<string>
  problems: string[]
}

async function extractPart(
  generator: ReturnType<typeof createGenerator>,
  options: PartOptions,
): Promise<ApiPart> {
  const { module, file, content, part, source, nativeEvents, registered, hiddenProps } = options
  const difyProps: ApiProp[] = []
  const inheritedProps: ApiProp[] = []
  const propBaseUiParts: BaseUiPart[] = []
  let analysis: PartAnalysis | undefined
  const generateOptions: GenerateOptions = {
    transform(entry, propertyType, propertySymbol) {
      const context = { checker: this.checker, location: this.declaration }
      analysis ??= {
        baseUiParts: traceBaseUiParts(this.type),
        combinations: unionCombinations(this.type, context),
        stateAttributes: [],
      }
      if (entry.name === 'className') {
        const state = readStateType(propertyType, this.checker)
        if (state) analysis.stateAttributes = readStateAttributes(state, context)
      }
      if (hiddenProps.has(entry.name)) return
      const declarationPaths = propertySymbol.declarations.map((declaration) => declaration.path)
      const type = () => formatType(propertyType, context, !entry.required)
      switch (propOrigin(declarationPaths)) {
        case 'dify':
          difyProps.push(toApiProp(entry, type()))
          break
        case 'base-ui':
          if (nativeEvents.has(entry.name)) break
          inheritedProps.push(toApiProp(entry, type()))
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
  const [propsDoc] = await generator.generateDocumentation(
    { path: file, content },
    `${part}Props`,
    generateOptions,
  )
  if (!propsDoc) throw new Error(`${module}: ${part}Props is not exported`)
  const baseUiParts = analysis?.baseUiParts.length
    ? analysis.baseUiParts
    : propBaseUiParts.slice(0, 1)
  const [primary] = baseUiParts
  const description = source?.description || (primary ? readBaseUiDescription(primary) : '')
  const difyOwned = registered[part] ?? {}
  const hiddenAttributes = new Set(difyOwned.internal?.map((attribute) => attribute.name))
  const baseUiDataAttributes = primary ? readBaseUiDataAttributes(primary).map(toAttribute) : []
  const registeredDataAttributes = (difyOwned.dataAttributes ?? []).map(toAttribute)
  const stateAttributes = baseUiDataAttributes.length === 0 ? (analysis?.stateAttributes ?? []) : []
  const registeredNames = new Set(registeredDataAttributes.map((attribute) => attribute.name))
  for (const attribute of stateAttributes) {
    if (
      attribute.documented ||
      registeredNames.has(attribute.name) ||
      hiddenAttributes.has(attribute.name)
    )
      continue
    options.problems.push(
      `${module}: ${part} sets ${attribute.name} from its state without a description; register it in attributes.ts beside the page`,
    )
  }
  return {
    name: part,
    description: parseRichText(description),
    props: primary ? difyProps : [...difyProps, ...inheritedProps],
    combinations: analysis?.combinations ?? [],
    inherited:
      primary && inheritedProps.length > 0
        ? { part: baseUiPartLabel(primary), url: baseUiPartUrl(primary), props: inheritedProps }
        : null,
    dataAttributes: dedupeAttributes(
      [
        ...registeredDataAttributes,
        ...baseUiDataAttributes,
        ...stateAttributes.map(({ documented: _, ...attribute }) => attribute),
      ],
      hiddenAttributes,
    ),
    cssVariables: dedupeAttributes(
      [
        ...(difyOwned.cssVariables ?? []).map(toAttribute),
        ...baseUiParts.flatMap((baseUiPart) => readBaseUiCssVariables(baseUiPart).map(toAttribute)),
      ],
      hiddenAttributes,
    ),
  }
}

async function extractModule(
  module: string,
  file: string,
  ownGraph: ModuleFile[],
  dependencyGraph: ModuleFile[],
  registered: ModuleAttributes,
): Promise<ApiInspection> {
  const source = ownGraph.find((entry) => entry.file === file)?.source ?? ''
  const partNames = componentParts(source)
  const exportedValues = readExportManifest(source).values
  const hiddenProps = new Set(
    exportedValues.some((name) => /^create\w*Handle$/.test(name)) ? [] : ['handle'],
  )
  const state = acquireProject()
  try {
    const project = await state.project
    const generator = createGenerator({ project })
    state.nativeEvents ??= readNativeEventNames(generator)
    const nativeEvents = await state.nativeEvents
    const symbols = readModuleSymbols(project, file, source, partNames)
    const problems: string[] = []
    const parts: ApiPart[] = []
    for (const part of partNames) {
      parts.push(
        await extractPart(generator, {
          module,
          file,
          content: source,
          part,
          source: symbols.parts.get(part),
          nativeEvents,
          registered,
          hiddenProps,
          problems,
        }),
      )
    }
    problems.unshift(
      ...checkDifyAttributeCoverage({
        module,
        sources: ownGraph.map((entry) => entry.source),
        parts: partNames,
        registered,
        inherited: new Set(
          parts.flatMap((part) =>
            [...part.dataAttributes, ...part.cssVariables].map((item) => item.name),
          ),
        ),
      }),
    )
    return {
      parts,
      functions: symbols.functions,
      problems,
      dependencies: dependencyGraph.map((entry) => entry.file),
    }
  } finally {
    releaseProject()
  }
}

const cacheSchemaVersion = 'v6'

const baseUiVersion = (() => {
  const pkgPath = createRequire(import.meta.url).resolve('@base-ui/react/package.json')
  const parsed: unknown = JSON.parse(fs.readFileSync(pkgPath, 'utf8'))
  return typeof parsed === 'object' &&
    parsed !== null &&
    'version' in parsed &&
    typeof parsed.version === 'string'
    ? parsed.version
    : 'unknown'
})()

const apiCache = createFileSystemGeneratorCache(
  path.resolve(import.meta.dirname, '../../../node_modules/.cache/dify-ui-docs/api'),
)

function isApiInspection(value: unknown): value is ApiInspection {
  return (
    typeof value === 'object' &&
    value !== null &&
    'parts' in value &&
    Array.isArray(value.parts) &&
    'functions' in value &&
    Array.isArray(value.functions) &&
    'problems' in value &&
    Array.isArray(value.problems) &&
    'dependencies' in value &&
    Array.isArray(value.dependencies)
  )
}

function apiCacheKey(
  module: string,
  dependencyGraph: readonly ModuleFile[],
  registered: ModuleAttributes = {},
) {
  return `${module}-${generateHash(
    JSON.stringify([cacheSchemaVersion, baseUiVersion, module, dependencyGraph, registered]),
  )}`
}

async function inspectApiReference(
  module: string,
  registered: ModuleAttributes = {},
): Promise<ApiInspection> {
  const file = resolveDifyUiModule(module)
  const ownGraph = readModuleGraph(file)
  const dependencyGraph = readModuleGraph(file, { includePublicEntries: true })
  const hash = apiCacheKey(module, dependencyGraph, registered)
  const cached = await apiCache.read(hash)
  if (isApiInspection(cached)) return cached
  const result = await extractModule(module, file, ownGraph, dependencyGraph, registered)
  await apiCache.write(hash, result)
  return result
}

async function extractApiReference(module: string, registered: ModuleAttributes = {}) {
  return (await inspectApiReference(module, registered)).parts
}

export { apiCacheKey, extractApiReference, inspectApiReference }
