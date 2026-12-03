import axe from 'axe-core'
import { render } from 'vitest-browser-react'
import FieldInfo from '../field-info'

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
