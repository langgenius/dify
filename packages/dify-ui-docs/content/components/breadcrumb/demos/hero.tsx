import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from '@langgenius/dify-ui/breadcrumb'

export function BreadcrumbHeroDemo() {
  return (
    <Breadcrumb aria-label="Document path">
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
          <BreadcrumbLink
            href="https://example.com/knowledge/help-center"
            onClick={(event) => event.preventDefault()}
          >
            Help center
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
