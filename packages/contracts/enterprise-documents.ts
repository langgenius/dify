import fs from 'node:fs'
import { loadOpenApiYaml } from './openapi-yaml.ts'
import { stripEnterpriseSchemaNamePrefix } from './typescript-generation.ts'

type JsonObject = Record<string, unknown>

type OpenApiDocument = JsonObject & {
  components?: OpenApiComponents
  paths?: Record<string, unknown>
}

type OpenApiComponents = JsonObject & {
  schemas?: Record<string, OpenApiSchema>
}

type OpenApiMediaType = JsonObject & {
  schema?: unknown
}

type OpenApiOperation = JsonObject & {
  operationId?: string
  responses?: Record<string, OpenApiResponse>
}

type OpenApiPathItem = Record<string, unknown>

type OpenApiResponse = JsonObject & {
  content?: Record<string, OpenApiMediaType>
}

type OpenApiSchema = JsonObject & {
  enum?: unknown[]
  format?: string
  properties?: Record<string, OpenApiSchema>
  type?: string | string[]
}

const operationMethods = new Set(['delete', 'get', 'patch', 'post', 'put'])

const isConsoleApiPath = (routePath: string) => routePath.startsWith('/console/api/')

const isObject = (value: unknown): value is JsonObject => {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

const isOpenApiSchema = (value: unknown): value is OpenApiSchema => {
  return isObject(value)
}

const asOpenApiOperation = (value: unknown): OpenApiOperation | undefined => {
  return isObject(value) ? (value as OpenApiOperation) : undefined
}

const asOpenApiResponse = (value: unknown): OpenApiResponse | undefined => {
  return isObject(value) ? (value as OpenApiResponse) : undefined
}

const asOpenApiMediaType = (value: unknown): OpenApiMediaType | undefined => {
  return isObject(value) ? (value as OpenApiMediaType) : undefined
}

const stripConsoleApiPrefix = (routePath: string) => {
  if (isConsoleApiPath(routePath)) return routePath.replace('/console/api', '')

  return routePath
}

const hasSchemaLessResponseContent = (operation: OpenApiOperation) => {
  if (!isObject(operation.responses)) return false

  return Object.values(operation.responses).some((response) => {
    const openApiResponse = asOpenApiResponse(response)
    if (!openApiResponse || !isObject(openApiResponse.content)) return false

    return Object.values(openApiResponse.content).some((mediaType) => {
      const openApiMediaType = asOpenApiMediaType(mediaType)
      return !!openApiMediaType && !('schema' in openApiMediaType)
    })
  })
}

// protoc-gen-openapi emits google.api.HttpBody responses as `*/*: {}`. Skip these
// raw download operations until the source OpenAPI exposes an explicit schema.
const stripSchemaLessResponseOperations = (pathItem: OpenApiPathItem) => {
  return Object.fromEntries(
    Object.entries(pathItem).filter(([method, operation]) => {
      if (!operationMethods.has(method.toLowerCase())) return true

      const openApiOperation = asOpenApiOperation(operation)
      return !openApiOperation || !hasSchemaLessResponseContent(openApiOperation)
    }),
  )
}

const toWords = (value: string) => {
  return value
    .replace(/[{}]/g, '')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .split(/[^a-z0-9]+/i)
    .filter(Boolean)
}

const toPascalCase = (words: string[]) => {
  return words.map((word) => `${word.charAt(0).toUpperCase()}${word.slice(1)}`).join('')
}

const commonWordPrefix = (values: string[]) => {
  const wordLists = values.map((value) => value.split('_'))
  const firstWords = wordLists[0] ?? []
  const prefix: string[] = []

  for (const [index, word] of firstWords.entries()) {
    if (!wordLists.every((words) => words[index] === word)) break

    prefix.push(word)
  }

  return prefix
}

const enumSchemaNameFromValues = (values: unknown[]) => {
  if (values.length === 0 || !values.every((value) => typeof value === 'string')) return undefined

  const prefix = commonWordPrefix(values)
  if (prefix.length < 2) return undefined

  return toPascalCase(prefix.map((word) => word.toLowerCase()))
}

const findSchemaEntry = (
  schemas: Record<string, OpenApiSchema>,
  schemaName: string,
): [string, OpenApiSchema] | undefined => {
  return Object.entries(schemas).find(
    ([name]) => stripEnterpriseSchemaNamePrefix(name) === schemaName,
  )
}

const enumValuesKey = (values: unknown[]) => JSON.stringify(values)

const reusableEnumSchema = (propertySchema: OpenApiSchema): OpenApiSchema => ({
  ...(propertySchema.format ? { format: propertySchema.format } : {}),
  enum: propertySchema.enum,
  type: propertySchema.type ?? 'string',
})

const enumSchemaKey = (
  schemas: Record<string, OpenApiSchema>,
  preferredName: string,
  valuesKey: string,
  valuesToSchemaKey: Map<string, string>,
  schemaName: string,
  propertyName: string,
) => {
  const existingKey = valuesToSchemaKey.get(valuesKey)
  if (existingKey) return existingKey

  const existingEnumEntry = findSchemaEntry(schemas, preferredName)
  if (!existingEnumEntry) return preferredName

  const existingEnumValues = existingEnumEntry[1].enum
  if (Array.isArray(existingEnumValues) && enumValuesKey(existingEnumValues) === valuesKey)
    return existingEnumEntry[0]

  return `${stripEnterpriseSchemaNamePrefix(schemaName)}${toPascalCase(toWords(propertyName))}`
}

const promoteInlineEnumSchema = (
  schemas: Record<string, OpenApiSchema>,
  schemaName: string,
  properties: Record<string, OpenApiSchema>,
  propertyName: string,
  propertySchema: OpenApiSchema,
  valuesToSchemaKey: Map<string, string>,
) => {
  if (!Array.isArray(propertySchema.enum)) return

  const preferredName = enumSchemaNameFromValues(propertySchema.enum)
  if (!preferredName) return

  const valuesKey = enumValuesKey(propertySchema.enum)
  const key = enumSchemaKey(
    schemas,
    preferredName,
    valuesKey,
    valuesToSchemaKey,
    schemaName,
    propertyName,
  )

  if (!schemas[key]) schemas[key] = reusableEnumSchema(propertySchema)

  valuesToSchemaKey.set(valuesKey, key)
  properties[propertyName] = {
    $ref: `#/components/schemas/${key}`,
  }
}

// gnostic's protoc-gen-openapi inlines proto enum schemas into every field.
// Promote prefixable inline enums to reusable schemas so Hey API can emit
// runtime enum objects from the generated contract.
const promoteReusableEnumSchemasForHeyApi = (document: OpenApiDocument) => {
  const schemas = document.components?.schemas
  if (!schemas) return

  const valuesToSchemaKey = new Map<string, string>()

  Object.entries(schemas).forEach(([schemaName, schema]) => {
    const properties = schema.properties
    if (!properties) return

    Object.entries(properties).forEach(([propertyName, propertySchema]) => {
      if (!isOpenApiSchema(propertySchema)) return

      promoteInlineEnumSchema(
        schemas,
        schemaName,
        properties,
        propertyName,
        propertySchema,
        valuesToSchemaKey,
      )
    })
  })
}

/** The Console routes of an Enterprise specification, prepared for the contract generator. */
export const readEnterpriseDocument = (enterpriseOpenApiPath: string) => {
  const openApi = loadOpenApiYaml(fs.readFileSync(enterpriseOpenApiPath, 'utf8'))

  if (!openApi || typeof openApi !== 'object' || Array.isArray(openApi))
    throw new Error(`Invalid enterprise OpenAPI document: ${enterpriseOpenApiPath}`)

  const document = openApi as OpenApiDocument
  const paths = document.paths ?? {}

  document.paths = Object.fromEntries(
    Object.entries(paths)
      .filter(([routePath]) => isConsoleApiPath(routePath))
      .map(([routePath, pathItem]) => {
        if (!isObject(pathItem)) return [stripConsoleApiPrefix(routePath), pathItem]

        return [stripConsoleApiPrefix(routePath), stripSchemaLessResponseOperations(pathItem)]
      })
      .filter(([, pathItem]) => !isObject(pathItem) || Object.keys(pathItem).length > 0),
  )

  promoteReusableEnumSchemasForHeyApi(document)

  return document
}
