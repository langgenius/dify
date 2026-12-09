import type { Rule } from 'eslint'
import path from 'node:path'
import {
  createImportSourceVisitor,
  replaceSpecifier,
  toWebRelativePath,
} from './import-path-utils.ts'

/** Returns the owning domain directory of a Web file path (relative to `web/`), if any. */
function getDomain(file: string) {
  const segments = file.split('/')
  // The last segment is the file name, so a domain directory needs at least one more segment.
  if (segments[0] === 'features' && segments.length >= 3) return segments.slice(0, 2).join('/')
  if (segments[0] === 'service' && segments.length >= 3) return segments.slice(0, 2).join('/')
  if (segments[0] === 'app' && segments[1] === 'components') {
    if (segments[2] === 'base')
      return segments.length >= 5 ? segments.slice(0, 4).join('/') : undefined
    if (segments.length >= 4) return segments.slice(0, 3).join('/')
  }
  return undefined
}

function isParentRelative(specifier: string) {
  return /^\.\.?\//.test(specifier) || specifier === '..'
    ? specifier.split('/').includes('..')
    : false
}

const rule: Rule.RuleModule = {
  meta: {
    type: 'suggestion',
    fixable: 'code',
    docs: {
      description:
        'Use the `@/` alias instead of `../` relative imports that leave the current feature, service, or component domain.',
    },
    schema: [],
    messages: {
      crossDomain:
        'Relative import "{{specifier}}" leaves the "{{domain}}" domain. Import it as "{{alias}}" instead.',
    },
  },
  create(context) {
    const currentFile = toWebRelativePath(context.filename, context.cwd)
    if (!currentFile) return {}
    const domain = getDomain(currentFile)
    if (!domain) return {}
    return createImportSourceVisitor((source) => {
      if (!isParentRelative(source.value)) return
      const target = path.posix.join(path.posix.dirname(currentFile), source.value)
      if (target === domain || target.startsWith(`${domain}/`)) return
      // `@/` cannot express a path that escapes `web/`.
      if (target === '..' || target.startsWith('../') || target === '.') return
      const alias = `@/${target}`
      context.report({
        node: source.node,
        messageId: 'crossDomain',
        data: { specifier: source.value, domain, alias },
        fix: (fixer) => replaceSpecifier(fixer, source, alias),
      })
    })
  },
}

export default rule
