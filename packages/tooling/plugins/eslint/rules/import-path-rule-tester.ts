import tsParser from '@typescript-eslint/parser'
import { RuleTester } from 'eslint'
import { describe, it } from 'vite-plus/test'

RuleTester.describe = describe
RuleTester.it = it
RuleTester.itOnly = it.only

/** RuleTester that parses TypeScript sources the same way the Web package does. */
export const importPathRuleTester = new RuleTester({
  languageOptions: {
    parser: tsParser,
    ecmaVersion: 'latest',
    sourceType: 'module',
  },
})
