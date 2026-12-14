import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AccessPointUrl } from '@/app/components/base/access-point/url'
import { render } from '@/test/console/render'

const endpointProps = {
  label: 'Access URL',
  unavailableLabel: 'FAILED',
  value: 'https://example.test/access',
}

describe('AccessPointUrl', () => {
  it('keeps a disabled endpoint visible without marking it unavailable', () => {
    render(<AccessPointUrl {...endpointProps} enabled={false} showOpen openLabel="Open" />)

    expect(screen.getByText(endpointProps.value)).toBeInTheDocument()
    expect(screen.queryByText(endpointProps.unavailableLabel)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Open' })).toBeDisabled()
  })

  it('exposes an available endpoint as an external link', () => {
    render(
      <AccessPointUrl
        {...endpointProps}
        enabled
        showOpen
        openLabel="Open"
        openUrl={endpointProps.value}
      />,
    )

    const openLink = screen.getByRole('link', { name: 'Open' })
    expect(openLink).toHaveAttribute('href', endpointProps.value)
    expect(openLink).toHaveAttribute('target', '_blank')
    expect(openLink).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('explains why the open action is disabled', async () => {
    const user = userEvent.setup()
    render(
      <AccessPointUrl
        {...endpointProps}
        enabled={false}
        showOpen
        openLabel="Open"
        openDisabledReason="Publish first"
      />,
    )

    await user.hover(screen.getByRole('button', { name: 'Open' }))
    expect(await screen.findByText('Publish first')).toBeVisible()
  })

  it('shows an unavailable endpoint without replacing it with a loading skeleton', () => {
    render(<AccessPointUrl {...endpointProps} enabled={false} unavailable />)

    expect(screen.getByText(endpointProps.unavailableLabel)).toBeInTheDocument()
    expect(screen.getByText(endpointProps.value)).toBeInTheDocument()
  })

  it('shows loading independently from the unavailable state', () => {
    render(<AccessPointUrl {...endpointProps} enabled={false} loading />)

    expect(screen.queryByText(endpointProps.unavailableLabel)).not.toBeInTheDocument()
    expect(screen.queryByText(endpointProps.value)).not.toBeInTheDocument()
  })

  it.each(['loading', 'unavailable'] as const)(
    'exposes disabled URL actions in the %s state without activating them',
    async (state) => {
      const user = userEvent.setup()
      const onRegenerate = vi.fn()
      render(
        <AccessPointUrl
          {...endpointProps}
          enabled={false}
          loading={state === 'loading'}
          unavailable={state === 'unavailable'}
          showOpen
          showQrCode
          showRegenerate
          copyLabel="Copy URL"
          openLabel="Open"
          qrCodeLabel="Show QR code"
          regenerateLabel="Regenerate URL"
          onRegenerate={onRegenerate}
        />,
      )

      for (const name of ['Copy URL', 'Show QR code', 'Regenerate URL', 'Open']) {
        const action = screen.getByRole('button', { name })
        expect(action).toBeDisabled()
        await user.click(action)
      }
      expect(onRegenerate).not.toHaveBeenCalled()
    },
  )

  it('retains the regenerate action and focus while a request is pending', async () => {
    const user = userEvent.setup()
    const onRegenerate = vi.fn()
    const { rerender } = render(
      <AccessPointUrl
        {...endpointProps}
        enabled
        showRegenerate
        regenerateLabel="Regenerate URL"
        onRegenerate={onRegenerate}
      />,
    )
    const regenerate = screen.getByRole('button', { name: 'Regenerate URL' })
    await user.click(regenerate)

    rerender(
      <AccessPointUrl
        {...endpointProps}
        enabled
        showRegenerate
        regenerateLabel="Regenerate URL"
        regenerating
        onRegenerate={onRegenerate}
      />,
    )

    expect(regenerate).toHaveFocus()
    expect(regenerate).toHaveAttribute('aria-disabled', 'true')
    await user.keyboard('{Enter}')
    expect(onRegenerate).toHaveBeenCalledTimes(1)
  })

  it('connects the regenerate trigger to an alert dialog handle and blocks activation when disabled', async () => {
    const user = userEvent.setup()
    const handle = createAlertDialogHandle()
    const { rerender } = render(
      <>
        <AccessPointUrl
          {...endpointProps}
          enabled
          showRegenerate
          regenerateLabel="Regenerate URL"
          regenerateDialogHandle={handle}
        />
        <AlertDialog handle={handle}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Confirm regenerate</AlertDialogTitle>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </>,
    )

    const regenerate = screen.getByRole('button', { name: 'Regenerate URL' })
    expect(regenerate).toHaveAttribute('aria-haspopup', 'dialog')
    await user.click(regenerate)
    expect(screen.getByRole('alertdialog', { name: 'Confirm regenerate' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(regenerate).toHaveFocus()

    rerender(
      <>
        <AccessPointUrl
          {...endpointProps}
          enabled
          showRegenerate
          regenerateLabel="Regenerate URL"
          regenerateDisabled
          regenerateDialogHandle={handle}
        />
        <AlertDialog handle={handle}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Confirm regenerate</AlertDialogTitle>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton>Cancel</AlertDialogCancelButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </>,
    )

    expect(regenerate).toHaveAttribute('aria-disabled', 'true')
    await user.click(regenerate)
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })
})
