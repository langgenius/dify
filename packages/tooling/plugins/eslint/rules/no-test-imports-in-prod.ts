import type { Rule } from 'eslint'
import path from 'node:path'
import {
  createImportSourceVisitor,
  resolveWebSpecifier,
  toWebRelativePath,
} from './import-path-utils.ts'

const testOnlySegments = new Set(['__tests__', '__mocks__'])
const testFileName = /\.(?:spec|test)(?:\.|$)/

function isTestOnlyPath(target: string) {
  if (target === 'test' || target.startsWith('test/')) return true
  const segments = target.split('/')
  if (segments.some((segment) => testOnlySegments.has(segment))) return true
  return testFileName.test(path.posix.basename(target))
}

const rule: Rule.RuleModule = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Disallow production Web modules from importing test utilities, mocks, or specs.',
    },
    schema: [],
    messages: {
      testImport:
        'Production code must not import test-only module "{{specifier}}". Move shared logic into a production module and import it from both places.',
    },
  },
  create(context) {
    const currentFile = toWebRelativePath(context.filename, context.cwd)
    if (!currentFile) return {}
    return createImportSourceVisitor((source) => {
      const target = resolveWebSpecifier(source.value, currentFile)
      if (target === undefined || target.startsWith('../')) return
      if (isTestOnlyPath(target))
        context.report({
          node: source.node,
          messageId: 'testImport',
          data: { specifier: source.value },
        })
    })
  },
}

export default rule
