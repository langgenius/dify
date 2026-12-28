import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Checkbox } from '../../checkbox'
import { CheckboxGroup } from '../../checkbox-group'
import { Field, FieldItem, FieldLabel } from '../../field'
import { Fieldset, FieldsetLegend } from '../index'

describe('Fieldset', () => {
  it('exposes group semantics named by FieldsetLegend when composed with CheckboxGroup', async () => {
    const screen = await render(
      <Field name="scopes" className="w-80">
        <Fieldset render={<CheckboxGroup defaultValue={['read']} />}>
          <FieldsetLegend>Scopes</FieldsetLegend>
          <div className="grid gap-2">
            <FieldItem>
              <FieldLabel className="flex items-center gap-2">
                <Checkbox value="read" />
                Read
              </FieldLabel>
            </FieldItem>
            <FieldItem>
              <FieldLabel className="flex items-center gap-2">
                <Checkbox value="write" />
                Write
              </FieldLabel>
            </FieldItem>
          </div>
        </Fieldset>
      </Field>,
    )

    await expect.element(screen.getByRole('group', { name: 'Scopes' })).toBeInTheDocument()
    await expect
      .element(screen.getByRole('checkbox', { name: 'Read' }))
      .toHaveAttribute('aria-checked', 'true')
    await expect
      .element(screen.getByRole('checkbox', { name: 'Write' }))
      .toHaveAttribute('aria-checked', 'false')
  })

  describe('accessibility', () => {
    it('has no axe violations across light and dark themes', async () => {
      await expectA11yThemes(() => (
        <Field name="scopes" className="w-80">
          <Fieldset render={<CheckboxGroup defaultValue={['read']} />}>
            <FieldsetLegend>Scopes</FieldsetLegend>
            <div className="grid gap-2">
              <FieldItem>
                <FieldLabel className="flex items-center gap-2">
                  <Checkbox value="read" />
                  Read
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2">
                  <Checkbox value="write" />
                  Write
                </FieldLabel>
              </FieldItem>
              <FieldItem>
                <FieldLabel className="flex items-center gap-2">
                  <Checkbox value="admin" />
                  Admin
                </FieldLabel>
              </FieldItem>
            </div>
          </Fieldset>
        </Field>
      ))
    })
  })
})
