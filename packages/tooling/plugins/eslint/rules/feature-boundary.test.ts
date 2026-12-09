import rule from './feature-boundary.ts'
import { importPathRuleTester } from './import-path-rule-tester.ts'

const deep = [{ messageId: 'deepFeatureImport' }]
const platform = [{ messageId: 'platformImportsProduct' }]
const base = [{ messageId: 'baseImportsFeature' }]

importPathRuleTester.run('feature-boundary', rule, {
  valid: [
    // Root-level public entrypoints of a feature.
    {
      code: "import { useSystemFeatures } from '@/features/system-features/client'",
      filename: 'web/app/components/header/index.tsx',
    },
    {
      code: "import { canEdit } from '@/features/agent-v2/permissions'",
      filename: 'web/app/components/apps/list.tsx',
    },
    {
      code: "import { DslDialog } from '@/features/app-creation/dsl-dialog'",
      filename: 'web/app/components/apps/list.tsx',
    },
    {
      code: "import { DslDialog } from '@/features/app-creation/dsl-dialog/index'",
      filename: 'web/app/components/apps/list.tsx',
    },
    {
      code: "import { x } from '@/features/agent-v2/permissions.ts'",
      filename: 'web/service/a.ts',
    },
    // A trailing `index` resolves to the folder entrypoint.
    {
      code: "import { Roster } from '@/features/agent-v2/roster/index'",
      filename: 'web/app/components/apps/list.tsx',
    },
    // Same feature may import its own internals, including from relative paths.
    {
      code: "import { AgentForm } from '@/features/agent-v2/roster/components/agent-form'",
      filename: 'web/features/agent-v2/agent-editor/page.tsx',
    },
    {
      code: "import { AgentForm } from '../roster/components/agent-form'",
      filename: 'web/features/agent-v2/agent-editor/page.tsx',
    },
    // App Router route files mount feature internals.
    {
      code: "import { AgentForm } from '@/features/agent-v2/roster/components/agent-form'",
      filename: 'web/app/(console)/agents/[id]/page.tsx',
    },
    {
      code: "import { Content } from '@/features/human-input/form/loaded-form-content'",
      filename: 'web/app/(human-input)/form/[token]/loaded-form-content.tsx',
    },
    {
      code: "import { Panel } from '@/features/new-rag/settings/panel'",
      filename: 'web/app/(console)/@detailSidebar/datasets/[id]/sidebar-page.tsx',
    },
    // Explicitly shared deep subpath.
    {
      code: "import { DateFilter } from '@/features/logs/filters/date-filter'",
      filename: 'web/app/components/app/log/filter.tsx',
    },
    {
      code: "import { DateFilter } from '@/features/logs/filters/date-filter'",
      filename: 'web/features/agent-v2/agent-detail/logs.tsx',
    },
    // Platform features may import other platform features.
    {
      code: "import { useTheme } from '@/features/theme/hooks'",
      filename: 'web/features/system-features/bootstrap-boundary.tsx',
    },
    {
      code: "import { DateFilter } from '@/features/logs/filters/date-filter'",
      filename: 'web/features/log-export/dialog.tsx',
    },
    // Base components may import platform features and other base components.
    {
      code: "import { useSystemFeatures } from '@/features/system-features/client'",
      filename: 'web/app/components/base/logo/index.tsx',
    },
    {
      code: "import { useTheme } from '@/features/theme/hooks'",
      filename: 'web/app/components/base/chat/a.tsx',
    },
    {
      code: "import { Input } from '@/app/components/base/input'",
      filename: 'web/app/components/base/select/index.tsx',
    },
    {
      code: "import { Input } from '../input'",
      filename: 'web/app/components/base/select/index.tsx',
    },
    // Non-Web and package imports are ignored.
    { code: "import { x } from 'react'", filename: 'web/app/components/base/a.tsx' },
    {
      code: "import { x } from '@/features/agent-v2/roster/components/agent-form'",
      filename: 'packages/foo/a.ts',
    },
    // Non-static dynamic imports cannot be resolved.
    {
      code: "const load = (name: string) => import('@/features/agent-v2/' + name + '/x')",
      filename: 'web/app/components/apps/list.tsx',
    },
  ],
  invalid: [
    // Deep imports into another feature.
    {
      code: "import { AgentForm } from '@/features/agent-v2/roster/components/agent-form'",
      filename: 'web/app/components/apps/list.tsx',
      errors: deep,
    },
    {
      code: "import { Content } from '@/features/human-input/form/loaded-form-content'",
      filename: 'web/features/home/page.tsx',
      errors: deep,
    },
    {
      code: "export { AgentForm } from '@/features/agent-v2/roster/components/agent-form'",
      filename: 'web/app/components/apps/index.ts',
      errors: deep,
    },
    {
      code: "export * from '@/features/agent-v2/roster/components/agent-form'",
      filename: 'web/app/components/apps/index.ts',
      errors: deep,
    },
    {
      code: "const mod = import('@/features/agent-v2/roster/components/agent-form')",
      filename: 'web/app/components/apps/list.tsx',
      errors: deep,
    },
    {
      code: 'const mod = import(`@/features/agent-v2/roster/components/agent-form`)',
      filename: 'web/app/components/apps/list.tsx',
      errors: deep,
    },
    {
      code: "import { AgentForm } from '../agent-v2/roster/components/agent-form'",
      filename: 'web/features/home/page.tsx',
      errors: deep,
    },
    {
      code: "import { AgentForm } from '../../features/agent-v2/roster/agent-form'",
      filename: 'web/service/agents/a.ts',
      errors: deep,
    },
    // Route-colocated helpers under `app/components` are not route files.
    {
      code: "import { AgentForm } from '@/features/agent-v2/roster/components/agent-form'",
      filename: 'web/app/components/app/page.tsx',
      errors: deep,
    },
    // Only the explicit `logs/filters/` subpath is exempt.
    {
      code: "import { x } from '@/features/logs/other/x'",
      filename: 'web/app/components/app/log/filter.tsx',
      errors: deep,
    },
    // Platform features must not import product features.
    {
      code: "import { canEdit } from '@/features/agent-v2/permissions'",
      filename: 'web/features/system-features/client.ts',
      errors: platform,
    },
    {
      code: "import { AgentForm } from '../../agent-v2/roster/components/agent-form'",
      filename: 'web/features/tag-management/nested/a.tsx',
      errors: platform,
    },
    {
      code: "const mod = import('@/features/new-rag/routes')",
      filename: 'web/features/marketplace/client.ts',
      errors: platform,
    },
    // Base components must not import product features or non-base domains.
    {
      code: "import { canEdit } from '@/features/agent-v2/permissions'",
      filename: 'web/app/components/base/chat/a.tsx',
      errors: base,
    },
    {
      code: "import { AgentForm } from '@/features/agent-v2/roster/components/agent-form'",
      filename: 'web/app/components/base/chat/a.tsx',
      errors: base,
    },
    {
      code: "import { Node } from '@/app/components/workflow/nodes'",
      filename: 'web/app/components/base/prompt-editor/a.tsx',
      errors: base,
    },
    {
      code: "import { Node } from '../../workflow/types'",
      filename: 'web/app/components/base/prompt-editor/a.tsx',
      errors: base,
    },
    {
      code: "export { Recorder } from '@/app/components/external-attribution-recorder'",
      filename: 'web/app/components/base/a.tsx',
      errors: base,
    },
  ],
})
