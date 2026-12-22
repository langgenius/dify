import type { Rule } from 'eslint'
import path from 'node:path'
import {
  createImportSourceVisitor,
  replaceSpecifier,
  toWebRelativePath,
} from './import-path-utils.ts'

const rule: Rule.RuleModule = {
  meta: {
    type: 'suggestion',
    fixable: 'code',
    docs: {
      description:
        'Prefer `./` relative imports over the `@/` alias when importing from the same directory or a child directory.',
    },
    schema: [],
    messages: {
      preferRelative:
        'Import "{{specifier}}" from the current directory as "{{relative}}" instead of through the @/ alias.',
    },
  },
  create(context) {
    const currentFile = toWebRelativePath(context.filename, context.cwd)
    if (!currentFile) return {}
    const currentDir = path.posix.dirname(currentFile)
    if (currentDir === '.') return {}
    return createImportSourceVisitor((source) => {
      if (!source.value.startsWith('@/')) return
      const target = path.posix.normalize(source.value.slice(2))
      if (!target.startsWith(`${currentDir}/`)) return
      const relative = `./${target.slice(currentDir.length + 1)}`
      context.report({
        node: source.node,
        messageId: 'preferRelative',
        data: { specifier: source.value, relative },
        fix: (fixer) => replaceSpecifier(fixer, source, relative),
      })
    })
  },
}

export default rule
