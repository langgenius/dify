import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { IconButton } from '../../icon-button'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '../index'

function ControlledCollapsible() {
  const [open, setOpen] = React.useState(true)
  return (
    <div className="flex flex-col items-start gap-3">
      <Button variant="secondary" onClick={() => setOpen(true)}>
        Reset disclosure
      </Button>
      <Collapsible open={open} onOpenChange={setOpen}>
        <CollapsibleTrigger>Recovery keys</CollapsibleTrigger>
        <CollapsiblePanel>
          <div>alien-bean-pasta</div>
        </CollapsiblePanel>
      </Collapsible>
    </div>
  )
}

describe('Collapsible', () => {
  it('toggles disclosure with Enter and Space while keeping focus on the trigger', async () => {
    const screen = await render(
      <Collapsible>
        <CollapsibleTrigger>Recovery keys</CollapsibleTrigger>
        <CollapsiblePanel>
          <div>alien-bean-pasta</div>
        </CollapsiblePanel>
      </Collapsible>,
    )

    const trigger = screen.getByRole('button', { name: 'Recovery keys' })
    await userEvent.tab()
    await expect.element(trigger).toHaveFocus()

    await userEvent.keyboard('{Enter}')
    await expect.element(trigger).toHaveAttribute('aria-expanded', 'true')
    await expect.element(screen.getByText('alien-bean-pasta')).toBeVisible()

    await userEvent.keyboard(' ')
    await expect.element(screen.getByText('alien-bean-pasta')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  })

  it('toggles disclosure when composed with a Button trigger', async () => {
    const screen = await render(
      <Collapsible>
        <CollapsibleTrigger render={<Button variant="secondary" />}>
          Advanced options
        </CollapsibleTrigger>
        <CollapsiblePanel>
          <p>Configure retry limits and response timeouts.</p>
        </CollapsiblePanel>
      </Collapsible>,
    )

    const trigger = screen.getByRole('button', { name: 'Advanced options' })
    await userEvent.click(trigger)
    await expect
      .element(screen.getByText('Configure retry limits and response timeouts.'))
      .toBeVisible()

    await userEvent.click(trigger)
    await expect
      .element(screen.getByText('Configure retry limits and response timeouts.'))
      .not.toBeInTheDocument()
  })

  it('preserves IconButton appearance and keyboard focus when used as a disclosure trigger', async () => {
    const screen = await render(
      <div className="flex items-start gap-4">
        <IconButton aria-label="Reference">
          <span aria-hidden className="i-ri-information-2-line size-4" />
        </IconButton>
        <Collapsible>
          <CollapsibleTrigger
            render={
              <IconButton aria-label="Details">
                <span aria-hidden className="i-ri-information-2-line size-4" />
              </IconButton>
            }
          />
          <CollapsiblePanel>Build details</CollapsiblePanel>
        </Collapsible>
      </div>,
    )
    const reference = screen.getByRole('button', { name: 'Reference' })
    const trigger = screen.getByRole('button', { name: 'Details', exact: true })
    const appearance = (element: Element) => {
      const style = getComputedStyle(element)
      return {
        width: style.width,
        height: style.height,
        padding: style.padding,
        borderRadius: style.borderRadius,
        color: style.color,
        backgroundColor: style.backgroundColor,
        boxShadow: style.boxShadow,
        outline: style.outline,
      }
    }

    await reference.hover()
    const idle = appearance(trigger.element())
    const hovered = appearance(reference.element())
    await trigger.hover()
    expect(appearance(reference.element())).toEqual(idle)
    expect(appearance(trigger.element())).toEqual(hovered)

    await reference.hover()
    await userEvent.tab()
    await expect.element(reference).toHaveFocus()
    const focused = appearance(reference.element())
    await trigger.hover()
    await userEvent.tab()
    await expect.element(trigger).toHaveFocus()
    expect(getComputedStyle(trigger.element()).outlineStyle).toBe('solid')
    expect(appearance(trigger.element())).toEqual(focused)
    await userEvent.keyboard('{Enter}')
    await expect.element(screen.getByText('Build details')).toBeVisible()

    await userEvent.keyboard(' ')
    await expect.element(screen.getByText('Build details')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  })

  it('synchronizes controlled open state with external actions', async () => {
    const screen = await render(<ControlledCollapsible />)

    await expect.element(screen.getByText('alien-bean-pasta')).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Recovery keys' }))
    await expect.element(screen.getByText('alien-bean-pasta')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Reset disclosure' }))
    await expect.element(screen.getByText('alien-bean-pasta')).toBeVisible()
  })

  it('prevents toggling when disabled', async () => {
    const screen = await render(
      <Collapsible disabled>
        <CollapsibleTrigger render={<Button variant="secondary" />}>
          Unavailable options
        </CollapsibleTrigger>
        <CollapsiblePanel>These options are not available.</CollapsiblePanel>
      </Collapsible>,
    )

    const trigger = screen.getByRole('button', { name: 'Unavailable options' })
    await expect.element(trigger).toBeDisabled()
    await expect.element(trigger).toHaveAttribute('aria-expanded', 'false')
    await expect
      .element(screen.getByText('These options are not available.'))
      .not.toBeInTheDocument()
  })

  it('keeps panel content mounted when keepMounted is enabled', async () => {
    const screen = await render(
      <Collapsible>
        <CollapsibleTrigger>Recovery keys</CollapsibleTrigger>
        <CollapsiblePanel keepMounted>
          <div>alien-bean-pasta</div>
        </CollapsiblePanel>
      </Collapsible>,
    )

    await expect.element(screen.getByText('alien-bean-pasta')).not.toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Recovery keys' }))
    await expect.element(screen.getByText('alien-bean-pasta')).toBeVisible()

    await userEvent.click(screen.getByRole('button', { name: 'Recovery keys' }))
    await expect.element(screen.getByText('alien-bean-pasta')).not.toBeVisible()
  })

  it('allows independent collapsible sections to open simultaneously', async () => {
    const sections = [
      { title: 'Model routing', description: 'Fallback model enabled.' },
      { title: 'Knowledge access', description: 'Retrieval is limited to approved datasets.' },
      { title: 'Observability', description: 'Request logs stay available for debugging.' },
    ]

    const screen = await render(
      <div>
        {sections.map((section) => (
          <Collapsible key={section.title}>
            <h3>
              <CollapsibleTrigger>{section.title}</CollapsibleTrigger>
            </h3>
            <CollapsiblePanel>
              <p>{section.description}</p>
            </CollapsiblePanel>
          </Collapsible>
        ))}
      </div>,
    )

    for (const { title } of sections) {
      await userEvent.click(screen.getByRole('button', { name: title }))
    }
    for (const { description } of sections) {
      await expect.element(screen.getByText(description)).toBeVisible()
    }
  })

  describe('accessibility', () => {
    it('has no axe violations across open, closed, button, and disabled states in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex w-72 flex-col gap-3">
          <Collapsible defaultOpen>
            <CollapsibleTrigger className="flex min-h-8 w-full items-center justify-between px-2.5 system-sm-medium text-text-primary">
              Open section
            </CollapsibleTrigger>
            <CollapsiblePanel className="px-2.5 py-1 system-sm-regular text-text-secondary">
              Visible panel details
            </CollapsiblePanel>
          </Collapsible>

          <Collapsible>
            <CollapsibleTrigger render={<Button variant="secondary" />}>
              Closed section
            </CollapsibleTrigger>
            <CollapsiblePanel className="system-sm-regular text-text-secondary">
              Hidden panel details
            </CollapsiblePanel>
          </Collapsible>

          <Collapsible disabled>
            <CollapsibleTrigger render={<Button variant="secondary" />}>
              Disabled section
            </CollapsibleTrigger>
            <CollapsiblePanel>Unavailable</CollapsiblePanel>
          </Collapsible>
        </div>
      ))
    })
  })
})
