import { cn } from '@langgenius/dify-ui/cn'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router'
import { markMarketplaceSiteSearch } from '@/utils/marketplace-site-track'

type MarketplaceLiveSearchProps = {
  action: string
  className?: string
  language?: string
  placeholder: string
  preserveParams?: {
    tags?: string[]
    languages?: string[]
  }
  query: string
}

export default function MarketplaceLiveSearch({
  action,
  className,
  language,
  placeholder,
  preserveParams,
  query,
}: MarketplaceLiveSearchProps) {
  const navigate = useNavigate()
  const [value, setValue] = useState(query)
  const debouncedSearch = useDebouncedValue(value.trim(), 300)
  const routedSearchRef = useRef(query.trim())
  const search = useCallback(
    (nextQuery: string) => {
      if (nextQuery) markMarketplaceSiteSearch(nextQuery)
      const searchParams = new URLSearchParams()
      if (nextQuery) searchParams.set('q', nextQuery)
      if (language) searchParams.set('language', language)
      if (preserveParams?.tags?.length) searchParams.set('tags', preserveParams.tags.join(','))
      if (preserveParams?.languages?.length)
        searchParams.set('languages', preserveParams.languages.join(','))
      const queryString = searchParams.toString()

      void navigate(`${action}${queryString ? `?${queryString}` : ''}`, {
        replace: true,
        preventScrollReset: true,
      })
    },
    [action, language, preserveParams, navigate],
  )

  useEffect(() => {
    if (debouncedSearch === routedSearchRef.current) return

    routedSearchRef.current = debouncedSearch
    search(debouncedSearch)
  }, [debouncedSearch, search])

  return (
    <form
      action={action}
      className={cn('relative shrink-0', className)}
      onSubmit={(event) => {
        event.preventDefault()
        const nextQuery = value.trim()
        routedSearchRef.current = nextQuery
        search(nextQuery)
      }}
    >
      <span
        aria-hidden
        className="pointer-events-none absolute inset-s-3 top-1/2 i-ri-search-line size-4 -translate-y-1/2 text-text-tertiary"
      />
      <input
        type="search"
        name="q"
        autoComplete="off"
        aria-label={placeholder}
        value={value}
        onChange={(event) => setValue(event.target.value)}
        placeholder={placeholder}
        className="h-9 w-full rounded-[10px] border border-transparent bg-components-input-bg-normal py-2 ps-9 pe-3 text-sm text-text-primary outline-none placeholder:text-text-quaternary hover:border-components-input-border-hover focus:border-components-input-border-active"
      />
      {language && <input type="hidden" name="language" value={language} />}
    </form>
  )
}
