import type { SwaggerDocument, SwaggerOperation, SwaggerSchema } from './api-documents.ts'
import type { GenerationConfig } from './typescript-generation.ts'
import { $ } from '@hey-api/openapi-ts'
import ts from 'typescript'
import {
  contractPathSegments,
  getDocumentSchemas,
  isObject,
  operationMethods,
  schemaNameFromRef,
} from './api-documents.ts'
import { typescriptPlugin } from './typescript-generation.ts'

const strictZodSchemaNames = new Set([
  'AccountProfilePatchPayload',
  'ExternalHitTestingRecordResponse',
  'WebAccountPasswordPayload',
  'Parameters',
  'InstalledAppParametersResponse',
  'AppTextInputPayload',
  'AppSelectInputPayload',
  'AppParagraphInputPayload',
  'AppNumberInputPayload',
  'AppCheckboxInputPayload',
  'AppExternalDataInputPayload',
])
const pydanticDecimalStringPattern = '^(?!^[-+.]*$)[+-]?0*\\d*\\.?\\d*$'
const codegenSafeDecimalStringPattern = '^(?![-+.]*$)[+-]?0*\\d*\\.?\\d*$'

export type OrpcErrorEntry = {
  code: string
  schemaName: string
  status: number
}

/**
 * The fixed `code` and `status` a per-code error component (`{Code}Error`, an `allOf` over the
 * error body) declares, or `undefined` for the open error body and other schemas.
 */
const errorComponentIdentity = (
  schema: SwaggerSchema | undefined,
): { code: string; status: number } | undefined => {
  const parts = Array.isArray(schema?.allOf) ? schema.allOf : []
  for (const part of parts) {
    if (!isObject(part) || !isObject(part.properties)) continue
    const code = part.properties.code
    const status = part.properties.status
    if (
      isObject(code) &&
      typeof code.const === 'string' &&
      isObject(status) &&
      typeof status.const === 'number'
    )
      return { code: code.const, status: status.const }
  }
  return undefined
}

/**
 * The oRPC `errorMap` each operation declares, keyed by route such as `POST /pets`,
 * because routes that differ only in punctuation share a generated operationId. It has one
 * `{ status, data }` entry per error component its 4xx/5xx responses reference. The
 * backend documents each code as one component with one status per surface, so a code
 * that still reaches an operation under two statuses fails generation.
 */
export const orpcErrorMaps = (document: SwaggerDocument): Map<string, OrpcErrorEntry[]> => {
  const schemas = getDocumentSchemas(document)
  const errorMaps = new Map<string, OrpcErrorEntry[]>()
  for (const [pathKey, pathItem] of Object.entries(document.paths ?? {})) {
    for (const [method, operation] of Object.entries(pathItem)) {
      if (!operationMethods.has(method) || !isObject(operation)) continue
      const { responses } = operation as SwaggerOperation

      const entries = new Map<string, OrpcErrorEntry>()
      for (const [status, response] of Object.entries(responses ?? {})) {
        if (!/^[45]\d\d$/.test(status) || !isObject(response) || !isObject(response.content))
          continue
        const media = response.content['application/json']
        const schema = isObject(media) ? media.schema : undefined
        const options = Array.isArray(schema?.anyOf) ? schema.anyOf : [schema]
        for (const option of options) {
          const schemaName =
            isObject(option) && typeof option.$ref === 'string'
              ? schemaNameFromRef(option.$ref)
              : undefined
          if (!schemaName) continue
          const identity = errorComponentIdentity(schemas[schemaName])
          if (!identity) continue
          const known = entries.get(identity.code)
          if (known && known.status !== identity.status)
            throw new Error(
              `${method.toUpperCase()} ${pathKey} documents ${identity.code} under ${known.status} and ${identity.status}; oRPC keys errors by code`,
            )
          entries.set(identity.code, { code: identity.code, schemaName, status: identity.status })
        }
      }
      if (entries.size > 0)
        errorMaps.set(
          `${method.toUpperCase()} ${pathKey}`,
          [...entries.values()].sort((left, right) => left.code.localeCompare(right.code)),
        )
    }
  }
  return errorMaps
}

/** Generation settings for one Community document; the caller renders without writing files. */
export const createApiConfig = (document: SwaggerDocument): GenerationConfig => ({
  input: document,
  plugins: [
    typescriptPlugin(),
    {
      name: 'zod',
      '~resolvers': {
        union: (ctx) => {
          // The generator's recursive lazy schemas infer `any`. Keep this JSON
          // leaf typed through Zod so oRPC clients retain the request contract.
          if (
            ctx.path['~ref'].some(
              (segment) =>
                segment === 'AppConfigJsonValue' || segment === 'AppConfigJsonValueWritable',
            )
          )
            return $(ctx.symbols.z).attr('json').call()

          return ctx.nodes.base(ctx)
        },
        object: (ctx) => {
          const objectSchema = ctx.nodes.base(ctx)
          const additionalProperties = ctx.schema.additionalProperties
          // Scraped pages retain provider-specific fields in the backend response.
          if (ctx.path['~ref'].some((segment) => segment === 'ScrapedPage'))
            return objectSchema.attr('passthrough').call()

          // Shaped objects otherwise discard the backend's typed JSON extensions.
          if (
            additionalProperties &&
            typeof additionalProperties !== 'boolean' &&
            additionalProperties.$ref === '#/components/schemas/AppConfigJsonValue' &&
            ctx.schema.properties
          )
            return objectSchema.attr('catchall').call($(ctx.symbols.z).attr('json').call())

          // openapi-ts normalizes `additionalProperties: false` to `never`, but
          // does not make shaped Zod objects strict.
          const isStrictSchema = ctx.path['~ref'].some(
            (segment) => typeof segment === 'string' && strictZodSchemaNames.has(segment),
          )
          if (
            isStrictSchema &&
            (additionalProperties === false || additionalProperties?.type === 'never')
          )
            return objectSchema.attr('strict').call()

          return objectSchema
        },
        string: (ctx) => {
          if (ctx.schema.format === 'binary')
            return $(ctx.symbols.z)
              .attr('custom')
              .call(
                $.func((predicate) => {
                  const value = $.id('value')
                  const isBlob = $.binary(value, ts.SyntaxKind.InstanceOfKeyword, $.id('Blob'))
                  const isFile = $.binary(value, ts.SyntaxKind.InstanceOfKeyword, $.id('File'))
                  predicate.param('value')
                  predicate.do($.return($.binary(isBlob, '||', isFile)))
                }),
              )
              .generic($.type.or($.type('Blob'), $.type('File')))

          if (ctx.schema.pattern === pydanticDecimalStringPattern) {
            // the pydantic generated regex will emit error like
            // regexp/no-useless-assertions, so patch the regex here
            return $(ctx.symbols.z)
              .attr('string')
              .call()
              .attr('regex')
              .call($.regexp(codegenSafeDecimalStringPattern))
          }

          return undefined
        },
      },
    },
    {
      contracts: {
        contractName: {
          casing: 'camelCase',
          name: '{{name}}',
        },
        nesting: contractPathSegments,
        segmentName: {
          casing: 'camelCase',
          name: '{{name}}',
        },
        strategy: 'single',
      },
      name: 'orpc',
      validator: 'zod',
    },
  ],
})
