import { useDeferredValue } from 'react'
import { Navigate } from 'react-router'
import { useLocale } from '#i18n'
import { MARKETPLACE_CONTAINER_ID } from '@/app/components/plugins/marketplace/constants'
import { EmbeddedTemplatesMarketplace } from '@/app/components/plugins/marketplace/templates'
import { TemplateDetailRouteProvider } from '@/app/components/plugins/marketplace/templates/template-detail-route'
import { parseTemplatesRoute } from '@/app/components/plugins/marketplace/templates/template-links'
import { useParams, useSearchParams } from '@/next/navigation'
import { searchParamsToRecord } from '@/utils/url-path'

const TEMPLATE_SORT_FIELDS = new Set(['usage_count', 'created_at'])
const TEMPLATE_SORT_ORDERS = new Set(['ASC', 'DESC'])

const parseView = (value: string | null) => (value === 'search' ? 'search' : undefined)

const parseSortBy = (value: string | null) =>
  value && TEMPLATE_SORT_FIELDS.has(value) ? value : undefined

const parseSortOrder = (value: string | null) =>
  value && TEMPLATE_SORT_ORDERS.has(value) ? value : undefined

const parsePage = (value: string | null) => {
  const parsed = Number(value)
  return Number.isInteger(parsed) && parsed >= 1 ? parsed : 1
}

export default function TemplatesPage() {
  const params = useParams<{ category?: string[] }>()
  // Keeps the current results on screen while the next filter loads.
  const searchParams = useDeferredValue(useSearchParams())
  const locale = useLocale()
  const templateId = searchParams.get('tid')

  if (templateId)
    return <Navigate to={`/apps?template-id=${encodeURIComponent(templateId)}`} replace />

  const { category, selection } = parseTemplatesRoute(params.category)

  return (
    <div
      id={MARKETPLACE_CONTAINER_ID}
      className="flex h-full min-h-0 flex-col overflow-y-auto bg-background-default"
    >
      <TemplateDetailRouteProvider initialSelection={selection}>
        <EmbeddedTemplatesMarketplace
          category={category}
          languages={searchParamsToRecord(searchParams).languages}
          locale={locale}
          page={parsePage(searchParams.get('page'))}
          query={searchParams.get('q') ?? ''}
          sortBy={parseSortBy(searchParams.get('sort_by'))}
          sortOrder={parseSortOrder(searchParams.get('sort_order'))}
          view={parseView(searchParams.get('view'))}
        />
      </TemplateDetailRouteProvider>
    </div>
  )
}
