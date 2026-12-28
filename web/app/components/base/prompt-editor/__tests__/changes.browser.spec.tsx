import { cdp, page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import PromptEditor from '../index'

async function renderPrompt() {
  const onChange = vi.fn()
  const editor = (value: string) => (
    <EventEmitterContextProvider>
      <PromptEditor aria-label="System prompt" value={value} onChange={onChange} batchChanges />
      <button type="button">Preview</button>
    </EventEmitterContextProvider>
  )
  const view = await render(editor(''))
  const prompt = page.getByRole('textbox', { name: 'System prompt' })
  await prompt.click()
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
  onTestFinished(() => {
    vi.useRealTimers()
  })
  return { prompt, onChange, view, setValue: (value: string) => view.rerender(editor(value)) }
}

it('keeps intermediate composition text local and publishes the committed prompt', async () => {
  const { prompt, onChange } = await renderPrompt()
  for (const text of ['sh', 'shu', 'shuru']) {
    await cdp().send('Input.imeSetComposition', {
      text,
      selectionStart: text.length,
      selectionEnd: text.length,
    })
    await expect.poll(() => prompt.element().textContent).toContain(text)
    vi.advanceTimersByTime(250)
    expect(onChange).not.toHaveBeenCalled()
  }
  await cdp().send('Input.insertText', { text: '输入' })
  await expect.element(prompt).toHaveTextContent('输入')
  vi.advanceTimersByTime(250)
  expect(onChange).toHaveBeenCalledExactlyOnceWith('输入')
})

it('waits for the committed text when a batch ends during composition', async () => {
  const { prompt, onChange } = await renderPrompt()
  await userEvent.keyboard('A')
  await cdp().send('Input.imeSetComposition', { text: 'zi', selectionStart: 2, selectionEnd: 2 })
  await expect.poll(() => prompt.element().textContent).toContain('zi')
  vi.advanceTimersByTime(250)
  expect(onChange).not.toHaveBeenCalled()
  await cdp().send('Input.insertText', { text: '字' })
  await expect.element(prompt).toHaveTextContent('A字')
  expect(onChange).toHaveBeenCalledExactlyOnceWith('A字')
})

it('does not overwrite a replacement prompt with a pending local edit', async () => {
  const { prompt, onChange, setValue } = await renderPrompt()
  await userEvent.keyboard('local')
  await setValue('remote')
  await expect.element(prompt).toHaveTextContent('remote')
  vi.advanceTimersByTime(250)
  expect(onChange).not.toHaveBeenCalled()
})

it('batches continuous typing while showing each edit and flushes the last change on blur', async () => {
  const { prompt, onChange } = await renderPrompt()
  await userEvent.keyboard('abc')
  await expect.element(prompt).toHaveTextContent('abc')
  vi.advanceTimersByTime(200)
  await userEvent.keyboard('de')
  expect(onChange).not.toHaveBeenCalled()
  vi.advanceTimersByTime(50)
  expect(onChange).toHaveBeenCalledExactlyOnceWith('abcde')
  await userEvent.keyboard('f')
  await page.getByRole('button', { name: 'Preview' }).click()
  expect(onChange).toHaveBeenLastCalledWith('abcdef')
  vi.advanceTimersByTime(250)
  expect(onChange).toHaveBeenCalledTimes(2)
})

it('flushes pending edits once when the prompt unmounts without losing focus first', async () => {
  const { onChange, view } = await renderPrompt()
  await userEvent.keyboard('latest')
  await view.unmount()
  vi.advanceTimersByTime(250)
  expect(onChange).toHaveBeenCalledExactlyOnceWith('latest')
})
