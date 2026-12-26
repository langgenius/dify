import axe from 'axe-core'
import { page, userEvent } from 'vite-plus/test/browser'
import { createDeferred } from '@/test/deferred'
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
  const screen = await renderAudio(
    <AudioBtn value="Try this voice" voice="alloy" variant="audition" />,
    {
      params: { agentId },
      pathname: `/agents/${agentId}/configure`,
    },
  )
  const play = screen.getByRole('button', { name: 'Play', exact: true })
  await expect.element(play).toBeVisible()
  const idleBox = play.element().getBoundingClientRect()
  await play.click()
  const pause = screen.getByRole('button', { name: 'Pause', exact: true })
  await expect.element(pause).toBeEnabled()
  // Audition button keeps stable dimensions between idle and active states (no layout shift).
  const playingBox = pause.element().getBoundingClientRect()
  expect(playingBox.width).toBe(idleBox.width)
  expect(playingBox.height).toBe(idleBox.height)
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
  async ({ params, pathname, url, source, route }) => {
    api.stream.mockResolvedValue(audioResponse())
    const id = `audio-route-${route}`
    onTestFinished(() => destroyPlayer(id))
    const screen = await renderAudio(<AudioBtn id={id} value="Read this answer" voice="alloy" />, {
      params,
      pathname,
    })
    const play = screen.getByRole('button', { name: 'Play', exact: true })
    await play.click()
    await expect.element(screen.getByRole('button', { name: 'Pause', exact: true })).toBeEnabled()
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
  const id = 'audio-playback'
  const player = createNativePlayer(id)
  onTestFinished(() => player.destroy())
  api.stream.mockResolvedValue(audioResponse())
  const screen = await renderAudio(<AudioBtn id={id} value="Read this answer" voice="alloy" />)
  const play = screen.getByRole('button', { name: 'Play', exact: true })
  await play.hover()
  await expect.element(screen.getByText('Play', { exact: true })).toBeVisible()
  await play.click()
  const pause = screen.getByRole('button', { name: 'Pause', exact: true })
  await expect.element(pause).toBeEnabled()
  await expect.poll(() => player.audio.paused).toBe(false)
  await expect.poll(() => player.audio.currentTime).toBeGreaterThan(0)
  expect(player.audio.currentSrc).toMatch(/^blob:/)
  await pause.click()
  await expect.element(screen.getByRole('button', { name: 'Play', exact: true })).toBeEnabled()
  await expect.poll(() => player.audio.paused).toBe(true)
  await userEvent.keyboard('{Enter}')
  await expect.element(pause).toBeEnabled()
  await expect.poll(() => player.audio.paused).toBe(false)
  expect(api.stream).toHaveBeenCalledTimes(1)
  player.audio.currentTime = player.audio.duration - 0.05
  await expect.poll(() => player.audio.ended).toBe(true)
  await expect.element(screen.getByRole('button', { name: 'Play', exact: true })).toBeEnabled()
})

it('keeps keyboard focus and prevents duplicate requests while loading audio', async () => {
  // Disable MSE so playback waits for the HTTP response and stays observable in the loading state.
  // Omit `id` (matching saved-items and audition) so AudioPlayerManager cannot deduplicate by message ID
  // and the component's own loading guard is what prevents a second request.
  const mseSpy = vi.spyOn(window.MediaSource, 'isTypeSupported').mockReturnValue(false)
  onTestFinished(() => mseSpy.mockRestore())
  onTestFinished(() => destroyPlayer())
  const pending = createDeferred<Response>()
  api.stream.mockReturnValue(pending.promise)
  const screen = await renderAudio(<AudioBtn value="Read this answer" voice="alloy" />)
  const play = screen.getByRole('button', { name: 'Play', exact: true })
  await expect.element(play).toBeVisible()
  const idleBox = play.element().getBoundingClientRect()
  await play.click()
  const loading = screen.getByRole('button', { name: 'Loading', exact: true })
  await expect.element(loading).toHaveAttribute('aria-disabled', 'true')
  await expect.element(loading).toHaveFocus()
  const loadingBox = loading.element().getBoundingClientRect()
  expect(loadingBox.width).toBe(idleBox.width)
  expect(loadingBox.height).toBe(idleBox.height)
  await userEvent.keyboard('{Enter}')
  expect(api.stream).toHaveBeenCalledTimes(1)
  pending.resolve(audioResponse())
  const pause = screen.getByRole('button', { name: 'Pause', exact: true })
  await expect.element(pause).toBeEnabled()
  await expect.element(pause).toHaveFocus()
})

it('stays operable when loadeddata fires after pausing playback', async () => {
  const id = 'audio-pause-before-loaded'
  const player = createNativePlayer(id)
  onTestFinished(() => player.destroy())
  api.stream.mockResolvedValue(audioResponse())
  const screen = await renderAudio(<AudioBtn id={id} value="Read this answer" voice="alloy" />)
  await screen.getByRole('button', { name: 'Play', exact: true }).click()
  const pause = screen.getByRole('button', { name: 'Pause', exact: true })
  await expect.element(pause).toBeEnabled()
  await pause.click()
  const play = screen.getByRole('button', { name: 'Play', exact: true })
  await expect.element(play).toBeEnabled()
  player.audio.dispatchEvent(new Event('loadeddata'))
  await expect.element(play).toBeEnabled()
})

it('lets the listener retry a missing reply and plays the next audio response', async () => {
  const id = 'audio-missing-reply'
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

it('recovers from a failed HTTP load with focus intact and retries from the keyboard', async () => {
  const id = 'audio-failed-load'
  onTestFinished(() => destroyPlayer(id))
  api.stream
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockImplementationOnce(async () => audioResponse())
  const screen = await renderAudio(<AudioBtn id={id} value="Read this answer" />)
  const play = screen.getByRole('button', { name: 'Play', exact: true })
  await play.click()
  await expect.element(play).toBeEnabled()
  await expect.element(play).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(screen.getByRole('button', { name: 'Pause', exact: true })).toBeEnabled()
})

it('keeps a synchronous cached-play notification when another control takes over the same message', async () => {
  const id = 'audio-shared-playback'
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
        .getByRole('button', { name: 'Pause', exact: true }),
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
        .getByRole('button', { name: 'Pause', exact: true }),
    )
    .toBeEnabled()
  expect(player.audio.paused).toBe(false)
  expect(api.stream).toHaveBeenCalledTimes(1)
})

it.each(['default', 'audition'] as const)(
  'renders dark-mode semantic surfaces and accessible contrast for the %s variant',
  async (variant) => {
    onTestFinished(() => {
      document.documentElement.dataset.theme = 'light'
    })
    document.documentElement.dataset.theme = 'dark'

    const screen = await renderAudio(
      <div className="bg-background-body p-4">
        <AudioBtn
          id={`dark-audio-btn-${variant}`}
          value="Read aloud in dark mode"
          variant={variant}
        />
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
  },
)
