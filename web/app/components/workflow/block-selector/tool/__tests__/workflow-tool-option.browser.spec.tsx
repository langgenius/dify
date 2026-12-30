import type { ToolActionPreviewPayload } from '../action-item'
import { createPreviewCardHandle } from '@langgenius/dify-ui/preview-card'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { CollectionType } from '@/app/components/tools/types'
import billing from '@/i18n/locales/en-US/billing.json'
import tools from '@/i18n/locales/en-US/tools.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { BlockEnum } from '../../../types'
import { createTool, createToolProvider } from '../../__tests__/factories'
import { ViewType } from '../../types'
import Tool from '../tool'

// boundary: restore real translations so the provider supplies the plan limit message.
vi.mock('react-i18next', async (importOriginal) => importOriginal())

it('keeps a disabled Workflow tool visible and prevents selecting it', async () => {
  onTestFinished(guardUnexpectedFetch())
  const { queryClient, wrapper: QueryProvider } = createConsoleQueryWrapper({
    currentWorkspace: { role: 'normal' },
  })
  onTestFinished(() => queryClient.clear())
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { billing, tools, workflow } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const onSelect = vi.fn()
  const previewCardHandle = createPreviewCardHandle<ToolActionPreviewPayload>()
  const sharedProps = {
    previewCardHandle,
    viewType: ViewType.flat,
    hasSearchText: false,
    onSelect,
  }
  await render(
    <QueryProvider>
      <I18nextProvider i18n={i18n}>
        <Tool
          {...sharedProps}
          payload={createToolProvider({
            type: CollectionType.workflow,
            workflow_app_status: 'disabled',
            tools: [createTool('locked-workflow', 'Locked Workflow')],
          })}
        />
        <Tool
          {...sharedProps}
          payload={createToolProvider({
            type: CollectionType.workflow,
            workflow_app_status: 'normal',
            tools: [createTool('active-workflow', 'Active Workflow')],
          })}
        />
      </I18nextProvider>
    </QueryProvider>,
  )

  const locked = page.getByRole('button', { name: /^Locked Workflow/ })
  await expect.element(locked).toBeVisible()
  await expect.element(locked).toBeDisabled()
  await locked.hover()
  await expect
    .element(page.getByRole('tooltip'))
    .toHaveTextContent(
      'This node is unavailable due to plan limits. Ask the workspace owner or an admin to upgrade the plan.',
    )
  await userEvent.tab()
  await expect.element(locked).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  expect(onSelect).not.toHaveBeenCalled()

  await page.getByRole('button', { name: /^Active Workflow/ }).click()
  expect(onSelect).toHaveBeenCalledExactlyOnceWith(
    BlockEnum.Tool,
    expect.objectContaining({ tool_name: 'active-workflow' }),
  )
})
