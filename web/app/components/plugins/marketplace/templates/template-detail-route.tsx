import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { ReactNode } from 'react'
import type { TemplateDetailSelection } from './template-links'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, useNavigation } from 'react-router'
import { useMarketplaceDetailNavigation } from '../use-detail-navigation'
import { TemplateDetailDialogContent } from './template-detail-dialog'
import { buildTemplateDetailHref } from './template-links'
import { TemplateDetailRouteContext } from './use-optional-template-detail-route'

type TemplateDetailState = { template?: MarketplaceTemplate } | null

/** Stands in for a template known only by its URL. */
function templateFromSelection({ id, publisher }: TemplateDetailSelection): MarketplaceTemplate {
  return {
    id,
    template_name: publisher,
    overview: '',
    icon: '',
    icon_background: '',
    icon_file_key: '',
    publisher_unique_handle: publisher,
    usage_count: 0,
    categories: [],
  }
}

type TemplateDetailRouteProps = {
  children: ReactNode
  initialSelection?: TemplateDetailSelection
}

export function TemplateDetailRouteProvider(props: TemplateDetailRouteProps) {
  const navigation = useMarketplaceDetailNavigation()
  if (!navigation.opensExternally) return <CloudTemplateDetailRouteProvider {...props} />

  return (
    <TemplateDetailRouteContext
      value={{
        open: (template) => {
          navigation.openTemplate(template)
        },
      }}
    >
      {props.children}
      {props.initialSelection && (
        <ExternalTemplateDetailRedirect selection={props.initialSelection} />
      )}
    </TemplateDetailRouteContext>
  )
}

function ExternalTemplateDetailRedirect({ selection }: { selection: TemplateDetailSelection }) {
  const navigation = useMarketplaceDetailNavigation()
  const href = navigation.templateHref(templateFromSelection(selection))
  const redirectedRef = useRef(false)
  useEffect(() => {
    if (!href || !navigation.source || redirectedRef.current) return
    redirectedRef.current = true
    window.location.replace(href)
  }, [href, navigation.source])
  return null
}

/**
 * An open template is a masked location: the router stays on the catalog, so it keeps its filters
 * and stays mounted, while the address bar shows a URL that opens the template on its own.
 */
function CloudTemplateDetailRouteProvider({
  children,
  initialSelection,
}: TemplateDetailRouteProps) {
  const navigate = useNavigate()
  // Installing leaves for a page that may still load. The dialog closes right away, and closing it
  // by hand cannot cancel that navigation.
  const isLeaving = useNavigation().state !== 'idle'
  const { mask, pathname, search, state } = useLocation()
  const openedTemplate = mask && (state as TemplateDetailState)?.template
  const template = openedTemplate ?? (initialSelection && templateFromSelection(initialSelection))

  // The template stays on screen until the closing animation has finished.
  const [shownTemplate, setShownTemplate] = useState(template)
  if (template && template.id !== shownTemplate?.id) setShownTemplate(template)

  const value = useMemo(
    () => ({
      open: (next: MarketplaceTemplate) => {
        void navigate(
          // The browser's query, because the router's can keep a param that nuqs has removed.
          { pathname, search: window.location.search },
          {
            mask: buildTemplateDetailHref(next),
            preventScrollReset: true,
            state: { template: next } satisfies TemplateDetailState,
          },
        )
      },
    }),
    [navigate, pathname],
  )

  return (
    <TemplateDetailRouteContext value={value}>
      {children}
      <Dialog
        open={Boolean(template) && !isLeaving}
        onOpenChange={(nextOpen) => {
          if (nextOpen) return
          void navigate(mask ? { pathname, search } : '/templates', { preventScrollReset: true })
        }}
      >
        {shownTemplate && (
          <TemplateDetailDialogContent
            template={shownTemplate}
            onInstall={() => {
              void navigate(`/apps?template-id=${encodeURIComponent(shownTemplate.id)}`)
            }}
          />
        )}
      </Dialog>
    </TemplateDetailRouteContext>
  )
}
