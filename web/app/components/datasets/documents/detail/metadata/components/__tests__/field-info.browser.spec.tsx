import axe from 'axe-core'
import { useState } from 'react'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import FieldInfo from '../field-info'

function EditableTextareaField({ initialValue }: { initialValue: string }) {
  const [value, setValue] = useState(initialValue)
  return (
    <div className="w-96 p-4">
      <FieldInfo label="Abstract" value={value} showEdit inputType="textarea" onUpdate={setValue} />
    </div>
  )
}

it('renders editable metadata textarea and select controls with dark-mode semantic tokens', async () => {
  onTestFinished(() => {
    document.documentElement.dataset.theme = 'light'
  })
  document.documentElement.dataset.theme = 'dark'

  const screen = await render(
    <div className="w-96 bg-background-body p-4">
      <FieldInfo
        label="Summary"
        value="Detailed metadata description"
        showEdit
        inputType="textarea"
      />
      <FieldInfo
        label="Language"
        value="en"
        showEdit
        inputType="select"
        selectOptions={[
          { value: 'en', name: 'English' },
          { value: 'fr', name: 'French' },
        ]}
      />
    </div>,
  )

  const textarea = screen.getByRole('textbox', { name: 'Summary' })
  const select = screen.getByRole('combobox', { name: 'Language' })
  await expect.element(textarea).toBeVisible()
  await expect.element(select).toBeVisible()

  expect(getComputedStyle(textarea.element()).backgroundColor).not.toBe('rgb(255, 255, 255)')
  expect(getComputedStyle(select.element()).backgroundColor).not.toBe('rgb(255, 255, 255)')
  expect(getComputedStyle(select.element()).color).not.toBe('rgb(0, 0, 0)')

  const contrastResults = await axe.run(screen.container, {
    runOnly: { type: 'rule', values: ['color-contrast'] },
  })
  expect(contrastResults.violations).toEqual([])
})

it('grows the editable metadata textarea with content and scrolls past its max height', async () => {
  const screen = await render(<EditableTextareaField initialValue="Line 1" />)
  const textarea = screen.getByRole('textbox', { name: 'Abstract' })
  await expect.element(textarea).toBeVisible()

  const singleLineHeight = textarea.element().getBoundingClientRect().height

  await userEvent.fill(textarea, 'Line 1\nLine 2\nLine 3\nLine 4')
  await expect.element(textarea).toHaveValue('Line 1\nLine 2\nLine 3\nLine 4')
  const multiLineEl = textarea.element()
  const multiLineHeight = multiLineEl.getBoundingClientRect().height
  expect(multiLineHeight).toBeGreaterThan(singleLineHeight)
  expect(multiLineEl.scrollHeight).toBeLessThanOrEqual(multiLineEl.clientHeight)

  const longText = Array.from({ length: 10 }, (_, i) => `Paragraph line ${i + 1}`).join('\n')
  await userEvent.fill(textarea, longText)
  await expect.element(textarea).toHaveValue(longText)
  const cappedEl = textarea.element()
  expect(cappedEl.getBoundingClientRect().height).toBeGreaterThanOrEqual(multiLineHeight)
  expect(cappedEl.scrollHeight).toBeGreaterThan(cappedEl.clientHeight)
})
