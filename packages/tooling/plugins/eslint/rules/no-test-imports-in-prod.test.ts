import { importPathRuleTester } from './import-path-rule-tester.ts'
import rule from './no-test-imports-in-prod.ts'

const errors = [{ messageId: 'testImport' }]

importPathRuleTester.run('no-test-imports-in-prod', rule, {
  valid: [
    { code: "import { x } from '@/utils/format'", filename: 'web/app/components/foo/index.tsx' },
    { code: "import { x } from './helpers'", filename: 'web/app/components/foo/index.tsx' },
    { code: "import { x } from 'testing-library'", filename: 'web/app/page.tsx' },
    { code: "import { x } from '@/testing/foo'", filename: 'web/app/page.tsx' },
    { code: "import { x } from '@/utils/latest'", filename: 'web/app/page.tsx' },
    { code: "import { x } from './contest'", filename: 'web/app/page.tsx' },
    { code: 'const m = import(name)', filename: 'web/app/page.tsx' },
    { code: `const m = import(\`@/test/\${name}\`)`, filename: 'web/app/page.tsx' },
    { code: "import { x } from '../test/utils'", filename: 'packages/dify-ui/src/a.ts' },
  ],
  invalid: [
    {
      code: "import { render } from '@/test/render'",
      filename: 'web/app/components/foo/index.tsx',
      errors,
    },
    {
      code: "import { render } from '../../../test/render'",
      filename: 'web/app/components/foo/index.tsx',
      errors,
    },
    {
      code: "import type { Fixture } from './__tests__/fixtures'",
      filename: 'web/features/foo/index.ts',
      errors,
    },
    {
      code: "import { mock } from '@/service/__mocks__/client'",
      filename: 'web/features/foo/index.ts',
      errors,
    },
    {
      code: "import { cases } from './index.spec'",
      filename: 'web/features/foo/index.ts',
      errors,
    },
    {
      code: "export { cases } from './index.test.ts'",
      filename: 'web/features/foo/index.ts',
      errors,
    },
    {
      code: "export * from '~@/test/factories'",
      filename: 'web/features/foo/index.ts',
      errors,
    },
    {
      code: "const mod = import('@/test/i18n-mock')",
      filename: 'web/features/foo/index.ts',
      errors,
    },
    {
      code: 'const mod = import(`@/test/i18n-mock`)',
      filename: 'web/features/foo/index.ts',
      errors,
    },
  ],
})
