import * as React from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { DirectionProvider } from '../../direction-provider'
import { createToast, createToastManager, Toaster } from '../index'

const manager = createToastManager()
const toast = createToast(manager)

const asHTMLElement = (element: HTMLElement | SVGElement) => element as HTMLElement

type BaseUIAnimationGlobal = typeof globalThis & {
  BASE_UI_ANIMATIONS_DISABLED: boolean
}

describe('@langgenius/dify-ui/toast', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.useFakeTimers()
    toast.dismiss()
  })

  afterEach(() => {
    toast.dismiss()
    vi.runOnlyPendingTimers()
    vi.useRealTimers()
  })

  it('should render a success toast when called through the typed shortcut', async () => {
    const screen = await render(<Toaster toastManager={manager} />)

    toast.success('Saved', {
      description: 'Your changes are available now.',
    })

    await expect.element(screen.getByText('Saved')).toBeInTheDocument()
    await expect.element(screen.getByText('Your changes are available now.')).toBeInTheDocument()
    const viewport = screen.getByRole('region', { name: 'Notifications' })
    await expect.element(viewport).toHaveAttribute('aria-live', 'polite')
  })

  it('should keep multiple toast roots mounted in a collapsed stack', async () => {
    const screen = await render(<Toaster toastManager={manager} />)

    toast.info('First toast')
    await expect.element(screen.getByText('First toast')).toBeInTheDocument()

    toast.info('Second toast')
    toast.info('Third toast')

    await expect.element(screen.getByText('Third toast')).toBeInTheDocument()
    expect(document.body.querySelectorAll('[role="dialog"]')).toHaveLength(3)
  })

  it('should not intercept pointer events below a collapsed top-anchored stack', async () => {
    const screen = await render(
      <React.Fragment>
        <style>{'[role="dialog"] { transition: none !important; }'}</style>
        <button
          type="button"
          style={{
            position: 'fixed',
            top: 0,
            right: 0,
            width: 400,
            height: 300,
          }}
        >
          Underlying action
        </button>
        <Toaster toastManager={manager} timeout={0} />
      </React.Fragment>,
    )

    toast.info('Older notification')
    toast.info('Newest notification')

    const newestToast = screen.getByRole('dialog', { name: 'Newest notification' })
    await expect.element(newestToast).toBeInTheDocument()

    const toastDialogs = Array.from(document.body.querySelectorAll<HTMLElement>('[role="dialog"]'))
    const newestBounds = newestToast.element().getBoundingClientRect()
    const stackBottom = Math.max(
      ...toastDialogs.map((dialog) => dialog.getBoundingClientRect().bottom),
    )
    const elementBelowStack = document.elementFromPoint(
      newestBounds.left + newestBounds.width / 2,
      stackBottom + 4,
    )

    expect(elementBelowStack).toBe(
      screen.getByRole('button', { name: 'Underlying action' }).element(),
    )
  })

  it('should reject a downward swipe and dismiss upward from the top-right viewport', async () => {
    const baseUIAnimationGlobal = globalThis as BaseUIAnimationGlobal
    const animationState = baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED
    baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = false

    try {
      const screen = await render(
        <React.Fragment>
          <style>
            {`
            [role="dialog"]:not([data-ending-style]) {
              transition: none !important;
            }
            [role="dialog"][data-ending-style] {
              transition: opacity 10000s !important;
            }
          `}
          </style>
          <button
            type="button"
            aria-label="Swipe up destination"
            style={{
              position: 'fixed',
              top: 0,
              right: 200,
              zIndex: 1000,
              width: 20,
              height: 4,
            }}
          />
          <button
            type="button"
            aria-label="Swipe down destination"
            style={{
              position: 'fixed',
              top: 360,
              right: 200,
              zIndex: 1000,
              width: 20,
              height: 20,
            }}
          />
          <Toaster toastManager={manager} timeout={0} />
        </React.Fragment>,
      )

      toast.info('Directional notification', {
        description: 'Swipe toward the top edge to dismiss this notification.',
      })

      const toastDialog = screen.getByRole('dialog', { name: 'Directional notification' })
      await expect.element(toastDialog).toBeInTheDocument()
      const toastElement = toastDialog.element()
      const initialBounds = toastElement.getBoundingClientRect()

      await userEvent.dragAndDrop(toastElement, screen.getByLabelText('Swipe down destination'), {
        steps: 10,
      })

      await expect.element(toastDialog).toBeInTheDocument()
      expect(toastElement).not.toHaveAttribute('data-ending-style')
      expect(toastElement.getBoundingClientRect().top).toBeCloseTo(initialBounds.top, 0)

      await userEvent.dragAndDrop(toastElement, screen.getByLabelText('Swipe up destination'), {
        steps: 10,
      })

      await vi.waitFor(() => {
        expect(toastElement).toHaveAttribute('data-ending-style')
        expect(toastElement).toHaveAttribute('data-swipe-direction', 'up')
      })
      expect(toastElement.getBoundingClientRect().bottom).toBeLessThan(initialBounds.top)
    } finally {
      baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = animationState
    }
  })

  it('should dismiss an expanded background toast when swiped right', async () => {
    const baseUIAnimationGlobal = globalThis as BaseUIAnimationGlobal
    const animationState = baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED
    baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = false

    try {
      const screen = await render(
        <React.Fragment>
          <style>
            {`
            [role="dialog"][data-ending-style] {
              transition: opacity 10000s !important;
            }
          `}
          </style>
          <button
            type="button"
            aria-label="Swipe destination"
            style={{
              position: 'fixed',
              top: 100,
              right: 0,
              zIndex: 1000,
              width: 20,
              height: 20,
            }}
          />
          <Toaster toastManager={manager} timeout={0} />
        </React.Fragment>,
      )

      toast.info('Background notification')
      toast.info('Front notification')

      const backgroundToast = screen.getByRole('dialog', { name: 'Background notification' })
      await expect.element(backgroundToast).toBeInTheDocument()
      await screen.getByRole('dialog', { name: 'Front notification' }).hover()
      await expect.element(backgroundToast).toHaveAttribute('data-expanded')

      const toastElement = backgroundToast.element()

      await userEvent.dragAndDrop(toastElement, screen.getByLabelText('Swipe destination'), {
        steps: 10,
      })

      await vi.waitFor(() => {
        expect(toastElement).toHaveAttribute('data-ending-style')
        expect(toastElement).toHaveAttribute('data-swipe-direction', 'right')
      })
      await userEvent.unhover(document.body)
    } finally {
      baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = animationState
    }
  })

  it('should anchor to the inline-end edge, mirror chrome, and dismiss leftward in RTL', async () => {
    const baseUIAnimationGlobal = globalThis as BaseUIAnimationGlobal
    const animationState = baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED
    baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = false

    try {
      const screen = await render(
        <React.Fragment>
          <style>
            {`
            [role="dialog"]:not([data-ending-style]) {
              transition: none !important;
            }
            [role="dialog"][data-ending-style] {
              transition: opacity 10000s !important;
            }
          `}
          </style>
          <button
            type="button"
            aria-label="Swipe left destination"
            style={{
              position: 'fixed',
              top: 40,
              left: 0,
              zIndex: 1000,
              width: 20,
              height: 20,
            }}
          />
          <button
            type="button"
            aria-label="Swipe right destination"
            style={{
              position: 'fixed',
              top: 40,
              right: 0,
              zIndex: 1000,
              width: 20,
              height: 20,
            }}
          />
          <DirectionProvider direction="rtl">
            <Toaster toastManager={manager} timeout={0} />
          </DirectionProvider>
        </React.Fragment>,
      )

      toast.success('تم الحفظ', {
        description: 'تم تحديث التغييرات بنجاح.',
      })

      const viewport = screen.getByRole('region', { name: 'Notifications' })
      const toastDialog = screen.getByRole('dialog', { name: 'تم الحفظ' })
      await expect.element(toastDialog).toBeInTheDocument()

      const expectedInlineEnd = window.innerWidth >= 640 ? 32 : 16
      const viewportElement = viewport.element()
      expect(viewportElement).toHaveAttribute('dir', 'rtl')
      expect(viewportElement.getBoundingClientRect().left).toBeCloseTo(expectedInlineEnd, 0)

      const toastElement = toastDialog.element()
      await toastDialog.hover()
      const closeButton = toastDialog.getByRole('button', { name: 'Close notification' }).element()
      const titleElement = toastDialog.getByText('تم الحفظ').element()
      expect(closeButton.getBoundingClientRect().right).toBeLessThanOrEqual(
        titleElement.getBoundingClientRect().left,
      )

      const haloElement = toastElement.querySelector<HTMLElement>('[aria-hidden="true"]')!
      expect(getComputedStyle(haloElement).backgroundImage).toContain('to left')

      const initialBounds = toastElement.getBoundingClientRect()

      await userEvent.dragAndDrop(toastElement, screen.getByLabelText('Swipe right destination'), {
        steps: 10,
      })

      await expect.element(toastDialog).toBeInTheDocument()
      expect(toastElement).not.toHaveAttribute('data-ending-style')
      expect(toastElement.getBoundingClientRect().left).toBeCloseTo(initialBounds.left, 0)

      await userEvent.dragAndDrop(toastElement, screen.getByLabelText('Swipe left destination'), {
        steps: 10,
      })

      await vi.waitFor(() => {
        expect(toastElement).toHaveAttribute('data-ending-style')
        expect(toastElement).toHaveAttribute('data-swipe-direction', 'left')
      })
      expect(toastElement.getBoundingClientRect().right).toBeLessThan(initialBounds.left)
      await userEvent.unhover(document.body)
    } finally {
      baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = animationState
    }
  })

  it('should preserve inherited document RTL when rendered without DirectionProvider', async () => {
    const previousDir = document.documentElement.getAttribute('dir')
    document.documentElement.setAttribute('dir', 'rtl')

    try {
      const screen = await render(<Toaster toastManager={manager} timeout={0} />)

      toast.info('إشعار')

      const viewport = screen.getByRole('region', { name: 'Notifications' })
      await expect.element(screen.getByText('إشعار')).toBeInTheDocument()

      const expectedInlineEnd = window.innerWidth >= 640 ? 32 : 16
      const viewportElement = viewport.element()
      expect(viewportElement).not.toHaveAttribute('dir')
      expect(getComputedStyle(viewportElement).direction).toBe('rtl')
      expect(viewportElement.getBoundingClientRect().left).toBeCloseTo(expectedInlineEnd, 0)
    } finally {
      if (previousDir === null) {
        document.documentElement.removeAttribute('dir')
      } else {
        document.documentElement.setAttribute('dir', previousDir)
      }
    }
  })

  it('should render the type passed to the callable API', async () => {
    const screen = await render(<Toaster toastManager={manager} />)

    toast('Typed toast', { type: 'warning' })

    await expect
      .element(screen.getByRole('dialog', { name: 'Typed toast' }))
      .toHaveAttribute('data-type', 'warning')
  })

  it('should isolate toasts between managers', async () => {
    const localManager = createToastManager()
    const localToast = createToast(localManager)
    const screen = await render(
      <React.Fragment>
        <Toaster toastManager={manager} />
        <Toaster toastManager={localManager} />
      </React.Fragment>,
    )

    localToast.error('Local error')
    toast.success('Global success')

    await expect.element(screen.getByText('Local error')).toBeInTheDocument()
    await expect.element(screen.getByText('Global success')).toBeInTheDocument()
    const globalViewport = screen.getByText('Global success').element().closest('[role="region"]')
    const localViewport = screen.getByText('Local error').element().closest('[role="region"]')
    expect(globalViewport).not.toBe(localViewport)
    expect(globalViewport).not.toHaveTextContent('Local error')
    expect(localViewport).not.toHaveTextContent('Global success')

    localToast.dismiss()
  })

  it('should anchor to the bottom inline-end edge, stack upward, and avoid intercepting pointers above a collapsed stack', async () => {
    const localManager = createToastManager()
    const localToast = createToast(localManager)
    const screen = await render(
      <React.Fragment>
        <style>{'[role="dialog"] { transition: none !important; }'}</style>
        <button
          type="button"
          style={{
            position: 'fixed',
            bottom: 0,
            right: 0,
            width: 400,
            height: 300,
          }}
        >
          Underlying action
        </button>
        <Toaster toastManager={localManager} side="bottom" timeout={0} />
      </React.Fragment>,
    )

    localToast.info('Older bottom notification')
    localToast.info('Newest bottom notification')

    const newestToast = screen.getByRole('dialog', { name: 'Newest bottom notification' })
    const olderToast = screen.getByRole('dialog', { name: 'Older bottom notification' })
    await expect.element(newestToast).toBeInTheDocument()

    const expectedInlineEnd = window.innerWidth >= 640 ? 32 : 16
    const newestBounds = newestToast.element().getBoundingClientRect()
    const olderBounds = olderToast.element().getBoundingClientRect()
    expect(window.innerHeight - newestBounds.bottom).toBeCloseTo(16, 0)
    expect(window.innerWidth - newestBounds.right).toBeCloseTo(expectedInlineEnd, 0)
    expect(olderBounds.top).toBeLessThan(newestBounds.top)

    const toastDialogs = Array.from(document.body.querySelectorAll<HTMLElement>('[role="dialog"]'))
    const stackTop = Math.min(...toastDialogs.map((dialog) => dialog.getBoundingClientRect().top))
    const elementAboveStack = document.elementFromPoint(
      newestBounds.left + newestBounds.width / 2,
      stackTop - 4,
    )
    expect(elementAboveStack).toBe(
      screen.getByRole('button', { name: 'Underlying action' }).element(),
    )

    await newestToast.hover()
    await expect.element(olderToast).toHaveAttribute('data-expanded')

    const expandedNewestBounds = newestToast.element().getBoundingClientRect()
    const expandedOlderBounds = olderToast.element().getBoundingClientRect()
    expect(expandedOlderBounds.bottom).toBeLessThanOrEqual(expandedNewestBounds.top)

    await userEvent.unhover(document.body)
    localToast.dismiss()
  })

  it('should reject an upward swipe and dismiss downward from the bottom viewport', async () => {
    const baseUIAnimationGlobal = globalThis as BaseUIAnimationGlobal
    const animationState = baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED
    baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = false
    const localManager = createToastManager()
    const localToast = createToast(localManager)

    try {
      const screen = await render(
        <React.Fragment>
          <style>
            {`
            [role="dialog"]:not([data-ending-style]) {
              transition: none !important;
            }
            [role="dialog"][data-ending-style] {
              transition: opacity 10000s !important;
            }
          `}
          </style>
          <button
            type="button"
            aria-label="Swipe up destination"
            style={{
              position: 'fixed',
              bottom: 360,
              right: 200,
              zIndex: 1000,
              width: 20,
              height: 20,
            }}
          />
          <button
            type="button"
            aria-label="Swipe down destination"
            style={{
              position: 'fixed',
              bottom: 0,
              right: 200,
              zIndex: 1000,
              width: 20,
              height: 4,
            }}
          />
          <Toaster toastManager={localManager} side="bottom" timeout={0} />
        </React.Fragment>,
      )

      localToast.info('Bottom directional notification', {
        description: 'Swipe toward the bottom edge to dismiss this notification.',
      })

      const toastDialog = screen.getByRole('dialog', { name: 'Bottom directional notification' })
      await expect.element(toastDialog).toBeInTheDocument()
      const toastElement = toastDialog.element()
      const initialBounds = toastElement.getBoundingClientRect()

      await userEvent.dragAndDrop(toastElement, screen.getByLabelText('Swipe up destination'), {
        steps: 10,
      })

      await expect.element(toastDialog).toBeInTheDocument()
      expect(toastElement).not.toHaveAttribute('data-ending-style')
      expect(toastElement.getBoundingClientRect().bottom).toBeCloseTo(initialBounds.bottom, 0)

      await userEvent.dragAndDrop(toastElement, screen.getByLabelText('Swipe down destination'), {
        steps: 10,
      })

      await vi.waitFor(() => {
        expect(toastElement).toHaveAttribute('data-ending-style')
        expect(toastElement).toHaveAttribute('data-swipe-direction', 'down')
      })
      expect(toastElement.getBoundingClientRect().top).toBeGreaterThan(initialBounds.bottom)
    } finally {
      localToast.dismiss()
      baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = animationState
    }
  })

  it('should anchor to the bottom inline-end edge and dismiss leftward in RTL when side is bottom', async () => {
    const baseUIAnimationGlobal = globalThis as BaseUIAnimationGlobal
    const animationState = baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED
    baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = false
    const localManager = createToastManager()
    const localToast = createToast(localManager)

    try {
      const screen = await render(
        <React.Fragment>
          <style>
            {`
            [role="dialog"]:not([data-ending-style]) {
              transition: none !important;
            }
            [role="dialog"][data-ending-style] {
              transition: opacity 10000s !important;
            }
          `}
          </style>
          <button
            type="button"
            aria-label="Swipe left destination"
            style={{
              position: 'fixed',
              bottom: 40,
              left: 0,
              zIndex: 1000,
              width: 20,
              height: 20,
            }}
          />
          <DirectionProvider direction="rtl">
            <Toaster toastManager={localManager} side="bottom" timeout={0} />
          </DirectionProvider>
        </React.Fragment>,
      )

      localToast.success('تم الحفظ', {
        description: 'تم تحديث التغييرات بنجاح.',
      })

      const viewport = screen.getByRole('region', { name: 'Notifications' })
      const toastDialog = screen.getByRole('dialog', { name: 'تم الحفظ' })
      await expect.element(toastDialog).toBeInTheDocument()

      const expectedInlineEnd = window.innerWidth >= 640 ? 32 : 16
      const toastElement = toastDialog.element()
      const initialBounds = toastElement.getBoundingClientRect()
      expect(viewport.element()).toHaveAttribute('dir', 'rtl')
      expect(initialBounds.left).toBeCloseTo(expectedInlineEnd, 0)
      expect(window.innerHeight - initialBounds.bottom).toBeCloseTo(16, 0)

      await userEvent.dragAndDrop(toastElement, screen.getByLabelText('Swipe left destination'), {
        steps: 10,
      })

      await vi.waitFor(() => {
        expect(toastElement).toHaveAttribute('data-ending-style')
        expect(toastElement).toHaveAttribute('data-swipe-direction', 'left')
      })
      expect(toastElement.getBoundingClientRect().right).toBeLessThan(initialBounds.left)
      await userEvent.unhover(document.body)
    } finally {
      localToast.dismiss()
      baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = animationState
    }
  })

  it('should slide a dismissed bottom toast downward while fading a limited toast out in place', async () => {
    const baseUIAnimationGlobal = globalThis as BaseUIAnimationGlobal
    const animationState = baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED
    baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = false
    const localManager = createToastManager()
    const localToast = createToast(localManager)

    try {
      const screen = await render(
        <React.Fragment>
          <style>
            {`
            [role="dialog"]:not([data-ending-style]) {
              transition: none !important;
            }
            [role="dialog"][data-ending-style] {
              transition: opacity 10000s !important;
            }
          `}
          </style>
          <Toaster toastManager={localManager} side="bottom" limit={1} timeout={0} />
        </React.Fragment>,
      )

      const limitedId = localToast.info('Overflow toast')
      const frontId = localToast.info('Visible bottom toast')

      const frontDialog = screen.getByRole('dialog', { name: 'Visible bottom toast' })
      await expect.element(frontDialog).toBeInTheDocument()
      const limitedElement = document.body.querySelector<HTMLElement>('[data-limited]')
      expect(limitedElement).not.toBeNull()

      const frontElement = frontDialog.element()
      const initialFrontBounds = frontElement.getBoundingClientRect()
      const initialLimitedBounds = limitedElement!.getBoundingClientRect()

      localToast.dismiss(limitedId)
      await vi.waitFor(() => {
        expect(limitedElement).toHaveAttribute('data-ending-style')
      })
      expect(limitedElement!.getBoundingClientRect().top).toBeCloseTo(initialLimitedBounds.top, 0)

      localToast.dismiss(frontId)
      await vi.waitFor(() => {
        expect(frontElement).toHaveAttribute('data-ending-style')
      })
      expect(frontElement.getBoundingClientRect().top).toBeGreaterThan(initialFrontBounds.bottom)
    } finally {
      localToast.dismiss()
      baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = animationState
    }
  })

  it('should mark overflow toasts as limited when the stack exceeds the configured limit', async () => {
    const screen = await render(<Toaster toastManager={manager} limit={1} />)

    toast.info('First toast')
    toast.info('Second toast')

    await expect.element(screen.getByText('Second toast')).toBeInTheDocument()
    expect(document.body.querySelector('[data-limited]')).toBeInTheDocument()
  })

  it('should dismiss a toast when dismiss(id) is called', async () => {
    const screen = await render(<Toaster toastManager={manager} />)

    const toastId = toast.info('Closable', {
      description: 'This toast can be removed.',
    })

    await expect.element(screen.getByText('Closable')).toBeInTheDocument()

    toast.dismiss(toastId)

    await vi.waitFor(() => {
      expect(document.body).not.toHaveTextContent('Closable')
    })
  })

  it('should close a toast when the dismiss button is clicked', async () => {
    const onClose = vi.fn()
    const screen = await render(<Toaster toastManager={manager} />)

    toast.info('Dismiss me', {
      description: 'Manual dismissal path.',
      onClose,
    })

    await screen.getByRole('dialog', { name: 'Dismiss me' }).hover()

    await expect
      .element(screen.getByRole('button', { name: 'Close notification' }))
      .toBeInTheDocument()
    await screen.getByRole('button', { name: 'Close notification' }).click()

    await vi.waitFor(() => {
      expect(document.body).not.toHaveTextContent('Dismiss me')
    })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('should use custom localized labels for the notifications region and close button', async () => {
    const localManager = createToastManager()
    const localToast = createToast(localManager)
    const screen = await render(
      <Toaster
        toastManager={localManager}
        timeout={0}
        labels={{ notifications: '通知', close: '关闭通知' }}
      />,
    )

    localToast.success('已保存')

    await expect.element(screen.getByRole('region', { name: '通知' })).toBeInTheDocument()
    const toastDialog = screen.getByRole('dialog', { name: '已保存' })
    await expect.element(toastDialog).toBeInTheDocument()
    await toastDialog.hover()

    const closeButton = screen.getByRole('button', { name: '关闭通知' })
    await expect.element(closeButton).toBeInTheDocument()
    await closeButton.click()

    await vi.waitFor(() => {
      expect(document.body).not.toHaveTextContent('已保存')
    })
  })

  it.each([
    {
      name: 'notifications only',
      labels: { notifications: '通知' },
      expectedNotifications: '通知',
      expectedClose: 'Close notification',
    },
    {
      name: 'close only',
      labels: { close: '关闭通知' },
      expectedNotifications: 'Notifications',
      expectedClose: '关闭通知',
    },
  ])(
    'should fall back to English defaults when labels provide $name',
    async ({ labels, expectedNotifications, expectedClose }) => {
      const localManager = createToastManager()
      const localToast = createToast(localManager)
      const screen = await render(
        <Toaster toastManager={localManager} timeout={0} labels={labels} />,
      )

      localToast.info('部分自定义标签')

      const region = screen.getByRole('region', { name: expectedNotifications })
      await expect.element(region).toBeInTheDocument()
      await screen.getByRole('dialog', { name: '部分自定义标签' }).hover()
      await expect.element(region.getByRole('button', { name: expectedClose })).toBeInTheDocument()

      localToast.dismiss()
    },
  )

  it('should let pointer events pass through a toast while it is exiting', async () => {
    const onClick = vi.fn()
    const baseUIAnimationGlobal = globalThis as BaseUIAnimationGlobal
    const animationState = baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED
    baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = false

    try {
      const screen = await render(
        <React.Fragment>
          <style>
            {`
            [role="dialog"][data-ending-style] {
              transition: opacity 10000s, transform 10000s !important;
              opacity: 0 !important;
              transform: translateY(-150%) !important;
            }
            .data-ending-style\\:pointer-events-none[data-ending-style] {
              pointer-events: none;
            }
            .data-ending-style\\:after\\:pointer-events-none[data-ending-style]::after {
              pointer-events: none;
            }
          `}
          </style>
          <button
            type="button"
            onClick={onClick}
            style={{
              position: 'fixed',
              top: '16px',
              right: '32px',
              width: '360px',
              height: '96px',
            }}
          >
            Underlying action
          </button>
          <Toaster toastManager={manager} />
        </React.Fragment>,
      )

      toast.info('Dismiss me', {
        timeout: 0,
      })

      const toastDialog = screen.getByRole('dialog', { name: 'Dismiss me' })
      await expect.element(toastDialog).toBeInTheDocument()
      await toastDialog.hover()

      await expect
        .element(screen.getByRole('button', { name: 'Close notification' }))
        .toBeInTheDocument()
      await screen.getByRole('button', { name: 'Close notification' }).click()

      await vi.waitFor(() => {
        expect(toastDialog.element()).toHaveAttribute('data-ending-style')
      })
      expect(getComputedStyle(toastDialog.element()).pointerEvents).toBe('none')

      const underlyingAction = asHTMLElement(
        screen.getByRole('button', { name: 'Underlying action' }).element(),
      )
      const rect = underlyingAction.getBoundingClientRect()
      const x = rect.left + rect.width / 2
      const y = rect.top + rect.height / 2

      document.elementFromPoint(x, y)?.dispatchEvent(
        new MouseEvent('click', {
          bubbles: true,
          cancelable: true,
          clientX: x,
          clientY: y,
        }),
      )

      expect(onClick).toHaveBeenCalledTimes(1)
    } finally {
      baseUIAnimationGlobal.BASE_UI_ANIMATIONS_DISABLED = animationState
    }
  })

  it('should pass the host timeout to added toasts', async () => {
    const screen = await render(<Toaster toastManager={manager} timeout={1000} />)

    toast.info('Auto dismiss')
    await expect.element(screen.getByText('Auto dismiss')).toBeInTheDocument()

    await vi.advanceTimersByTimeAsync(999)
    expect(document.body).toHaveTextContent('Auto dismiss')

    await vi.advanceTimersByTimeAsync(1)
    await vi.waitFor(() => {
      const toastDialog = document.body.querySelector('[role="dialog"]')
      expect(toastDialog === null || toastDialog.hasAttribute('data-ending-style')).toBe(true)
    })
  })

  it('should keep a toast persistent when its timeout is zero', async () => {
    const screen = await render(<Toaster toastManager={manager} timeout={1000} />)

    toast.info('Persistent', {
      timeout: 0,
    })

    await expect.element(screen.getByText('Persistent')).toBeInTheDocument()

    await vi.advanceTimersByTimeAsync(5000)
    expect(document.body).toHaveTextContent('Persistent')
  })

  it('should update an existing toast', async () => {
    const screen = await render(<Toaster toastManager={manager} />)

    const toastId = toast.info('Loading', {
      description: 'Preparing your data…',
    })
    await expect.element(screen.getByText('Loading')).toBeInTheDocument()

    toast.update(toastId, {
      title: 'Done',
      description: 'Your data is ready.',
      type: 'success',
    })

    await expect.element(screen.getByText('Done')).toBeInTheDocument()
    await expect.element(screen.getByText('Your data is ready.')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('Loading')
  })

  it('should upsert an existing toast when add is called with the same id', async () => {
    const screen = await render(<Toaster toastManager={manager} />)

    toast.info('Draft saving', {
      id: 'draft-save-status',
      description: 'Saving changes…',
    })
    await expect.element(screen.getByText('Draft saving')).toBeInTheDocument()

    toast.success('Draft saved', {
      id: 'draft-save-status',
      description: 'All changes are saved.',
    })

    await vi.waitFor(() => {
      expect(document.body).not.toHaveTextContent('Draft saving')
    })
    await expect.element(screen.getByText('Draft saved')).toBeInTheDocument()
    await expect.element(screen.getByText('All changes are saved.')).toBeInTheDocument()
    expect(document.body.querySelectorAll('[role="dialog"]')).toHaveLength(1)
  })

  it('should render and invoke toast action props', async () => {
    const onAction = vi.fn()
    const screen = await render(<Toaster toastManager={manager} />)

    toast.info('Action toast', {
      actionProps: {
        children: 'Undo',
        onClick: onAction,
      },
    })

    await expect.element(screen.getByRole('button', { name: 'Undo' })).toBeInTheDocument()
    await screen.getByRole('button', { name: 'Undo' }).click()

    expect(onAction).toHaveBeenCalledTimes(1)
  })

  it('should transition a promise toast from loading to success', async () => {
    const screen = await render(<Toaster toastManager={manager} />)

    let resolvePromise: ((value: string) => void) | undefined
    const promise = new Promise<string>((resolve) => {
      resolvePromise = resolve
    })

    void toast.promise(promise, {
      loading: 'Saving…',
      success: (result) => ({
        title: 'Saved',
        description: result,
        type: 'success',
      }),
      error: 'Failed',
    })

    await expect.element(screen.getByRole('dialog', { name: 'Saving…' })).toBeInTheDocument()

    resolvePromise?.('Your changes are available now.')
    await promise

    await expect.element(screen.getByText('Saved')).toBeInTheDocument()
    await expect.element(screen.getByText('Your changes are available now.')).toBeInTheDocument()
  })

  it('should use a string promise result as the toast title', async () => {
    const screen = await render(<Toaster toastManager={manager} />)

    await toast
      .promise(Promise.reject(new Error('Denied')), {
        loading: 'Uploading…',
        success: 'Uploaded',
        error: (error) => (error as Error).message,
      })
      .catch(() => undefined)

    await expect.element(screen.getByRole('dialog', { name: 'Denied' })).toBeInTheDocument()
    expect(document.body.querySelectorAll('[role="dialog"]')).toHaveLength(1)
  })
})

describe('toast interactions, layout, and accessibility', () => {
  it('should expand all mounted toasts when hovering a stacked viewport', async () => {
    const localManager = createToastManager()
    const localToast = createToast(localManager)
    const screen = await render(<Toaster toastManager={localManager} timeout={0} limit={3} />)

    localToast.info('Background task 1 completed')
    localToast.info('Background task 2 completed')
    localToast.info('Background task 3 completed')

    const front = screen.getByRole('dialog', { name: 'Background task 3 completed' })
    await expect.element(front).toBeVisible()
    await front.hover()

    const dialogs = Array.from(document.body.querySelectorAll<HTMLElement>('[role="dialog"]'))
    expect(dialogs).toHaveLength(3)
    for (const notification of dialogs) {
      await expect.element(notification).toHaveAttribute('data-expanded')
    }
    localToast.dismiss()
  })

  it('should match the front toast height when collapsed and reveal taller behind toasts on hover', async () => {
    const localManager = createToastManager()
    const localToast = createToast(localManager)
    const screen = await render(<Toaster toastManager={localManager} timeout={0} />)

    localToast.error('Workflow could not be published', {
      id: 'publication',
      description:
        'Several dependent resources are unavailable. Check the model provider credentials, reconnect the knowledge base, and try publishing again after every dependency is ready.',
    })
    localToast.success('Export complete', { id: 'export' })

    const front = screen.getByRole('dialog', { name: 'Export complete' })
    const behind = screen.getByRole('dialog', { name: 'Workflow could not be published' })
    await expect.element(front).toBeVisible()

    await expect
      .poll(() => Math.abs(behind.element().clientHeight - front.element().clientHeight))
      .toBeLessThanOrEqual(1)

    await front.hover()
    await expect.poll(() => behind.element().clientHeight > front.element().clientHeight).toBe(true)
    await expect.element(behind.getByText(/Several dependent resources/)).toBeVisible()
    localToast.dismiss()
  })

  it('should allow navigating into the toast viewport with F6 and triggering an action with Enter', async () => {
    function ActionExample() {
      const [localManager] = React.useState(createToastManager)
      const localToast = createToast(localManager)

      const archive = () => {
        const id = localToast.success('Project archived', {
          description: 'You can restore the project with Undo.',
          actionProps: {
            children: 'Undo',
            variant: 'primary',
            onClick: () => {
              localToast.dismiss(id)
              localToast.success('Project restored')
            },
          },
        })
      }

      return (
        <React.Fragment>
          <Toaster toastManager={localManager} timeout={0} />
          <Button onClick={archive}>Archive project</Button>
        </React.Fragment>
      )
    }

    const screen = await render(<ActionExample />)
    await screen.getByRole('button', { name: 'Archive project' }).click()

    const archived = screen.getByRole('dialog', { name: 'Project archived' })
    await expect.element(archived).toBeVisible()

    await userEvent.keyboard('{F6}')
    await userEvent.tab()
    await expect.element(archived).toHaveFocus()
    await userEvent.tab()
    await expect.element(archived.getByRole('button', { name: 'Undo' })).toHaveFocus()

    await userEvent.keyboard('{Enter}')
    await expect.element(screen.getByRole('dialog', { name: 'Project restored' })).toBeVisible()
    await expect.element(archived).not.toBeInTheDocument()
  })

  it('should update the same dialog node and data-type across promise loading and error states', async () => {
    const localManager = createToastManager()
    const localToast = createToast(localManager)
    const screen = await render(<Toaster toastManager={localManager} timeout={0} />)

    let rejectPromise: ((error: Error) => void) | undefined
    const failedPromise = new Promise<string>((_resolve, reject) => {
      rejectPromise = reject
    })

    const promiseCall = localToast
      .promise(failedPromise, {
        loading: 'Preparing export',
        success: 'Export complete',
        error: 'Export failed',
      })
      .catch(() => undefined)

    const loadingDialog = screen.getByRole('dialog', { name: 'Preparing export' })
    await expect.element(loadingDialog).toHaveAttribute('data-type', 'loading')
    const node = loadingDialog.element()

    rejectPromise?.(new Error('Storage unavailable'))
    await promiseCall

    const errorDialog = screen.getByRole('dialog', { name: 'Export failed' })
    await expect.element(errorDialog).toBeVisible()
    expect(errorDialog.element()).toBe(node)
    await expect.element(errorDialog).toHaveAttribute('data-type', 'error')
    localToast.dismiss()
  })

  it('should wrap long diagnostic titles and descriptions without horizontal overflow', async () => {
    const localManager = createToastManager()
    const localToast = createToast(localManager)
    const longTitle =
      'operation error S3: PutObject, exceeded maximum number of attempts, 3, StatusCode: 0, RequestID: , HostID: , request send failed'
    const longDescription =
      'Put "https://plugin/assets/1bd032bb73218a5d141b80cab7111?x-id=PutObject": dial tcp 192.168.0.200:19000: connect: connection refused, icon small en_US failed to remap assets failed to store plugin asset'

    const screen = await render(<Toaster toastManager={localManager} timeout={0} />)
    localToast.error(longTitle, { description: longDescription })

    const notification = screen.getByRole('dialog', { name: longTitle })
    await expect.element(notification).toBeVisible()

    const title = notification.getByText(longTitle).element()
    const description = notification.getByText(longDescription).element()
    expect(title.scrollWidth).toBeLessThanOrEqual(title.clientWidth)
    expect(description.scrollWidth).toBeLessThanOrEqual(description.clientWidth)
    localToast.dismiss()
  })

  describe('accessibility', () => {
    it('should have no violations across notification tones in light and dark themes', async () => {
      function ToastA11yDemo() {
        const [localManager] = React.useState(createToastManager)
        const localToast = createToast(localManager)

        return (
          <React.Fragment>
            <Toaster toastManager={localManager} timeout={0} limit={4} />
            <Button
              onClick={() => {
                localToast.success('Export complete', {
                  description: 'Your workflow is ready to download.',
                  actionProps: { children: 'Undo', variant: 'primary' },
                })
                localToast.info('Workflow restored', {
                  description: 'A collaborator restored an earlier version.',
                })
                localToast.warning('Import completed with warnings', {
                  description: 'Two unsupported files were skipped.',
                })
                localToast.error('Export failed', {
                  description: 'The storage service is unavailable.',
                })
              }}
            >
              Show notifications
            </Button>
          </React.Fragment>
        )
      }

      await expectA11yThemes({
        render: () => <ToastA11yDemo />,
        play: async ({ screen }) => {
          await screen.getByRole('button', { name: 'Show notifications' }).click()
          const front = screen.getByRole('dialog', { name: 'Export failed' })
          await expect.element(front).toBeVisible()
          await front.hover()
          await expect.element(front).toHaveAttribute('data-expanded')
        },
      })
    })
  })
})
