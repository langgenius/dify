import axe from 'axe-core'
import { page, userEvent } from 'vite-plus/test/browser'
import { installFakeApi, route } from '@/test/fake-api'
import { AudioBtn } from '../index'
import {
  audioResponse,
  audioRoutes,
  createNativePlayer,
  destroyPlayer,
  renderAudio,
} from './audio-browser-test-env'

const api = {
  stream: vi.fn<(url: string, source: string, body: unknown) => Response | Promise<Response>>(),
}
// The agent contract requires a UUID agent id.
const agentId = '3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f'
vi.unmock('react-i18next')

beforeEach(async () => {
  await page.viewport(800, 600)
  api.stream.mockReset()
  // Public web apps call the public API; console routes stand for installed-app sources.
  const respond =
    (source: string) =>
    async ({ request, url }: { request: Request; url: URL }) =>
      api.stream(url.pathname.replace(/^.*\/api/, ''), source, await request.json())
  onTestFinished(
    installFakeApi({
      routes: [
        route('POST', 'public', '/text-to-audio', respond('webApp')),
        route('POST', 'console', '/agent/:agentId/text-to-audio', respond('installedApp')),
        route('POST', 'console', '/apps/:appId/text-to-audio', respond('installedApp')),
        route('POST', 'console', '/installed-apps/:appId/text-to-audio', respond('installedApp')),
      ],
    }),
  )
})

it('previews an Agent voice using only audition text and voice settings', async () => {
  api.stream.mockResolvedValue(audioResponse())
  onTestFinished(() => destroyPlayer())
  const screen = await renderAudio(<AudioBtn value="Try this voice" voice="alloy" isAudition />, {
    params: { agentId },
    pathname: `/agents/${agentId}/configure`,
  })
  await screen.getByRole('button', { name: 'Play', exact: true }).click()
  await expect.element(screen.getByRole('button', { name: 'Playing', exact: true })).toBeEnabled()
  await expect
    .poll(() => api.stream)
    .toHaveBeenCalledExactlyOnceWith(`/agent/${agentId}/text-to-audio`, 'installedApp', {
      streaming: true,
      voice: 'alloy',
      text: 'Try this voice',
    })
})

it.each([
  ...audioRoutes,
  {
    route: 'agent',
    params: { agentId },
    pathname: `/agents/${agentId}/configure`,
    url: `/agent/${agentId}/text-to-audio`,
    source: 'installedApp',
  },
])(
  'plays the selected voice through the $route HTTP endpoint',
  async ({ params, pathname, url, source }) => {
    api.stream.mockResolvedValue(audioResponse())
    const id = crypto.randomUUID()
    onTestFinished(() => destroyPlayer(id))
    const screen = await renderAudio(<AudioBtn id={id} value="Read this answer" voice="alloy" />, {
      params,
      pathname,
    })
    await screen.getByRole('button', { name: 'Play', exact: true }).click()
    await expect.element(screen.getByRole('button', { name: 'Playing', exact: true })).toBeEnabled()
    await expect
      .poll(() => api.stream)
      .toHaveBeenCalledExactlyOnceWith(url, source, {
        message_id: id,
        streaming: true,
        voice: 'alloy',
        text: 'Read this answer',
      })
  },
)

it('plays and pauses native audio, then reuses the cached recording through its end', async () => {
  const id = crypto.randomUUID()
  const player = createNativePlayer(id)
  onTestFinished(() => player.destroy())
  api.stream.mockResolvedValue(audioResponse())
  const screen = await renderAudio(<AudioBtn id={id} value="Read this answer" voice="alloy" />)
  await screen.getByRole('button', { name: 'Play', exact: true }).click()
  const playing = screen.getByRole('button', { name: 'Playing', exact: true })
  await expect.element(playing).toBeEnabled()
  await expect.poll(() => player.audio.paused).toBe(false)
  await expect.poll(() => player.audio.currentTime).toBeGreaterThan(0)
  expect(player.audio.currentSrc).toMatch(/^blob:/)
  await playing.click()
  await expect.element(screen.getByRole('button', { name: 'Play', exact: true })).toBeEnabled()
  await expect.poll(() => player.audio.paused).toBe(true)
  await userEvent.keyboard('{Enter}')
  await expect.element(playing).toBeEnabled()
  await expect.poll(() => player.audio.paused).toBe(false)
  expect(api.stream).toHaveBeenCalledTimes(1)
  player.audio.currentTime = player.audio.duration - 0.05
  await expect.poll(() => player.audio.ended).toBe(true)
  await expect.element(screen.getByRole('button', { name: 'Play', exact: true })).toBeEnabled()
})

it('lets the listener retry a missing reply and plays the next audio response', async () => {
  const id = crypto.randomUUID()
  const player = createNativePlayer(id)
  onTestFinished(() => player.destroy())
  api.stream.mockResolvedValueOnce(Response.json(null)).mockResolvedValueOnce(audioResponse())
  const screen = await renderAudio(<AudioBtn id={id} value="Read this answer" />)
  const play = screen.getByRole('button', { name: 'Play', exact: true })
  await play.click()
  await expect.poll(() => api.stream).toHaveBeenCalledTimes(1)
  await expect.element(play).toBeEnabled()
  await expect.poll(() => player.audio.hasAttribute('src')).toBe(false)
  expect(player.audio.paused).toBe(true)
  expect(player.audio.currentTime).toBe(0)
  await play.click()
  await expect.poll(() => player.audio.currentTime).toBeGreaterThan(0)
  expect(api.stream).toHaveBeenCalledTimes(2)
})

it('returns from a failed HTTP load to an operable Play action and retries', async () => {
  const id = crypto.randomUUID()
  onTestFinished(() => destroyPlayer(id))
  api.stream
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockImplementationOnce(async () => audioResponse())
  const screen = await renderAudio(<AudioBtn id={id} value="Read this answer" />)
  const play = screen.getByRole('button', { name: 'Play', exact: true })
  await play.click()
  await expect.element(play).toBeEnabled()
  await play.click()
  await expect.element(screen.getByRole('button', { name: 'Playing', exact: true })).toBeEnabled()
})

it('keeps a synchronous cached-play notification when another control takes over the same message', async () => {
  const id = crypto.randomUUID()
  const player = createNativePlayer(id)
  onTestFinished(() => player.destroy())
  api.stream.mockResolvedValue(audioResponse())
  const screen = await renderAudio(
    <>
      <section aria-label="First control">
        <AudioBtn id={id} value="Read this answer" />
      </section>
      <section aria-label="Second control">
        <AudioBtn id={id} value="Read this answer" />
      </section>
    </>,
  )
  await screen
    .getByRole('region', { name: 'First control' })
    .getByRole('button', { name: 'Play', exact: true })
    .click()
  await expect
    .element(
      screen
        .getByRole('region', { name: 'First control' })
        .getByRole('button', { name: 'Playing', exact: true }),
    )
    .toBeEnabled()
  await expect.poll(() => player.audio.paused).toBe(false)
  await screen
    .getByRole('region', { name: 'Second control' })
    .getByRole('button', { name: 'Play', exact: true })
    .click()
  await expect
    .element(
      screen
        .getByRole('region', { name: 'Second control' })
        .getByRole('button', { name: 'Playing', exact: true }),
    )
    .toBeEnabled()
  expect(player.audio.paused).toBe(false)
  expect(api.stream).toHaveBeenCalledTimes(1)
})

it('renders dark-mode semantic panel surfaces and accessible icon contrast', async () => {
  onTestFinished(() => {
    document.documentElement.dataset.theme = 'light'
  })
  document.documentElement.dataset.theme = 'dark'

  const screen = await renderAudio(
    <div className="bg-background-body p-4">
      <AudioBtn id="dark-audio-btn" value="Read aloud in dark mode" />
    </div>,
  )

  const playButton = screen.getByRole('button', { name: 'Play', exact: true })
  await expect.element(playButton).toBeVisible()

  const buttonStyle = getComputedStyle(playButton.element())
  const iconEl = playButton.element().querySelector('span')!
  const iconColor = getComputedStyle(iconEl).color
  expect(buttonStyle.backgroundColor).not.toBe('rgb(255, 255, 255)')
  expect(iconColor).not.toBe('rgb(0, 0, 0)')

  const contrastResults = await axe.run(screen.container, {
    runOnly: { type: 'rule', values: ['color-contrast'] },
  })
  expect(contrastResults.violations).toEqual([])
})
