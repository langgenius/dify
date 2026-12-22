import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { setupFakeApi } from '@/test/fake-api'
import MCPList from '../index'

const weatherProvider = createToolProviderFixture({
  id: 'mcp-weather',
  name: 'Weather MCP',
  type: 'mcp',
  label: { en_US: 'Weather MCP' },
  server_identifier: 'weather',
  server_url: 'https://weather.example.com',
  is_team_authorization: false,
})

setupFakeApi({
  console: {
    workspaces: {
      current: {
        tools: { mcp: { get: () => [weatherProvider] } },
        toolProvider: {
          mcp: { tools: { byProviderId: { get: () => ({ ...weatherProvider, tools: [] }) } } },
        },
      },
    },
  },
})

it('names the provider drawer after the provider and keeps it on screen throughout the exit transition', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    workspacePermissionKeys: ['mcp.manage'],
  })
  queryClient.setQueryData(consoleQuery.workspaces.current.tools.mcp.get.queryKey(), [
    weatherProvider,
  ])
  await render(
    <Wrapper>
      <MCPList searchText="" showCreateCard={false} />
    </Wrapper>,
  )
  await page.getByRole('button', { name: /Weather MCP/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Weather MCP' })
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
  for (const frame of exitFrames) expect(frame).toContain('Weather MCP')
})
