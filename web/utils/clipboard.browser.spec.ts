import { page } from 'vite-plus/test/browser'
import { writeTextToClipboard } from './clipboard'

let copyButton: HTMLButtonElement

beforeEach(() => {
  copyButton = document.createElement('button')
  copyButton.type = 'button'
  copyButton.textContent = 'Copy tool name'
  document.body.appendChild(copyButton)
  vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(
    new DOMException('Clipboard access denied', 'NotAllowedError'),
  )
})

afterEach(() => {
  copyButton.remove()
  vi.restoreAllMocks()
})

it.each([
  { outcome: 'success', expectedError: undefined },
  { outcome: 'failure', expectedError: new Error('document.execCommand failed') },
  { outcome: 'exception', expectedError: new Error('Copy denied') },
] as const)(
  'retains action focus after the legacy copy reports $outcome',
  async ({ outcome, expectedError }) => {
    const copy = vi.spyOn(document, 'execCommand').mockImplementation(() => {
      if (outcome === 'exception') throw new Error('Copy denied')
      return outcome === 'success'
    })
    const completed = new Promise<unknown>((resolve) => {
      copyButton.addEventListener('click', () => {
        void writeTextToClipboard('search_tool').then(
          () => resolve(undefined),
          (error: unknown) => resolve(error),
        )
      })
    })

    const action = page.getByRole('button', { name: 'Copy tool name' })
    await action.click()
    const error = await completed

    expect(error).toEqual(expectedError)
    expect(copy).toHaveBeenCalledExactlyOnceWith('copy')
    await expect.element(action).toHaveFocus()
    await expect.element(page.getByRole('textbox')).not.toBeInTheDocument()
  },
)
