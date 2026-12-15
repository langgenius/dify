import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { Alert, AlertActions, AlertClose, AlertDescription, AlertTitle } from '../index'

function DismissibleAlert() {
  const [visible, setVisible] = React.useState(true)

  if (!visible) return <Button onClick={() => setVisible(true)}>Show again</Button>

  return (
    <Alert type="info">
      <AlertTitle>
        This is a sample app with limited trial messages. To keep using it, create your own copy.
      </AlertTitle>
      <AlertClose aria-label="Dismiss" onClick={() => setVisible(false)} />
    </Alert>
  )
}

describe('Alert', () => {
  it('interrupts only for errors by default', async () => {
    const screen = await render(
      <div>
        <Alert type="error">
          <AlertTitle>Could not save the connection.</AlertTitle>
        </Alert>
        <Alert type="warning">
          <AlertTitle>This connection was updated by someone else.</AlertTitle>
        </Alert>
      </div>,
    )

    await expect
      .element(screen.getByRole('alert'))
      .toHaveTextContent('Could not save the connection.')
    await expect
      .element(screen.getByRole('status'))
      .toHaveTextContent('This connection was updated by someone else.')
  })

  it('lets a static banner opt out of the live region', async () => {
    const screen = await render(
      <Alert type="error" role="note">
        <AlertTitle>Unavailable</AlertTitle>
      </Alert>,
    )

    await expect.element(screen.getByRole('note')).toHaveTextContent('Unavailable')
    expect(screen.container.querySelector('[role="alert"]')).toBeNull()
  })

  it('calls onClick on AlertClose so the caller can dismiss the alert', async () => {
    const screen = await render(<DismissibleAlert />)

    await expect.element(screen.getByRole('status')).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    await expect.element(screen.getByRole('status')).not.toBeInTheDocument()
  })

  it('mirrors the background halo gradient direction in RTL', async () => {
    const screen = await render(
      <div>
        <div dir="ltr">
          <Alert type="info">
            <AlertTitle>LTR alert</AlertTitle>
          </Alert>
        </div>
        <div dir="rtl">
          <Alert type="info">
            <AlertTitle>RTL alert</AlertTitle>
          </Alert>
        </div>
      </div>,
    )

    const [ltrAlert, rtlAlert] = screen.getByRole('status').elements()
    const ltrHalo = ltrAlert!.querySelector<HTMLElement>('[aria-hidden="true"]')!
    const rtlHalo = rtlAlert!.querySelector<HTMLElement>('[aria-hidden="true"]')!

    expect(getComputedStyle(ltrHalo).backgroundImage).toContain('108deg')
    expect(getComputedStyle(rtlHalo).backgroundImage).toContain('252deg')
  })

  describe('accessibility', () => {
    it('has no axe violations across all alert types, descriptions, actions, and close button in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex w-[360px] flex-col gap-3">
          <Alert type="info">
            <AlertTitle>Some logs in this time range may have been archived.</AlertTitle>
            <AlertClose aria-label="Dismiss info alert" onClick={() => {}} />
          </Alert>
          <Alert type="success">
            <AlertTitle>The connection is ready.</AlertTitle>
          </Alert>
          <Alert type="warning">
            <AlertTitle>Current draft will be overwritten.</AlertTitle>
            <AlertDescription>Export the workflow as a backup before importing.</AlertDescription>
            <AlertActions>
              <Button size="small" variant="primary">
                Backup current draft
              </Button>
              <Button size="small">Import anyway</Button>
            </AlertActions>
          </Alert>
          <Alert type="error">
            <AlertTitle>Could not save the connection.</AlertTitle>
          </Alert>
        </div>
      ))
    })
  })
})
