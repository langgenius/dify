import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Checkbox } from '../../checkbox'
import { Field, FieldDescription, FieldItem, FieldLabel } from '../../field'
import { Fieldset, FieldsetLegend } from '../../fieldset'
import { CheckboxGroup } from '../index'

describe('CheckboxGroup', () => {
  it('should manage selected values and parent mixed state', async () => {
    function PermissionsDemo() {
      const [value, setValue] = React.useState(['read'])

      return (
        <CheckboxGroup value={value} onValueChange={setValue} allValues={['read', 'write']}>
          <Checkbox parent aria-label="All permissions" />
          <label>
            <Checkbox value="read" />
            Read
          </label>
          <label>
            <Checkbox value="write" />
            Write
          </label>
        </CheckboxGroup>
      )
    }

    const screen = await render(<PermissionsDemo />)
    const parent = screen.getByRole('checkbox', { name: 'All permissions' })
    const write = screen.getByRole('checkbox', { name: 'Write' })

    await expect.element(parent).toHaveAttribute('aria-checked', 'mixed')
    await expect.element(parent).toHaveAttribute('data-indeterminate', '')
    await expect.element(write).toHaveAttribute('aria-checked', 'false')

    await parent.click()

    await vi.waitFor(async () => {
      await expect.element(parent).toHaveAttribute('aria-checked', 'true')
      await expect.element(write).toHaveAttribute('aria-checked', 'true')
    })
  })

  it('should compose with Dify UI Field and Fieldset without losing labels', async () => {
    const onValueChange = vi.fn()
    const screen = await render(
      <Field name="features">
        <Fieldset render={<CheckboxGroup value={['search']} onValueChange={onValueChange} />}>
          <FieldsetLegend>Features</FieldsetLegend>
          <FieldItem>
            <FieldLabel>
              <Checkbox value="search" />
              Search
            </FieldLabel>
          </FieldItem>
          <FieldItem>
            <FieldLabel>
              <Checkbox value="analytics" />
              Analytics
            </FieldLabel>
          </FieldItem>
        </Fieldset>
      </Field>,
    )

    const analytics = screen.getByRole('checkbox', { name: 'Analytics' })
    await expect.element(analytics).toHaveAttribute('aria-checked', 'false')

    await analytics.click()

    expect(onValueChange).toHaveBeenCalledTimes(1)
    expect(onValueChange.mock.calls[0]?.[0]).toEqual(['search', 'analytics'])
  })

  describe('accessibility', () => {
    it('has no axe violations with parent select-all and Fieldset composition across light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="grid w-80 gap-4">
          <CheckboxGroup
            aria-labelledby="docs-group-label"
            defaultValue={['doc-1']}
            allValues={['doc-1', 'doc-2']}
            className="flex flex-col gap-2"
          >
            <label
              id="docs-group-label"
              className="flex items-center gap-2 system-sm-medium text-text-secondary"
            >
              <Checkbox parent />
              Current page documents
            </label>
            <label className="flex items-center gap-2 ps-6 system-sm-medium text-text-secondary">
              <Checkbox value="doc-1" />
              onboarding-guide.pdf
            </label>
            <label className="flex items-center gap-2 ps-6 system-sm-medium text-text-secondary">
              <Checkbox value="doc-2" />
              pricing-faq.md
            </label>
          </CheckboxGroup>
          <Field name="allowed_file_types">
            <FieldDescription>Choose the file types to allow.</FieldDescription>
            <Fieldset render={<CheckboxGroup defaultValue={['markdown']} className="grid gap-2" />}>
              <FieldsetLegend>Allowed file types</FieldsetLegend>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2">
                  <Checkbox value="markdown" />
                  Markdown
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2">
                  <Checkbox value="pdf" />
                  PDF
                </FieldLabel>
              </FieldItem>
            </Fieldset>
          </Field>
        </div>
      ))
    })
  })
})
