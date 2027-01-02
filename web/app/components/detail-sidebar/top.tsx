import { DetailSidebarReturnLink } from './return-link'
import { DetailSidebarSearchButton } from './search-button'
import { DetailSidebarToggleButton } from './toggle-button'

type DetailSidebarTopProps = {
  expand: boolean
  onToggle: () => void
  returnHref: string
  returnLabel: string
}

export function DetailSidebarTop({
  expand,
  onToggle,
  returnHref,
  returnLabel,
}: DetailSidebarTopProps) {
  return (
    <div
      className={
        expand ? 'flex items-center p-2' : 'flex w-full items-center justify-center px-3 pt-2 pb-1'
      }
    >
      {expand && (
        <>
          <DetailSidebarReturnLink href={returnHref}>{returnLabel}</DetailSidebarReturnLink>
          <DetailSidebarSearchButton />
        </>
      )}
      <DetailSidebarToggleButton expand={expand} onToggle={onToggle} />
    </div>
  )
}
