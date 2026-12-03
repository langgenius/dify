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

const linkClassName = 'text-text-accent hover:underline'

export function PreviewCardDetachedTriggersDemo() {
  const [handle] = React.useState(() => createPreviewCardHandle<DocumentPreview>())

  return (
    <React.Fragment>
      <p className="max-w-md system-sm-regular text-text-secondary">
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
      <PreviewCard handle={handle}>
        {({ payload }) => (
          <PreviewCardContent className="flex w-72 flex-col gap-1 p-3">
            <span className="system-sm-semibold text-text-primary">{payload?.title}</span>
            <p className="system-xs-regular text-text-secondary">{payload?.excerpt}</p>
            <span className="system-xs-regular text-text-tertiary">{payload?.meta}</span>
          </PreviewCardContent>
        )}
      </PreviewCard>
    </React.Fragment>
  )
}
