import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from '@langgenius/dify-ui/breadcrumb'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuLinkItem, MenuTrigger } from '@langgenius/dify-ui/menu'

const hiddenAncestors = [
  { label: 'Help center', href: 'https://example.com/knowledge/help-center' },
  { label: 'Billing', href: 'https://example.com/knowledge/help-center/billing' },
]

export function BreadcrumbCollapsedAncestorsDemo() {
  return (
    <Breadcrumb aria-label="Billing document path">
      <BreadcrumbList>
        <BreadcrumbItem>
          <BreadcrumbLink
            href="https://example.com/knowledge"
            onClick={(event) => event.preventDefault()}
          >
            Knowledge
          </BreadcrumbLink>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem>
          <Menu>
            <MenuTrigger
              render={
                <IconButton
                  aria-label="Show hidden pages"
                  className="active:bg-state-base-active data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
                >
                  <span aria-hidden="true" className="i-ri-more-line size-4" />
                </IconButton>
              }
            />
            <MenuContent>
              {hiddenAncestors.map((ancestor) => (
                <MenuLinkItem
                  key={ancestor.href}
                  href={ancestor.href}
                  onClick={(event) => event.preventDefault()}
                >
                  {ancestor.label}
                </MenuLinkItem>
              ))}
            </MenuContent>
          </Menu>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem>
          <BreadcrumbLink
            href="https://example.com/knowledge/help-center/billing/invoices"
            onClick={(event) => event.preventDefault()}
          >
            Invoices
          </BreadcrumbLink>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem>
          <BreadcrumbPage>Refunds.md</BreadcrumbPage>
        </BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  )
}
