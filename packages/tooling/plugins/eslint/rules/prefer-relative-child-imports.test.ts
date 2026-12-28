import { importPathRuleTester } from './import-path-rule-tester.ts'
import rule from './prefer-relative-child-imports.ts'

const errors = [{ messageId: 'preferRelative' }]

importPathRuleTester.run('prefer-relative-child-imports', rule, {
  valid: [
    // Parent and sibling-directory targets stay on the alias.
    { code: "import { x } from '@/features/foo/a'", filename: 'web/features/foo/bar/b.ts' },
    { code: "import { x } from '@/features/other/a'", filename: 'web/features/foo/b.ts' },
    // The directory index itself is not a child.
    { code: "import { x } from '@/features/foo'", filename: 'web/features/foo/b.ts' },
    // Prefix collisions are not children.
    { code: "import { x } from '@/features/foo-bar/a'", filename: 'web/features/foo/b.ts' },
    // Web root files keep root aliases.
    { code: "import { x } from '@/config'", filename: 'web/proxy.ts' },
    { code: "import { x } from '@/app/components/a'", filename: 'web/proxy.ts' },
    { code: "import { x } from './a'", filename: 'web/features/foo/b.ts' },
    { code: `const m = import(\`@/features/foo/\${name}\`)`, filename: 'web/features/foo/b.ts' },
    // Files outside web/ are ignored.
    { code: "import { x } from '@/features/foo/a'", filename: 'packages/features/foo/b.ts' },
  ],
  invalid: [
    {
      code: "import { a } from '@/features/foo/a'",
      filename: 'web/features/foo/b.ts',
      output: "import { a } from './a'",
      errors,
    },
    {
      code: 'import { a } from "@/features/foo/nested/deep/a"',
      filename: 'web/features/foo/b.ts',
      output: 'import { a } from "./nested/deep/a"',
      errors,
    },
    {
      code: "import type { A } from '@/app/components/tools/types'",
      filename: 'web/app/components/tools/index.tsx',
      output: "import type { A } from './types'",
      errors,
    },
    {
      code: "export { a } from '@/features/foo/a'\nexport * from '@/features/foo/b'",
      filename: 'web/features/foo/index.ts',
      output: "export { a } from './a'\nexport * from './b'",
      errors: [...errors, ...errors],
    },
    {
      code: "const page = import('@/app/(console)/apps/page')",
      filename: 'web/app/(console)/layout.tsx',
      output: "const page = import('./apps/page')",
      errors,
    },
    {
      code: "import { a } from '@/features/foo/__tests__/fixtures'",
      filename: 'web/features/foo/__tests__/a.spec.ts',
      output: "import { a } from './fixtures'",
      errors,
    },
    {
      code: "import { a } from '@/app/components/base/button'",
      filename: 'web/app/components/a.tsx',
      output: "import { a } from './base/button'",
      errors,
    },
    {
      code: 'const page = import(`@/app/(console)/apps/page`)',
      filename: 'web/app/(console)/layout.tsx',
      output: 'const page = import(`./apps/page`)',
      errors,
    },
  ],
})
