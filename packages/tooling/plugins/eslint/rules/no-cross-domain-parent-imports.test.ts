import { importPathRuleTester } from './import-path-rule-tester.ts'
import rule from './no-cross-domain-parent-imports.ts'

const errors = [{ messageId: 'crossDomain' }]

importPathRuleTester.run('no-cross-domain-parent-imports', rule, {
  valid: [
    // `../` that stays inside the same domain.
    { code: "import { p } from '../permissions'", filename: 'web/features/agent-v2/roster/a.tsx' },
    { code: "import type { T } from '../types'", filename: 'web/features/agent-v2/roster/a.tsx' },
    { code: "import { x } from '..'", filename: 'web/features/agent-v2/roster/a.tsx' },
    { code: "import { foo } from '../foo'", filename: 'web/features/foo/__tests__/foo.spec.ts' },
    {
      code: "import { x } from '../../utils'",
      filename: 'web/app/components/workflow/nodes/llm/panel.tsx',
    },
    { code: "import { x } from '../hooks'", filename: 'web/app/components/base/select/pure/a.tsx' },
    { code: "import { x } from '../client'", filename: 'web/service/console/apps/a.ts' },
    // Aliases, children, and packages are not parent-relative.
    { code: "import { x } from '@/utils/bar'", filename: 'web/features/foo/a.ts' },
    { code: "import { x } from './child/a'", filename: 'web/features/foo/a.ts' },
    { code: "import { x } from 'react'", filename: 'web/features/foo/a.ts' },
    // Files outside the domain layout are ignored.
    { code: "import { x } from '../utils/bar'", filename: 'web/app/components/a.tsx' },
    { code: "import { x } from '../../utils/bar'", filename: 'web/app/components/base/a.tsx' },
    { code: "import { x } from '../utils/bar'", filename: 'web/context/foo/a.ts' },
    { code: "import { x } from '../utils/bar'", filename: 'web/features/a.ts' },
    { code: "import { x } from '../../../utils'", filename: 'packages/features/foo/a.ts' },
  ],
  invalid: [
    {
      code: "import type { T } from '../../../workflow/types'",
      filename: 'web/app/components/tools/mcp/detail/a.tsx',
      output: "import type { T } from '@/app/components/workflow/types'",
      errors,
    },
    {
      code: "import { bar } from '../../utils/bar'",
      filename: 'web/features/foo/a.ts',
      output: "import { bar } from '@/utils/bar'",
      errors,
    },
    {
      code: 'import { x } from "./../../utils/bar"',
      filename: 'web/features/foo/a.ts',
      output: 'import { x } from "@/utils/bar"',
      errors,
    },
    {
      code: "import { other } from '../other/a'",
      filename: 'web/features/foo/a.ts',
      output: "import { other } from '@/features/other/a'",
      errors,
    },
    {
      code: "import { Input } from '../input'",
      filename: 'web/app/components/base/select/index.tsx',
      output: "import { Input } from '@/app/components/base/input'",
      errors,
    },
    {
      code: "import { base } from '../base'",
      filename: 'web/service/console/index.ts',
      output: "import { base } from '@/service/base'",
      errors,
    },
    {
      code: "export * from '../../plugins/types'\nexport { T } from '../../plugins/types'",
      filename: 'web/app/components/tools/utils/a.ts',
      output:
        "export * from '@/app/components/plugins/types'\nexport { T } from '@/app/components/plugins/types'",
      errors: [...errors, ...errors],
    },
    {
      code: "const mod = import('../../other/a')",
      filename: 'web/features/foo/__tests__/a.spec.ts',
      output: "const mod = import('@/features/other/a')",
      errors,
    },
    {
      code: 'const types = import(`../workflow/types`)',
      filename: 'web/app/components/tools/index.tsx',
      output: 'const types = import(`@/app/components/workflow/types`)',
      errors,
    },
  ],
})
