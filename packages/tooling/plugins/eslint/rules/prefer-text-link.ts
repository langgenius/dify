import type { TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

const NEXT_LINK_SOURCE = /(?:^|\/)next\/link$/u
const CONDITIONAL_TYPES = new Set([
  'ConditionalExpression',
  'LogicalExpression',
  'ObjectExpression',
])
const TEXT_LINK_COLOR = /^text-text-accent(?:-secondary|-light-mode-only)?$/u

function getJsxName(node: TSESTree.JSXTagNameExpression): string | null {
  if (node.type === 'JSXIdentifier') return node.name
  if (node.type === 'JSXMemberExpression') {
    const object = getJsxName(node.object)
    return object ? `${object}.${node.property.name}` : null
  }
  return null
}

function getAttribute(openingElement: TSESTree.JSXOpeningElement, name: string) {
  return openingElement.attributes.find(
    (attribute): attribute is TSESTree.JSXAttribute =>
      attribute.type === 'JSXAttribute' &&
      attribute.name.type === 'JSXIdentifier' &&
      attribute.name.name === name,
  )
}

function collectStrings(node: unknown, strings: string[]) {
  if (!node || typeof node !== 'object' || !('type' in node)) return
  const current = node as TSESTree.Node
  if (CONDITIONAL_TYPES.has(current.type)) return
  if (current.type === 'Literal') {
    if (typeof current.value === 'string') strings.push(current.value)
    return
  }
  if (current.type === 'TemplateElement') {
    strings.push(current.value.cooked ?? current.value.raw)
    return
  }
  for (const [key, value] of Object.entries(current)) {
    if (key === 'parent') continue
    if (Array.isArray(value)) value.forEach((item) => collectStrings(item, strings))
    else collectStrings(value, strings)
  }
}

function hasTextLinkColor(className: TSESTree.JSXAttribute) {
  const strings: string[] = []
  collectStrings(className.value, strings)
  return strings.some((value) =>
    value.split(/\s+/u).some((token) => TEXT_LINK_COLOR.test(token.replace(/^!|!$/gu, ''))),
  )
}

function isInFieldHelp(node: TSESTree.Node) {
  for (let current = node.parent; current; current = current.parent) {
    if (
      current.type === 'JSXElement' &&
      getJsxName(current.openingElement.name) === 'FieldDescription'
    )
      return true
    if (
      current.type === 'JSXAttribute' &&
      current.name.type === 'JSXIdentifier' &&
      current.name.name === 'fieldMoreInfo'
    )
      return true
  }
  return false
}

const rule: Rule.RuleModule = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Render text links with TextLink so color, underline, focus ring, and the new-tab arrow stay consistent.',
    },
    schema: [],
    messages: {
      rawTextLink:
        '<{{element}}> styled as a text link. Render it with TextLink from @/app/components/base/text-link; pass a router link through its render prop.',
      renderNonLink:
        'TextLink always renders a link. Pass only a router link component to render; use a button for actions.',
      renderProps:
        'Put target, className, and children on TextLink, not on its render element, so TextLink keeps its styling and new-tab arrow.',
      fieldHelpLink:
        'A link that annotates a form field is help text. Render it with FieldHelpLink from @/app/components/base/text-link.',
    },
  },
  create(context) {
    const routerLinks = new Set<string>()
    return {
      ImportDeclaration(estreeNode: Rule.Node) {
        const node = estreeNode as unknown as TSESTree.ImportDeclaration
        if (!NEXT_LINK_SOURCE.test(node.source.value)) return
        for (const specifier of node.specifiers) {
          if (specifier.type === 'ImportDefaultSpecifier') routerLinks.add(specifier.local.name)
        }
      },
      JSXOpeningElement(estreeNode: Rule.Node) {
        const node = estreeNode as unknown as TSESTree.JSXOpeningElement
        const element = getJsxName(node.name)
        if (!element) return

        if (element === 'a' || routerLinks.has(element)) {
          const className = getAttribute(node, 'className')
          if (className && hasTextLinkColor(className))
            context.report({ node: estreeNode, messageId: 'rawTextLink', data: { element } })
          return
        }

        if (element !== 'TextLink' && element !== 'FieldHelpLink') return
        if (element === 'TextLink' && isInFieldHelp(node))
          context.report({ node: estreeNode, messageId: 'fieldHelpLink' })
        const render = getAttribute(node, 'render')
        if (!render) return
        const reportNode = render as unknown as Rule.Node
        const expression =
          render.value?.type === 'JSXExpressionContainer' ? render.value.expression : null
        const renderName =
          expression?.type === 'JSXElement' ? getJsxName(expression.openingElement.name) : null
        if (expression?.type !== 'JSXElement' || !renderName || !routerLinks.has(renderName)) {
          context.report({ node: reportNode, messageId: 'renderNonLink' })
          return
        }
        const renderOpening = expression.openingElement
        if (
          expression.children.length > 0 ||
          renderOpening.attributes.some(
            (attribute) =>
              attribute.type === 'JSXSpreadAttribute' ||
              (attribute.name.type === 'JSXIdentifier' &&
                ['target', 'className', 'children'].includes(attribute.name.name)),
          )
        )
          context.report({ node: reportNode, messageId: 'renderProps' })
      },
    }
  },
}

export default rule
