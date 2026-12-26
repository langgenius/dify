import type { ErrorObject, ValidateFunction } from 'ajv/dist/2020'
import type { CatalogOp, JsonSchema } from '@/plugins/catalog'
import Ajv2020 from 'ajv/dist/2020'
import { BIND } from '@/protocol/bind'
import { propertiesOf } from '@/protocol/shape'

export type ValidationDetail = {
  readonly type: string
  readonly loc: (string | number)[]
  readonly msg: string
}

// One shared Ajv instance: schemas come from a trusted, already-parsed catalog, so
// $data is never enabled and formats are left to the server (validateFormats: false).
const ajv = new Ajv2020({ allErrors: true, strict: false, validateFormats: false })
const compiled = new WeakMap<JsonSchema, ValidateFunction>()

function compile(schema: JsonSchema): ValidateFunction {
  const cached = compiled.get(schema)
  if (cached !== undefined) return cached
  const validate = ajv.compile(schema)
  compiled.set(schema, validate)
  return validate
}

const INSTANCE_PATH_SEPARATOR = '/'

// Errors that name a field: the ajv param holding the name, and the message to show.
const FIELD_ERRORS: Readonly<Record<string, Readonly<{ param: string; msg: string }>>> = {
  required: { param: 'missingProperty', msg: 'required' },
  additionalProperties: { param: 'additionalProperty', msg: 'unknown field' },
}

function toDetail(error: ErrorObject): ValidationDetail {
  const reading = FIELD_ERRORS[error.keyword]
  const loc: (string | number)[] = error.instancePath
    .split(INSTANCE_PATH_SEPARATOR)
    .slice(1)
    .map((part) => part.replaceAll('~1', '/').replaceAll('~0', '~'))
  const named =
    reading === undefined ? undefined : (error.params as Record<string, unknown>)[reading.param]
  if (typeof named === 'string') loc.push(named)
  return { type: error.keyword, loc, msg: reading?.msg ?? error.message ?? error.keyword }
}

const PATH_SCHEMA: JsonSchema = { type: 'string' }
const typed = new WeakMap<CatalogOp, JsonSchema>()

/** An optional mapping names its files one by one. Only an op that takes a whole folder requires its mapping. */
function namesItsFiles(schema: JsonSchema): boolean {
  return Array.isArray(schema.anyOf) && schema.anyOf.some((option) => option?.type === 'object')
}

/** The op's input as a person types it: a file field also takes one path, of a file or a folder. */
export function typedInputSchema(op: CatalogOp): JsonSchema {
  const cached = typed.get(op)
  if (cached !== undefined) return cached
  const properties = Object.fromEntries(
    Object.entries(propertiesOf(op.input)).map(([name, schema]) => [
      name,
      op.bind[name] === BIND.File && !namesItsFiles(schema)
        ? { anyOf: [PATH_SCHEMA, schema] }
        : schema,
    ]),
  )
  const schema = { ...op.input, properties }
  typed.set(op, schema)
  return schema
}

export function validateInput(schema: JsonSchema, input: unknown): readonly ValidationDetail[] {
  const validate = compile(schema)
  if (validate(input) || validate.errors == null) return []
  return validate.errors.map(toDetail)
}
