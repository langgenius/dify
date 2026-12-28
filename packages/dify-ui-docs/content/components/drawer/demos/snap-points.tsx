import { Button } from '@langgenius/dify-ui/button'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'

const snapPoints = ['22rem', 1]

const sources = [
  { document: 'refund-policy.md', excerpt: 'Refunds are available within 30 days of purchase.' },
  { document: 'billing-faq.md', excerpt: 'Annual plans are refunded for the unused months.' },
  { document: 'refund-policy.md', excerpt: 'Refunds return to the original payment method.' },
  { document: 'support-handbook.md', excerpt: 'Confirm the workspace owner before a refund.' },
  { document: 'billing-faq.md', excerpt: 'Banks take 5 to 10 days to post a refund.' },
  { document: 'terms-of-service.md', excerpt: 'Usage-based charges are not refundable.' },
  { document: 'support-handbook.md', excerpt: 'Escalate refunds above the approval limit.' },
  { document: 'billing-faq.md', excerpt: 'A refunded workspace moves to the free plan.' },
  { document: 'refund-policy.md', excerpt: 'Duplicate charges are always refunded in full.' },
  { document: 'release-notes.md', excerpt: 'Owners can request a refund from billing settings.' },
  { document: 'support-handbook.md', excerpt: 'Reply to refund requests within one day.' },
  { document: 'terms-of-service.md', excerpt: 'Regional consumer law may extend these terms.' },
]

export function DrawerSnapPointsDemo() {
  return (
    <Drawer snapPoints={snapPoints}>
      <DrawerTrigger render={<Button />}>View sources</DrawerTrigger>
      <DrawerPortal>
        <DrawerBackdrop className="opacity-[calc(1-0.5*var(--drawer-swipe-progress))]" />
        <DrawerViewport>
          <DrawerPopup className="h-dvh data-[swipe-direction=down]:pb-[max(env(safe-area-inset-bottom,0px),calc(var(--drawer-snap-point-offset)+var(--drawer-swipe-movement-y)))]">
            <div className="shrink-0 border-b-[0.5px] border-divider-subtle pt-3 pb-3 select-none">
              <div
                aria-hidden="true"
                className="mx-auto h-1 w-10 rounded-full bg-state-base-handle"
              />
              <div className="relative mx-auto flex w-full max-w-lg flex-col gap-1 px-6 pt-4">
                <DrawerTitle className="title-xl-semi-bold text-text-primary">Sources</DrawerTitle>
                <DrawerDescription className="system-sm-regular text-text-tertiary">
                  {sources.length} passages used in this answer.
                </DrawerDescription>
                <DrawerClose
                  className="sr-only focus:not-sr-only focus:absolute focus:inset-e-6 focus:top-4 focus:h-6 focus:px-2.25"
                  render={<Button size="sm" />}
                >
                  Close
                </DrawerClose>
              </div>
            </div>
            <DrawerContent>
              <ol className="mx-auto flex w-full max-w-lg flex-col divide-y divide-divider-subtle px-6 py-2">
                {sources.map((source) => (
                  <li key={source.excerpt} className="flex flex-col gap-0.5 py-3">
                    <span className="system-xs-medium text-text-tertiary">{source.document}</span>
                    <span className="system-sm-regular text-text-primary">{source.excerpt}</span>
                  </li>
                ))}
              </ol>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
