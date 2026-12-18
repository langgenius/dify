import type { PluginDetail } from '@/app/components/plugins/types'
import { useState } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import PluginDetailPanel from '../index'
import { createPluginDetail } from './endpoint-fixture'

// boundary: The separate README surface is unrelated to the detail drawer lifecycle.
vi.mock('../../readme-panel/entrance', () => ({ ReadmeEntrance: () => null }))

setupFakeApi({
  console: {
    workspaces: {
      current: {
        endpoints: { list: { plugin: { get: () => ({ endpoints: [] }) } } },
        plugin: {
          permission: {
            fetch: {
              get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
            },
          },
          autoUpgrade: {
            fetch: {
              get: () => ({
                category: 'extension',
                auto_upgrade: {
                  strategy_setting: 'disabled',
                  upgrade_mode: 'all',
                  upgrade_time_of_day: 0,
                  include_plugins: [],
                  exclude_plugins: [],
                },
              }),
            },
          },
        },
      },
    },
  },
})

function PluginList() {
  const [detail, setDetail] = useState<PluginDetail>()
  return (
    <>
      <button type="button" onClick={() => setDetail(createPluginDetail())}>
        Open plugin
      </button>
      <PluginDetailPanel detail={detail} onUpdate={vi.fn()} onHide={() => setDetail(undefined)} />
    </>
  )
}

it('names the plugin drawer after the plugin and keeps it on screen throughout the exit transition', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const { wrapper: Wrapper } = createConsoleQueryWrapper()
  await render(
    <Wrapper>
      <PluginList />
    </Wrapper>,
  )
  await page.getByRole('button', { name: 'Open plugin' }).click()
  const dialog = page.getByRole('dialog', { name: 'Test Plugin' })
  await expect.element(dialog).toBeVisible()
  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const exitFrames: string[] = []
  popup.addEventListener('transitionstart', (event) => {
    if (event.target !== popup || !popup.hasAttribute('data-ending-style')) return
    const sample = () => {
      if (!popup.isConnected) return
      exitFrames.push(popup.textContent ?? '')
      requestAnimationFrame(sample)
    }
    sample()
  })

  await dialog.getByRole('button', { name: 'common.operation.close' }).click()

  await expect.element(dialog).not.toBeInTheDocument()
  expect(exitFrames.length).toBeGreaterThan(1)
  for (const frame of exitFrames) expect(frame).toContain('Test Plugin')
})
