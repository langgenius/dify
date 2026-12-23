import type { PropsWithChildren } from 'react'
import MarketplaceDocumentTitle from './document-title'

export default function MarketplaceLayout({ children }: PropsWithChildren) {
  return (
    <>
      <MarketplaceDocumentTitle />
      {children}
    </>
  )
}
