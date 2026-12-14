import type { TSESTree } from '@typescript-eslint/utils'
import type { Rule } from 'eslint'

const rule: Rule.RuleModule = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Use Fieldset and FieldsetLegend from @langgenius/dify-ui/fieldset instead of native <fieldset> and <legend> elements.',
    },
    schema: [],
    messages: {
      rawFieldset:
        "Use Fieldset from '@langgenius/dify-ui/fieldset' instead of native <fieldset> so layout resets (min-w-0) and legend semantics stay consistent.",
      rawLegend:
        "Use FieldsetLegend from '@langgenius/dify-ui/fieldset' instead of native <legend> to avoid browser rendered-legend layout and flex/grid gap quirks.",
    },
  },
  create(context) {
    return {
      JSXOpeningElement(estreeNode: Rule.Node) {
        const node = estreeNode as unknown as TSESTree.JSXOpeningElement
        if (node.name.type !== 'JSXIdentifier') return

        if (node.name.name === 'fieldset') {
          context.report({ node: estreeNode, messageId: 'rawFieldset' })
          return
        }

        if (node.name.name === 'legend')
          context.report({ node: estreeNode, messageId: 'rawLegend' })
      },
    }
  },
}

export default rule
