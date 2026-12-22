import type { GenerationConfig } from './typescript-generation.ts'
import { stripEnterpriseSchemaNamePrefix, typescriptPlugin } from './typescript-generation.ts'

type ContractOperation = {
  id: string
  operationId?: string
  tags?: readonly string[]
}

const contractTagSegments: Record<string, string> = {
  ConsoleAccessService: 'AccessService',
  ConsoleDeploymentService: 'DeploymentService',
  EnterpriseAppDeployConsole: 'AppDeploy',
}

const contractTagSegment = (tag?: string) => {
  if (tag && Object.hasOwn(contractTagSegments, tag)) return contractTagSegments[tag]!

  return tag || 'default'
}

const contractNameSegments = (operation: ContractOperation) => {
  const operationId = operation.operationId || operation.id
  const tag = operation.tags?.[0]
  const tagPrefixPattern = tag ? new RegExp(`^${tag}[._/-]`) : undefined
  const name = tagPrefixPattern ? operationId.replace(tagPrefixPattern, '') : operationId
  const segments = name.split(/[._/-]+/).filter(Boolean)

  return segments.length > 0 ? segments : [operationId]
}

const contractPathSegments = (operation: ContractOperation) => {
  return [contractTagSegment(operation.tags?.[0]), ...contractNameSegments(operation)]
}

/** Generation settings for a retained Enterprise snapshot. */
export const createEnterpriseConfig = (document: GenerationConfig['input']): GenerationConfig => ({
  input: document,
  parser: {
    transforms: {
      schemaName: stripEnterpriseSchemaNamePrefix,
    },
  },
  plugins: [
    typescriptPlugin(true),
    'zod',
    {
      name: 'orpc',
      contracts: {
        strategy: 'single',
        contractName: {
          name: '{{name}}',
          casing: 'camelCase',
        },
        nesting: contractPathSegments,
        segmentName: {
          name: '{{name}}',
          casing: 'camelCase',
        },
      },
      validator: 'zod',
    },
  ],
})
