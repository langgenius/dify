import { Toast } from '@base-ui/react/toast'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import * as React from 'react'

const copyToastManager = Toast.createToastManager()

function AnchoredToasts() {
  const { toasts } = Toast.useToastManager()
  return (
    <Toast.Portal>
      <Toast.Viewport role="status" aria-label="Copy status" className="outline-hidden">
        {toasts.map((toast) => (
          <Toast.Positioner key={toast.id} toast={toast}>
            <Toast.Root
              toast={toast}
              className={cn(
                'w-max origin-(--transform-origin) rounded-lg border-[0.5px] border-components-panel-border bg-components-tooltip-bg px-1.5 py-1 system-xs-medium text-text-secondary shadow-[0px_12px_16px_-4px_var(--color-shadow-shadow-5),0px_4px_6px_-2px_var(--color-shadow-shadow-1)] backdrop-blur-[5px]',
                'transition-[opacity,scale] duration-100 ease-out data-ending-style:scale-95 data-ending-style:opacity-0 data-starting-style:scale-95 data-starting-style:opacity-0 motion-reduce:transition-none',
              )}
            >
              <Toast.Content>
                <Toast.Description />
              </Toast.Content>
            </Toast.Root>
          </Toast.Positioner>
        ))}
      </Toast.Viewport>
    </Toast.Portal>
  )
}

function CopyToastProvider({ children }: { children: React.ReactNode }) {
  return (
    <Toast.Provider toastManager={copyToastManager}>
      {children}
      <AnchoredToasts />
    </Toast.Provider>
  )
}

type CopyResult = 'copied' | 'failed'

function showCopyToast(anchor: Element | null, description: string, onClose?: () => void) {
  copyToastManager.add({
    description,
    timeout: 1500,
    positionerProps: { anchor, side: 'top', sideOffset: 8 },
    onClose,
  })
}

async function writeClipboard(text: string | (() => Promise<string>)): Promise<CopyResult> {
  try {
    await navigator.clipboard.writeText(typeof text === 'string' ? text : await text())
    return 'copied'
  } catch {
    return 'failed'
  }
}

type CopyButtonProps = {
  text: string | (() => Promise<string>)
  'aria-label': string
  className?: string
}

function CopyButton({ text, 'aria-label': ariaLabel, className }: CopyButtonProps) {
  const buttonRef = React.useRef<HTMLButtonElement>(null)
  const [copied, setCopied] = React.useState(false)

  const copy = async () => {
    const result = await writeClipboard(text)
    if (result === 'copied') setCopied(true)
    showCopyToast(buttonRef.current, result === 'copied' ? 'Copied' : 'Copy failed', () =>
      setCopied(false),
    )
  }

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <IconButton
            ref={buttonRef}
            size="md"
            aria-label={ariaLabel}
            data-copied={copied ? '' : undefined}
            className={cn('active:bg-state-base-active', className)}
            onClick={() => void copy()}
          >
            <span
              aria-hidden="true"
              className="grid *:col-start-1 *:row-start-1 *:size-4 *:transition-[opacity,scale,filter] *:duration-150 *:ease-out motion-reduce:*:transition-opacity"
            >
              <span className="i-ri-file-copy-line in-data-copied:scale-75 in-data-copied:opacity-0 in-data-copied:blur-[2px]" />
              <span className="i-ri-check-line scale-75 text-text-success opacity-0 blur-[2px] in-data-copied:scale-100 in-data-copied:opacity-100 in-data-copied:blur-none" />
            </span>
          </IconButton>
        }
      />
      <TooltipContent>Copy</TooltipContent>
    </Tooltip>
  )
}

export { CopyButton, CopyToastProvider, showCopyToast, writeClipboard }
