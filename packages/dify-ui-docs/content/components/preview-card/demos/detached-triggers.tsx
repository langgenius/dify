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
  'rounded-xs font-medium text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid'

export function PreviewCardDetachedTriggersDemo() {
  const [handle] = React.useState(() => createPreviewCardHandle<DocumentPreview>())

  return (
    <React.Fragment>
      <div className="flex w-full max-w-md flex-col gap-2 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
        <div className="flex items-center gap-2">
          <span className="flex size-5 shrink-0 items-center justify-center rounded-md bg-util-colors-blue-light-blue-light-500 text-text-primary-on-surface">
            <span aria-hidden="true" className="i-ri-chat-smile-2-line size-3" />
          </span>
          <span className="system-xs-semibold text-text-primary">Customer support bot</span>
        </div>
        <p className="system-sm-regular text-text-secondary">
          The answer cites{' '}
          <PreviewCardTrigger
            handle={handle}
            payload={refundPolicy}
            href="#documents/refund-policy"
            className={linkClassName}
          >
            Refund policy.pdf
          </PreviewCardTrigger>{' '}
          and{' '}
          <PreviewCardTrigger
            handle={handle}
            payload={shippingGuide}
            href="#documents/shipping-guide"
            className={linkClassName}
          >
            Shipping guide.md
          </PreviewCardTrigger>{' '}
          from the Customer support knowledge base.
        </p>
      </div>
      <PreviewCard handle={handle}>
        {({ payload }) => (
          <PreviewCardContent className="flex w-72 flex-col gap-1.5 p-3">
            <div className="flex items-center gap-1.5">
              <span aria-hidden="true" className="i-ri-file-text-line size-4 text-text-tertiary" />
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
