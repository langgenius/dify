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

function baseUiPartUrl(part: BaseUiPart) {
  const partName = part.name.slice(pascalCase(part.component).length)
  const anchor = partName ? `#${partName.toLowerCase()}` : ''
  return `https://base-ui.com/react/components/${part.component}${anchor}`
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

function readBaseUiDataAttributes(part: BaseUiPart) {
  const source = readDeclaration(part, 'DataAttributes')
  return source ? parseConstants(source) : []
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
  parseConstants,
  readBaseUiCssVariables,
  readBaseUiDataAttributes,
  readBaseUiDescription,
  resolveBaseUiPart,
}

export type { BaseUiConstant, BaseUiPart }
