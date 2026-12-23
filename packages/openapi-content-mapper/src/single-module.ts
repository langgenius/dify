import type { ErrorMap } from '@orpc/contract'
import type { RuntimeConfig } from './client.js'
import type { OperationDescriptor } from './operation.js'
import { invokeRpcOperation } from './client.js'
import { createErrorHandler } from './errors.js'
import { createQueryKey, createQueryOperation } from './query-runtime.js'

type Tree = { [member: string]: Tree | [OperationDescriptor] }
type Namespace = Record<string, unknown>
type Options = {
  runtime?: RuntimeConfig
  errors?: { names: Set<string>; load: () => Promise<Record<string, ErrorMap>> }
}
type QueryOptions = Options & { defaults: Record<string, unknown> }

const operationKey = (operation: OperationDescriptor) =>
  `${operation.method.toUpperCase()} ${operation.path}`

function errorHandler(operation: OperationDescriptor, { errors }: Options) {
  const key = operationKey(operation)
  if (!errors?.names.has(key)) return undefined
  return createErrorHandler(async () => (await errors.load())[key]!)
}

/** Members are built on first access: a test or page touches few of a document's operations. */
function lazyNamespace(
  tree: Tree,
  path: string[],
  createOperation: (operation: OperationDescriptor, path: string[]) => unknown,
  createNamespace: (path: string[]) => Namespace,
): Namespace {
  const namespace = createNamespace(path)
  for (const [member, node] of Object.entries(tree)) {
    const memberPath = [...path, member]
    Object.defineProperty(namespace, member, {
      configurable: true,
      enumerable: true,
      get() {
        const value = Array.isArray(node)
          ? createOperation(node[0], memberPath)
          : lazyNamespace(node, memberPath, createOperation, createNamespace)
        Object.defineProperty(namespace, member, {
          configurable: true,
          enumerable: true,
          writable: true,
          value,
        })
        return value
      },
    })
  }
  return namespace
}

export function createApiNamespace(tree: Tree, options: Options): Namespace {
  return lazyNamespace(
    tree,
    [],
    (operation) => {
      const validateError = errorHandler(operation, options)
      return (
        input: Parameters<typeof invokeRpcOperation>[1],
        callOptions: Parameters<typeof invokeRpcOperation>[2],
      ) => invokeRpcOperation(operation, input, callOptions, options.runtime, validateError)
    },
    () => ({}),
  )
}

export function createQueryNamespace(tree: Tree, options: QueryOptions): Namespace {
  return lazyNamespace(
    tree,
    [],
    (operation, path) =>
      createQueryOperation(
        operation,
        path,
        options.runtime,
        options.defaults[operationKey(operation)] as Parameters<typeof createQueryOperation>[3],
        errorHandler(operation, options),
      ),
    (path) => ({ key: createQueryKey(path, options.runtime) }),
  )
}
