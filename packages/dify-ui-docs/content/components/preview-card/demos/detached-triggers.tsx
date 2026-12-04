import {
  createPreviewCardHandle,
  PreviewCard,
  PreviewCardContent,
  PreviewCardTrigger,
} from '@langgenius/dify-ui/preview-card'
import * as React from 'react'

type DocumentPreview = {
  title: string
  excerpt: string
  meta: string
}

const refundPolicy: DocumentPreview = {
  title: 'Refund policy.pdf',
  excerpt: 'Customers can request a full refund within 30 days of purchase by contacting support.',
  meta: '12 pages · 48 chunks · Updated yesterday',
}

const shippingGuide: DocumentPreview = {
  title: 'Shipping guide.md',
  excerpt: 'Orders placed before 2 p.m. ship the same business day from the nearest warehouse.',
  meta: '4 pages · 15 chunks · Updated last week',
}

const linkClassName =
  'rounded-xs font-medium text-text-accent underline decoration-text-accent/70 decoration-1 underline-offset-[0.2em] outline-offset-2 outline-state-accent-solid transition-colors hover:decoration-current hover:decoration-2 active:opacity-80 focus-visible:outline-2 focus-visible:outline-solid data-popup-open:decoration-current data-popup-open:decoration-2'

export function PreviewCardDetachedTriggersDemo() {
  const [handle] = React.useState(() => createPreviewCardHandle<DocumentPreview>())

  return (
    <React.Fragment>
      <p className="max-w-md system-sm-regular text-text-secondary">
        The answer cites{' '}
        <PreviewCardTrigger
          handle={handle}
          payload={refundPolicy}
          href="https://example.com/documents/refund-policy"
          onClick={(event) => event.preventDefault()}
          className={linkClassName}
        >
          Refund policy.pdf
        </PreviewCardTrigger>{' '}
        and{' '}
        <PreviewCardTrigger
          handle={handle}
          payload={shippingGuide}
          href="https://example.com/documents/shipping-guide"
          onClick={(event) => event.preventDefault()}
          className={linkClassName}
        >
          Shipping guide.md
        </PreviewCardTrigger>{' '}
        from the Customer support knowledge base.
      </p>
      <PreviewCard handle={handle}>
        {({ payload }) => (
          <PreviewCardContent className="flex w-72 max-w-[calc(100vw-2rem)] flex-col gap-1.5 p-3">
            <div className="flex items-center gap-1.5">
              <span
                aria-hidden="true"
                className="i-ri-file-text-line size-4 shrink-0 text-text-tertiary"
              />
              <span className="truncate system-sm-semibold text-text-primary">
                {payload?.title}
              </span>
            </div>
            <p className="system-xs-regular text-text-secondary">{payload?.excerpt}</p>
            <span className="system-xs-regular text-text-tertiary">{payload?.meta}</span>
          </PreviewCardContent>
        )}
      </PreviewCard>
    </React.Fragment>
  )
}
