import { render } from 'vitest-browser-react'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper, seedAppDetail } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import { AppACLPermission } from '@/utils/permission'
import AppDetailLayout from '../layout-main'

const downloadBlob = vi.hoisted(() => vi.fn<typeof import('@/utils/download').downloadBlob>())
// boundary: Record the file handed to the browser's download manager.
vi.mock('@/utils/download', () => ({ downloadBlob }))

const name = 'Locked workflow'
const packageName = `${name}.ifpkg`
const packageContents = 'workflow package'

function lockedApp(canExport: boolean) {
  return apiError({
    status: 403,
    message: 'App disabled by quota.',
    code: 'app_disabled',
    details: {
      details: { id: TEST_APP_ID, name, icon_type: 'emoji', icon: '🤖', can_export: canExport },
    },
  })
}

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        get: () => {
          throw lockedApp(true)
        },
        export: {
          get: () => new File([packageContents], packageName, { type: 'application/zip' }),
        },
      },
    },
  },
})

async function renderLockedApp({ cached = false } = {}) {
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper()
  if (cached) {
    seedAppDetail(
      queryClient,
      createAppDetailFixture({
        id: TEST_APP_ID,
        name,
        mode: 'workflow',
        permission_keys: [AppACLPermission.ViewLayout, AppACLPermission.ImportExportDSL],
      }),
    )
  }
  const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/workflow` })
  return render(
    <Wrapper>
      <NavigationProvider>
        <AppDetailLayout appId={TEST_APP_ID}>Workflow editor</AppDetailLayout>
      </NavigationProvider>
    </Wrapper>,
  )
}

// spec: app-availability/export-a-quota-locked-app-from-a-direct-link
it('exports a directly opened locked workflow without reading the draft or including secrets', async () => {
  const screen = await renderLockedApp()
  await expect
    .element(screen.getByRole('heading', { name: 'app.studio.planLocked.title' }))
    .toBeVisible()
  await expect.element(screen.getByText('Workflow editor')).not.toBeInTheDocument()

  await screen.getByRole('button', { name: 'common.operation.export' }).click()

  await expect.poll(() => downloadBlob.mock.lastCall?.[0].fileName).toBe(packageName)
  await expect(downloadBlob.mock.lastCall?.[0].data.text()).resolves.toBe(packageContents)
  expect(fake.console.apps.byAppId.export.get).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: TEST_APP_ID },
    query: { include_secret: false },
  })
})

// spec: app-availability/export-a-quota-locked-app-from-a-direct-link
it('hides export when the lock response denies permission despite previously authorized detail', async () => {
  fake.console.apps.byAppId.get.mockRejectedValue(lockedApp(false))
  const screen = await renderLockedApp({ cached: true })

  await expect
    .element(screen.getByRole('heading', { name: 'app.studio.planLocked.title' }))
    .toBeVisible()
  await expect.element(screen.getByText(name)).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'common.operation.export' }))
    .not.toBeInTheDocument()
})
