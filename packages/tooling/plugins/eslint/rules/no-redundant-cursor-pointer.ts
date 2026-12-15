import type { TSESLint, TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

const DIFY_UI_BUTTONS = new Map([
  ['@langgenius/dify-ui/button', 'Button'],
  ['@langgenius/dify-ui/icon-button', 'IconButton'],
])

function getAttribute(openingElement: TSESTree.JSXOpeningElement, attributeName: string) {
  return openingElement.attributes.find(
    (attribute): attribute is TSESTree.JSXAttribute =>
      attribute.type === 'JSXAttribute' &&
      attribute.name.type === 'JSXIdentifier' &&
      attribute.name.name === attributeName,
  )
}

type ClassLiteral = { node: TSESTree.Node; tokens: string[]; conditional: boolean }

function collectClassLiterals(
  node: TSESTree.Node | null | undefined,
  literals: ClassLiteral[],
  conditional = false,
) {
  if (!node) return
  if (node.type === 'Literal') {
    if (typeof node.value === 'string')
      literals.push({ node, tokens: node.value.split(/\s+/u), conditional })
    return
  }
  if (node.type === 'TemplateLiteral') {
    for (const quasi of node.quasis)
      literals.push({
        node: quasi,
        tokens: (quasi.value.cooked ?? quasi.value.raw).split(/\s+/u),
        conditional,
      })
    for (const expression of node.expressions)
      collectClassLiterals(expression, literals, conditional)
    return
  }
  if (node.type === 'JSXExpressionContainer') {
    if (node.expression.type !== 'JSXEmptyExpression')
      collectClassLiterals(node.expression, literals, conditional)
    return
  }
  if (node.type === 'CallExpression') {
    for (const argument of node.arguments) collectClassLiterals(argument, literals, conditional)
    return
  }
  if (node.type === 'ConditionalExpression') {
    collectClassLiterals(node.consequent, literals, true)
    collectClassLiterals(node.alternate, literals, true)
    return
  }
  if (node.type === 'LogicalExpression') {
    collectClassLiterals(node.right, literals, true)
    return
  }
  if (node.type === 'ArrayExpression') {
    for (const element of node.elements) collectClassLiterals(element, literals, conditional)
    return
  }
  if (node.type === 'ObjectExpression') {
    for (const property of node.properties)
      if (property.type === 'Property') collectClassLiterals(property.key, literals, true)
    return
  }
  if (
    node.type === 'TSAsExpression' ||
    node.type === 'TSSatisfiesExpression' ||
    node.type === 'TSNonNullExpression'
  ) {
    collectClassLiterals(node.expression, literals, conditional)
  }
}

function hasStaticHref(openingElement: TSESTree.JSXOpeningElement) {
  const href = getAttribute(openingElement, 'href')?.value
  if (!href) return false
  if (href.type !== 'JSXExpressionContainer') return true
  return !['ConditionalExpression', 'LogicalExpression'].includes(href.expression.type)
}

const rule: TSESLint.RuleModule<'redundantCursorPointer', []> = {
  meta: {
    type: 'suggestion',
    docs: {
      description: 'Disallow `cursor-pointer` on elements that already show a pointer cursor.',
    },
    messages: {
      redundantCursorPointer:
        '`cursor-pointer` is redundant on {{element}}: preflight gives buttons a pointer cursor and links have one by default.',
    },
    schema: [],
    defaultOptions: [],
  },
  create(context) {
    const buttonNames = new Map<string, string>()

    return {
      ImportDeclaration(node) {
        const component = DIFY_UI_BUTTONS.get(node.source.value)
        if (!component) return
        for (const specifier of node.specifiers) {
          if (specifier.type !== 'ImportSpecifier') continue
          const importedName =
            specifier.imported.type === 'Identifier'
              ? specifier.imported.name
              : specifier.imported.value
          if (importedName === component) buttonNames.set(specifier.local.name, component)
        }
      },
      JSXOpeningElement(node) {
        if (node.name.type !== 'JSXIdentifier') return
        const { name } = node.name
        let element: string | undefined
        if (name === 'button') element = '<button>'
        else if (name === 'a' && hasStaticHref(node)) element = '<a href>'
        else element = buttonNames.get(name)
        if (!element) return

        const literals: ClassLiteral[] = []
        collectClassLiterals(getAttribute(node, 'className')?.value, literals)
        const overridesOtherCursor = literals.some(
          ({ tokens, conditional }) =>
            !conditional &&
            tokens.some((token) => token.startsWith('cursor-') && token !== 'cursor-pointer'),
        )
        if (overridesOtherCursor) return
        for (const { node: literal, tokens } of literals)
          if (tokens.includes('cursor-pointer'))
            context.report({
              node: literal,
              messageId: 'redundantCursorPointer',
              data: { element },
            })
      },
    }
  },
}

// ESLint and Oxlint supply the parser-specific AST used by these typed listeners.
export default rule as unknown as Rule.RuleModule
