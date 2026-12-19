import type { CompletedDrawerProps } from './drawer'
import { cn } from '@langgenius/dify-ui/cn'
import { noop } from 'es-toolkit/function'
import { CompletedDrawer } from './drawer'

type DocumentDetailDrawerProps = Pick<
  CompletedDrawerProps,
  'children' | 'modal' | 'onOpenChangeComplete' | 'open'
> & {
  onClose?: CompletedDrawerProps['onClose']
  fullScreen: boolean
}

export function DocumentDetailDrawer({
  open,
  onClose = noop,
  onOpenChangeComplete,
  fullScreen,
  children,
  modal = false,
}: DocumentDetailDrawerProps) {
  return (
    <CompletedDrawer
      open={open}
      onClose={onClose}
      onOpenChangeComplete={onOpenChangeComplete}
      panelClassName={cn(
        fullScreen
          ? 'w-full data-[swipe-direction=left]:w-full data-[swipe-direction=right]:w-full'
          : 'w-142 pe-2 pt-16 pb-2 data-[swipe-direction=left]:w-142 data-[swipe-direction=right]:w-142',
      )}
      panelContentClassName={cn(
        'bg-components-panel-bg',
        !fullScreen && 'rounded-xl border-[0.5px] border-components-panel-border',
      )}
      modal={modal}
    >
      {children}
    </CompletedDrawer>
  )
}
