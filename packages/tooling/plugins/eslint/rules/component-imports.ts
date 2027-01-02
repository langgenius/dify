import type { TSESTree } from '@typescript-eslint/utils'

/**
 * Tracks value imports of the given components by module, including aliases and namespace
 * imports, and resolves a JSX tag name back to the imported component name.
 */
export function createComponentImportTracker(owners: ReadonlyMap<string, ReadonlySet<string>>) {
  const localNames = new Map<string, string>()
  const namespaces = new Map<string, ReadonlySet<string>>()

  return {
    ImportDeclaration(node: TSESTree.ImportDeclaration) {
      if (node.importKind === 'type') return
      const components = owners.get(node.source.value)
      if (!components) return

      for (const specifier of node.specifiers) {
        if (specifier.type === 'ImportSpecifier') {
          if (specifier.importKind === 'type') continue
          const importedName =
            specifier.imported.type === 'Identifier'
              ? specifier.imported.name
              : specifier.imported.value
          if (components.has(importedName)) localNames.set(specifier.local.name, importedName)
        } else if (specifier.type === 'ImportNamespaceSpecifier') {
          namespaces.set(specifier.local.name, components)
        }
      }
    },
    resolve(name: TSESTree.JSXTagNameExpression): string | undefined {
      if (name.type === 'JSXIdentifier') return localNames.get(name.name)
      if (name.type !== 'JSXMemberExpression' || name.object.type !== 'JSXIdentifier')
        return undefined
      return namespaces.get(name.object.name)?.has(name.property.name)
        ? name.property.name
        : undefined
    },
  }
}
