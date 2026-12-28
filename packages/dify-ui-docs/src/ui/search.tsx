import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useRouter } from '@tanstack/react-router'
import * as React from 'react'
import { PlatformModifier } from './search/platform-modifier'

const searchHandle = createDialogHandle()

const loadSearchDialogContent = () => import('./search/dialog')
const LazySearchDialogContent = React.lazy(() =>
  loadSearchDialogContent().then((module) => ({ default: module.SearchDialogContent })),
)

function prefetchSearchIndex() {
  void import('../search/client').then((module) => module.prefetchSearchIndex()).catch(() => {})
}

function prefetchSearch() {
  void loadSearchDialogContent().catch(() => {})
  prefetchSearchIndex()
}

function isEditableTarget(target: EventTarget | null) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable ||
      target.closest('input, textarea, select, [contenteditable]') !== null)
  )
}

function useSearchShortcut(inputRef: React.RefObject<HTMLInputElement | null>) {
  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return
      if (event.key === 'Escape' && searchHandle.isOpen && !inputRef.current) {
        event.preventDefault()
        searchHandle.close()
        return
      }
      const modifierK =
        event.key.toLowerCase() === 'k' && (event.metaKey || event.ctrlKey) && !event.altKey
      if (modifierK) {
        event.preventDefault()
        if (searchHandle.isOpen) searchHandle.close()
        else {
          prefetchSearch()
          searchHandle.open(null)
        }
        return
      }
      const slash =
        event.key === '/' &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        !isEditableTarget(event.target)
      if (!slash || searchHandle.isOpen) return
      event.preventDefault()
      prefetchSearch()
      searchHandle.open(null)
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [inputRef])
}

function isComposing(event: React.KeyboardEvent) {
  // oxlint-disable-next-line typescript/no-deprecated -- Safari reports IME Enter only through keyCode 229.
  return event.nativeEvent.isComposing || event.keyCode === 229
}

function focusHashTarget(hash: string) {
  const target = document.getElementById(decodeURIComponent(hash))
  if (!target) return
  if (!target.matches('a[href], button, input, select, textarea, [tabindex]'))
    target.setAttribute('tabindex', '-1')
  target.focus({ preventScroll: true })
}

function SearchDialog() {
  const router = useRouter()
  const inputRef = React.useRef<HTMLInputElement>(null)
  const navigatedRef = React.useRef(false)
  const [mounted, setMounted] = React.useState(false)
  useSearchShortcut(inputRef)

  const navigate = (url: string) => {
    const [pathname, hash] = url.split('#')
    const samePage = pathname === router.state.location.pathname
    navigatedRef.current = !samePage || Boolean(hash)
    searchHandle.close()
    void router.navigate({ href: url }).then(() => {
      if (samePage && hash) requestAnimationFrame(() => focusHashTarget(hash))
    })
  }

  return (
    <Dialog
      handle={searchHandle}
      onOpenChange={(open) => {
        if (open) {
          navigatedRef.current = false
          setMounted(true)
        }
      }}
    >
      {mounted && (
        <React.Suspense fallback={null}>
          <LazySearchDialogContent
            inputRef={inputRef}
            navigatedRef={navigatedRef}
            onClose={() => searchHandle.close()}
            onNavigate={navigate}
          />
        </React.Suspense>
      )}
    </Dialog>
  )
}

function SearchTrigger({ variant }: { variant: 'field' | 'icon' }) {
  if (variant === 'icon') {
    return (
      <Tooltip>
        <TooltipTrigger
          render={
            <DialogTrigger
              handle={searchHandle}
              onPointerEnter={prefetchSearch}
              onFocus={prefetchSearch}
              render={
                <IconButton size="lg" aria-label="Search docs">
                  <span aria-hidden="true" className="i-ri-search-line size-5" />
                </IconButton>
              }
            />
          }
        />
        <TooltipContent>Search</TooltipContent>
      </Tooltip>
    )
  }
  return (
    <DialogTrigger
      handle={searchHandle}
      onPointerEnter={prefetchSearch}
      onFocus={prefetchSearch}
      aria-keyshortcuts="Meta+K Control+K /"
      className="flex h-8 w-64 items-center gap-2 rounded-lg border-[0.5px] border-transparent bg-components-input-bg-normal ps-2 pe-1.5 system-sm-regular text-text-secondary hover:bg-components-input-bg-hover data-popup-open:border-components-input-border-active data-popup-open:bg-components-input-bg-active data-popup-open:shadow-xs"
    >
      <span aria-hidden="true" className="i-ri-search-line size-4 shrink-0" />
      Search docs
      <KbdGroup aria-hidden="true" className="ms-auto">
        <PlatformModifier />
        <Kbd>K</Kbd>
      </KbdGroup>
    </DialogTrigger>
  )
}

export { focusHashTarget, isComposing, SearchDialog, searchHandle, SearchTrigger }
