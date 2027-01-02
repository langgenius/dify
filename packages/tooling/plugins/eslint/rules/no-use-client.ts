import type { Rule } from 'eslint'

const rule: Rule.RuleModule = {
  meta: {
    type: 'problem',
    docs: {
      description: 'Disallow the `use client` directive in code that never runs through RSC.',
    },
    fixable: 'code',
    schema: [],
    messages: {
      noUseClient:
        "Remove 'use client'. Web is a client-rendered Vite SPA without React Server Components, so the directive has no effect.",
    },
  },
  create(context) {
    return {
      Program(program) {
        for (const statement of program.body) {
          if (
            statement.type !== 'ExpressionStatement' ||
            statement.expression.type !== 'Literal' ||
            typeof statement.expression.value !== 'string'
          )
            break
          if (statement.expression.value !== 'use client') continue

          context.report({
            node: statement,
            messageId: 'noUseClient',
            fix(fixer) {
              const [start, end] = statement.range!
              const trailing = /^[ \t]*(?:\r?\n[ \t]*)*/u.exec(context.sourceCode.text.slice(end))!
              return fixer.removeRange([start, end + trailing[0].length])
            },
          })
        }
      },
    }
  },
}

export default rule
