import fs from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { commentLines, readDeclarationComment } from './jsdoc'

type BaseUiPart = {
  component: string
  name: string
  directory: string
}

type BaseUiConstant = {
  value: string
  type: string | null
  description: string
}

const baseUiRoot = path.dirname(
  createRequire(import.meta.url).resolve('@base-ui/react/package.json'),
)

const declarationMarker = '/@base-ui/react/'

function pascalCase(kebab: string) {
  return kebab.replace(/(?:^|-)([a-z])/g, (_, letter: string) => letter.toUpperCase())
}

function findEntry(directory: string, lowerCaseName: string) {
  return fs.readdirSync(directory).find((entry) => entry.toLowerCase() === lowerCaseName)
}

function resolveBaseUiPart(declarationPath: string): BaseUiPart | null {
  const markerIndex = declarationPath.toLowerCase().lastIndexOf(declarationMarker)
  if (markerIndex === -1) return null
  const segments = declarationPath
    .slice(markerIndex + declarationMarker.length)
    .toLowerCase()
    .split('/')
  const fileName = segments.pop()
  const componentSegment = segments[0]
  if (!fileName || !componentSegment) return null
  let directory = baseUiRoot
  for (const segment of segments) {
    const entry = findEntry(directory, segment)
    if (!entry) return null
    directory = path.join(directory, entry)
  }
  const declarationFile = findEntry(directory, fileName)
  if (!declarationFile) return null
  const name = declarationFile.replace(/\.d\.m?ts$/, '')
  const component = path.relative(baseUiRoot, directory).split(path.sep)[0] ?? componentSegment
  if (!name.startsWith(pascalCase(component))) return null
  return { component, name, directory }
}

function baseUiPartLabel(part: BaseUiPart) {
  const componentName = pascalCase(part.component)
  const partName = part.name.slice(componentName.length)
  return partName ? `${componentName}.${partName}` : componentName
}

function headingSlug(text: string) {
  return text
    .replace(/\s*\\?\[(?:New|Preview)\]\s*$/, '')
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s_-]/gu, '')
    .replace(/\s/g, '-')
}

type BaseUiDocsPage = {
  url: string
  partSlugs: ReadonlySet<string>
}

const docsPages = new Map<string, BaseUiDocsPage | null>()

function readBaseUiDocsPage(component: string) {
  if (docsPages.has(component)) return docsPages.get(component) ?? null
  let page: BaseUiDocsPage | null = null
  for (const section of ['components', 'utils']) {
    const file = path.join(baseUiRoot, 'docs', 'react', section, `${component}.md`)
    if (!fs.existsSync(file)) continue
    const [, reference = ''] = fs.readFileSync(file, 'utf8').split(/^## API reference$/m)
    page = {
      url: `https://base-ui.com/react/${section}/${component}`,
      partSlugs: new Set(
        Array.from(reference.matchAll(/^### (.+)$/gm), ([, heading = '']) => headingSlug(heading)),
      ),
    }
    break
  }
  docsPages.set(component, page)
  return page
}

function baseUiPartUrl(part: BaseUiPart) {
  const page = readBaseUiDocsPage(part.component)
  const url = page?.url ?? `https://base-ui.com/react/components/${part.component}`
  const slug = headingSlug(part.name.slice(pascalCase(part.component).length))
  return slug && page?.partSlugs.has(slug) ? `${url}#${slug}` : url
}

const baseUiComponents = fs
  .readdirSync(baseUiRoot, { withFileTypes: true })
  .filter((entry) => entry.isDirectory() && /^[a-z][a-z-]*$/.test(entry.name))
  .map((entry) => pascalCase(entry.name))

const baseUiPartReference = new RegExp(
  `\\b(${baseUiComponents.join('|')})\\.(Root|[A-Z][A-Za-z]*)\\b`,
  'g',
)

function toDifyNames(text: string) {
  return text.replace(baseUiPartReference, (_, component: string, part: string) =>
    part === 'Root' ? component : `${component}${part}`,
  )
}

function readDeclaration(part: BaseUiPart, suffix: string) {
  const file = findEntry(part.directory, `${part.name}${suffix}.d.ts`.toLowerCase())
  return file ? fs.readFileSync(path.join(part.directory, file), 'utf8') : null
}

function parseConstants(source: string): BaseUiConstant[] {
  const pattern = /\/\*\*((?:(?!\*\/)[\s\S])*)\*\/\s*export declare const \w+ = "([^"]+)";/g
  return Array.from(source.matchAll(pattern), ([, comment = '', value = '']) => {
    const lines = commentLines(comment)
    const typeLine = lines.find((line) => line.startsWith('@type'))
    return {
      value,
      type: typeLine ? (/\{(.+)\}/.exec(typeLine)?.[1] ?? null) : null,
      description: lines
        .filter((line) => !line.startsWith('@'))
        .join('\n')
        .trim(),
    }
  })
}

function kebabCase(name: string) {
  return name.replace(/[A-Z]/g, (letter) => `-${letter.toLowerCase()}`)
}

function parseStateAttributes(source: string, stateName: string): BaseUiConstant[] {
  const body = new RegExp(`export interface ${stateName} \\{([\\s\\S]*?)\\n\\}`).exec(source)?.[1]
  if (!body) return []
  const field = /\/\*\*((?:(?!\*\/)[\s\S])*)\*\/\s*(\w+)\??:([^;]+);/g
  return Array.from(body.matchAll(field)).flatMap(([, comment = '', name = '', type = '']) => {
    const isBoolean = type.trim() === 'boolean'
    if (!isBoolean && !/^'[^']*'(?:\s*\|\s*'[^']*')*$/.test(type.trim())) return []
    return [
      {
        value: `data-${kebabCase(name)}`,
        type: isBoolean ? null : type.trim(),
        description: commentLines(comment).join('\n').trim(),
      },
    ]
  })
}

function readBaseUiDataAttributes(part: BaseUiPart) {
  const source = readDeclaration(part, 'DataAttributes')
  if (source) return parseConstants(source)
  const declaration = readDeclaration(part, '')
  return declaration ? parseStateAttributes(declaration, `${part.name}State`) : []
}

function readBaseUiCssVariables(part: BaseUiPart) {
  const source = readDeclaration(part, 'CssVars')
  return source ? parseConstants(source) : []
}

function readBaseUiDescription(part: BaseUiPart) {
  const source = readDeclaration(part, '')
  return source
    ? readDeclarationComment(source, `export declare (?:const|function) ${part.name}`)
    : ''
}

export {
  baseUiPartLabel,
  baseUiPartUrl,
  headingSlug,
  parseConstants,
  parseStateAttributes,
  readBaseUiCssVariables,
  readBaseUiDataAttributes,
  readBaseUiDescription,
  resolveBaseUiPart,
  toDifyNames,
}

export type { BaseUiConstant, BaseUiPart }
