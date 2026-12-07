import type { OxlintConfig } from 'vite-plus/lint'
import { productionBanTsCommentRule } from './governance.ts'

type OxlintRules = NonNullable<OxlintConfig['rules']>
type OxlintOverride = NonNullable<OxlintConfig['overrides']>[number]
type RuleEntry = OxlintRules[string]

/** Type-aware TypeScript rule adjustments at top level. */
export const coreTypeAwareTypeScriptRules = {
  // Legacy runtime payloads rely on defensive default assignments on non-optional TS fields.
  'typescript/no-useless-default-assignment': 'off',
  // Enforced only in strict packages (Dify UI, its docs, and `sdks/nodejs-client`).
  'typescript/unbound-method': 'off',
} satisfies OxlintRules

/** Plain JavaScript files lack TS annotations; disable type-checked TS rules like `disableTypeChecked`. */
export const jsDisableTypeCheckedOverride = {
  files: ['**/*.{js,cjs,mjs,jsx}'],
  rules: {
    'typescript/await-thenable': 'off',
    'typescript/no-array-delete': 'off',
    'typescript/no-base-to-string': 'off',
    'typescript/no-duplicate-type-constituents': 'off',
    'typescript/no-floating-promises': 'off',
    'typescript/no-for-in-array': 'off',
    'typescript/no-implied-eval': 'off',
    'typescript/no-meaningless-void-operator': 'off',
    'typescript/no-misused-spread': 'off',
    'typescript/no-redundant-type-constituents': 'off',
    'typescript/no-unsafe-unary-minus': 'off',
    'typescript/require-array-sort-compare': 'off',
    'typescript/restrict-template-expressions': 'off',
  },
} satisfies OxlintOverride

/** Core TypeScript rule baseline applied across all `.ts`/`.tsx` workspace files. */
export const globalTypeScriptOverride = {
  files: ['**/*.{ts,cts,mts,tsx}'],
  rules: {
    'constructor-super': 'off',
    'getter-return': 'off',
    'no-class-assign': 'off',
    'no-const-assign': 'off',
    'no-dupe-keys': 'off',
    'no-func-assign': 'off',
    'no-implied-eval': 'off',
    'no-import-assign': 'off',
    'no-new-native-nonconstructor': 'off',
    'no-obj-calls': 'off',
    'no-redeclare': 'off',
    'no-setter-return': 'off',
    'no-this-before-super': 'off',
    'no-throw-literal': 'off',
    'no-undef': 'off',
    'no-unreachable': 'off',
    'no-unsafe-negation': 'off',
    'no-useless-constructor': 'off',
    'no-with': 'off',
    'prefer-promise-reject-errors': 'off',
    'typescript/ban-ts-comment': productionBanTsCommentRule,
    'typescript/consistent-type-definitions': ['error', 'type'],
    'typescript/consistent-type-imports': [
      'error',
      {
        disallowTypeAnnotations: false,
        fixStyle: 'separate-type-imports',
        prefer: 'type-imports',
      },
    ],
    'typescript/dot-notation': [
      'error',
      {
        allowKeywords: true,
        allowPattern: '',
      },
    ],
    'typescript/method-signature-style': ['error', 'property'],
    'typescript/no-deprecated': 'error',
    'typescript/no-empty-object-type': [
      'error',
      {
        allowInterfaces: 'always',
      },
    ],
    'typescript/no-explicit-any': 'error',
    'typescript/no-import-type-side-effects': 'error',
    'typescript/no-misused-promises': 'error',
    'typescript/no-require-imports': 'error',
    'typescript/only-throw-error': 'error',
    'typescript/prefer-literal-enum-member': 'error',
    'typescript/prefer-promise-reject-errors': 'error',
    'typescript/restrict-plus-operands': 'error',
    'typescript/switch-exhaustiveness-check': 'error',
    'typescript/triple-slash-reference': 'off',
  },
} satisfies OxlintOverride

// Large Web unions (such as BlockEnum and Locale) use `default` intentionally as a fallback;
// switches without `default` remain strictly checked for exhaustiveness.
/** Switch exhaustiveness configuration tailored for large discriminated unions in `web/`. */
export const webSwitchExhaustivenessRule = [
  'error',
  { considerDefaultExhaustiveForUnions: true },
] satisfies RuleEntry

/** Strict unsafe TypeScript checks enforced in Dify UI, its docs, and `sdks/nodejs-client`. */
export const strictTypeScriptOverride = {
  files: [
    'packages/dify-ui/**/*.{ts,cts,mts,tsx}',
    'packages/dify-ui-docs/**/*.{ts,cts,mts,tsx}',
    'sdks/nodejs-client/**/*.{ts,cts,mts,tsx}',
  ],
  rules: {
    'typescript/no-unsafe-argument': 'error',
    'typescript/no-unsafe-assignment': 'error',
    'typescript/no-unsafe-call': 'error',
    'typescript/no-unsafe-enum-comparison': 'error',
    'typescript/no-unsafe-member-access': 'error',
    'typescript/no-unsafe-return': 'error',
    'typescript/require-await': 'error',
    'typescript/unbound-method': 'error',
  },
} satisfies OxlintOverride
