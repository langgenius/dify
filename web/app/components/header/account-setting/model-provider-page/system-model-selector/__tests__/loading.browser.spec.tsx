import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { render } from 'vitest-browser-react'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { SystemModelDialog } from '../dialog'
import { systemModelDialog } from '../handle'

const code = vi.hoisted(() => ({ load: Promise.resolve() }))
// boundary: holds back the settings' code chunk, which the browser would load at once.
vi.mock('../lazy-session', async () => {
  const { preloadable } = await import('../../preloadable')
  return {
    SystemModelSession: preloadable(async () => {
      await code.load
      return import('../session')
    }),
  }
})

setupFakeApi({
  console: { workspaces: { current: { defaultModel: { get: () => ({ data: null }) } } } },
})

it('opens with its header and close button before the settings code has loaded', async () => {
  const load = createDeferred<void>()
  code.load = load.promise
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['plugin.model_config'],
  })
  seedModelProviderQueries(queryClient)
  const screen = await render(
    <NuqsTestingAdapter>
      <Wrapper>
        <SystemModelDialog />
      </Wrapper>
    </NuqsTestingAdapter>,
  )
  systemModelDialog.open(null)
  const dialog = screen.getByRole('dialog', { name: /systemModelSettingsTitle/ })
  await expect.element(dialog).toBeVisible()
  await expect.element(screen.getByRole('button', { name: 'common.operation.close' })).toBeEnabled()
  await expect.element(screen.getByRole('button', { name: 'common.operation.save' })).toBeDisabled()
  const opened = dialog.element()

  load.resolve()
  await expect.element(screen.getByRole('button', { name: 'common.operation.save' })).toBeEnabled()
  // The same popup stays mounted, so its opening transition is not restarted.
  expect(dialog.element()).toBe(opened)
})
