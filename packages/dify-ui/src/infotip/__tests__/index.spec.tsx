import * as React from 'react'
import * as ReactDOM from 'react-dom'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { Infotip, InfotipContent, InfotipTitle, InfotipTrigger } from '..'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'

describe('Infotip composition', () => {
  it('preserves caller handlers and prevents an enclosing action from firing', async () => {
    const parentClick = vi.fn()
    const triggerClick = vi.fn()
    const triggerRef = React.createRef<HTMLButtonElement>()
    const screen = await render(
      <button type="button" onClick={parentClick}>
        Parent action
        {ReactDOM.createPortal(
          <Infotip>
            <InfotipTrigger aria-label="Details" onClick={triggerClick} ref={triggerRef} />
            <InfotipContent aria-label="Details">Explanation</InfotipContent>
          </Infotip>,
          document.body,
        )}
      </button>,
    )
    await screen.getByRole('button', { name: 'Details' }).click()
    await expect
      .element(screen.getByRole('dialog', { name: 'Details' }))
      .toHaveTextContent('Explanation')
    expect(triggerRef.current?.tagName).toBe('BUTTON')
    expect(triggerClick).toHaveBeenCalledOnce()
    expect(parentClick).not.toHaveBeenCalled()
  })

  it('lets a caller cancel opening without losing trigger event composition', async () => {
    const onOpenChange = vi.fn()
    const screen = await render(
      <Infotip onOpenChange={onOpenChange}>
        <InfotipTrigger
          aria-label="Unavailable details"
          openOnHover={false}
          onClick={(event) => event.preventBaseUIHandler()}
        />
        <InfotipContent aria-label="Details">Explanation</InfotipContent>
      </Infotip>,
    )
    await screen.getByRole('button', { name: 'Unavailable details' }).click()
    expect(onOpenChange).not.toHaveBeenCalled()
  })

  it.each([
    ['sm', 12, 12],
    ['md', 16, 14],
    ['lg', 16, 16],
  ] as const)(
    'keeps the %s layout box while accepting a 24px pointer target',
    async (size, box, icon) => {
      const screen = await render(
        <div className="p-6">
          <Infotip>
            <InfotipTrigger aria-label="Details" size={size} openOnHover={false} />
            <InfotipContent aria-label="Details">Explanation</InfotipContent>
          </Infotip>
        </div>,
      )
      const trigger = screen.getByRole('button', { name: 'Details' }).element()
      const rect = trigger.getBoundingClientRect()
      expect(rect.width).toBe(box)
      expect(rect.height).toBe(box)
      expect(trigger.firstElementChild?.getBoundingClientRect().width).toBe(icon)

      const target = getComputedStyle(trigger, '::before')
      expect(target.width).toBe('24px')
      expect(target.height).toBe('24px')

      const edge = document.elementFromPoint(rect.left - (24 - box) / 2 + 1, rect.top + box / 2)
      expect(edge).toBe(trigger)
    },
  )

  it('keeps the pointer target when a caller positions the trigger absolutely', async () => {
    const screen = await render(
      <div className="relative m-6 h-8 w-32">
        <Infotip>
          <InfotipTrigger
            aria-label="Details"
            className="absolute inset-e-1 top-1/2 -translate-y-1/2"
            openOnHover={false}
          />
          <InfotipContent aria-label="Details">Explanation</InfotipContent>
        </Infotip>
      </div>,
    )
    const trigger = screen.getByRole('button', { name: 'Details' }).element()
    expect(getComputedStyle(trigger).position).toBe('absolute')
    const rect = trigger.getBoundingClientRect()
    expect(document.elementFromPoint(rect.right + 3, rect.top + rect.height / 2)).toBe(trigger)
    expect(document.elementFromPoint(rect.left + rect.width / 2, rect.top - 3)).toBe(trigger)
  })
})

describe('Infotip interactions', () => {
  it('opens on hover, stays visible while hovering the popup, and closes on Escape', async () => {
    function ProcessingHint() {
      const labelId = React.useId()
      return (
        <div className="flex items-center gap-1 p-16 text-text-secondary">
          <span id={labelId}>Document processing</span>
          <Infotip>
            <InfotipTrigger aria-labelledby={labelId} delay={0} />
            <InfotipContent aria-labelledby={labelId}>
              Documents are processed in the order they are received.
            </InfotipContent>
          </Infotip>
        </div>
      )
    }

    const screen = await render(<ProcessingHint />)
    const trigger = screen.getByRole('button', { name: 'Document processing' })

    await trigger.hover()
    const popup = screen.getByRole('dialog', { name: 'Document processing' })
    await expect.element(popup).toBeVisible()

    await popup.hover()
    await expect.element(popup).toBeVisible()

    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  })

  it('opens with Enter, focuses an interactive link inside content, and restores focus on Escape', async () => {
    const screen = await render(
      <div className="p-16">
        <Infotip>
          <InfotipTrigger aria-label="Agent instructions" iconVariant="information" />
          <InfotipContent aria-label="Agent instructions" className="w-60">
            Describe the agent’s task.{' '}
            <a href="https://docs.dify.ai" className="text-text-accent underline">
              Read the documentation
            </a>
          </InfotipContent>
        </Infotip>
      </div>,
    )

    const trigger = screen.getByRole('button', { name: 'Agent instructions' })
    trigger.element().focus()
    await userEvent.keyboard('{Enter}')

    const popup = screen.getByRole('dialog', { name: 'Agent instructions' })
    await expect.element(popup).toBeVisible()
    await expect.element(popup.getByRole('link', { name: 'Read the documentation' })).toHaveFocus()

    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
    await expect.element(trigger).toHaveFocus()
  })

  it('supports controlled open state driven by an external trigger and closed with Escape', async () => {
    function ControlledExample() {
      const [open, setOpen] = React.useState(false)
      return (
        <div className="flex items-center gap-3 p-16">
          <Button onClick={() => setOpen(true)}>Show explanation</Button>
          <Infotip open={open} onOpenChange={setOpen}>
            <InfotipTrigger aria-label="Processing error" iconVariant="warning" />
            <InfotipContent aria-label="Processing error">
              The file could not be processed. Review its contents before trying again.
            </InfotipContent>
          </Infotip>
        </div>
      )
    }

    const screen = await render(<ControlledExample />)
    await screen.getByRole('button', { name: 'Show explanation' }).click()
    await expect.element(screen.getByRole('dialog', { name: 'Processing error' })).toBeVisible()

    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  })
})

describe('accessibility', () => {
  it('should have no violations in light and dark themes when open', async () => {
    await expectA11yThemes({
      render: () => (
        <div className="flex items-center gap-4 p-16">
          <Infotip defaultOpen>
            <InfotipTrigger aria-label="Processing priority" />
            <InfotipContent>
              <InfotipTitle>Processing priority</InfotipTitle>
              <p>
                Priority determines which documents are processed first.{' '}
                <a href="https://docs.dify.ai" className="text-text-accent underline">
                  Read the documentation
                </a>
              </p>
            </InfotipContent>
          </Infotip>
        </div>
      ),
      play: async ({ screen }) => {
        await expect
          .element(screen.getByRole('dialog', { name: 'Processing priority' }))
          .toBeVisible()
      },
    })
  })
})
