import type { CSSProperties } from 'react'
import type { NotionPageRow as NotionPageRowData, NotionPageSelectionMode } from './types'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { Radio } from '@langgenius/dify-ui/radio-group'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import NotionIcon from '@/app/components/base/notion-icon'

type NotionPageRowProps = {
  checked: boolean
  disabled: boolean
  isPreviewed: boolean
  onPreview: (pageId: string) => void
  onSelect: (pageId: string) => void
  onToggle: (pageId: string) => void
  row: NotionPageRowData
  searchValue: string
  selectionMode: NotionPageSelectionMode
  showPreview: boolean
  style: CSSProperties
}

const NotionPageRow = ({
  checked,
  disabled,
  isPreviewed,
  onPreview,
  onSelect,
  onToggle,
  row,
  searchValue,
  selectionMode,
  showPreview,
  style,
}: NotionPageRowProps) => {
  const { t } = useTranslation(['common'])
  const pageId = row.page.page_id
  const breadcrumbs = row.ancestors.length
    ? [...row.ancestors, row.page.page_name]
    : [row.page.page_name]

  return (
    <div
      className={cn(
        'group flex cursor-pointer items-center rounded-md ps-2 pe-0.5 hover:bg-state-base-hover',
        isPreviewed && 'bg-state-base-hover',
      )}
      style={style}
      data-testid={`notion-page-row-${pageId}`}
    >
      {selectionMode === 'multiple' ? (
        <Checkbox
          className="me-2 shrink-0"
          checked={checked}
          disabled={disabled}
          aria-label={row.page.page_name}
          onCheckedChange={() => onSelect(pageId)}
        />
      ) : (
        <Radio
          className="me-2 shrink-0"
          value={pageId}
          disabled={disabled}
          aria-label={row.page.page_name}
        />
      )}
      {!searchValue && row.hasChild && (
        <button
          type="button"
          aria-expanded={row.expand}
          aria-label={row.page.page_name}
          className="me-1 flex size-5 shrink-0 items-center justify-center rounded-md border-0 bg-transparent p-0 hover:bg-components-button-ghost-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          style={{ marginLeft: row.depth * 8 }}
          onClick={() => onToggle(pageId)}
          data-testid={`notion-page-toggle-${pageId}`}
        >
          {row.expand ? (
            <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
          ) : (
            <span
              aria-hidden="true"
              className="i-ri-arrow-right-s-line size-4 text-text-tertiary"
            />
          )}
        </button>
      )}
      {!searchValue && !row.hasChild && row.parentExists && (
        <div className="me-1 size-5 shrink-0" style={{ marginLeft: row.depth * 8 }} />
      )}
      <NotionIcon decorative className="me-1 shrink-0" type="page" src={row.page.page_icon} />
      <div
        className="grow truncate text-[13px] leading-4 font-medium text-text-secondary"
        title={row.page.page_name}
      >
        {row.page.page_name}
      </div>
      {showPreview && (
        <button
          type="button"
          className="ms-1 flex h-6 shrink-0 items-center rounded-md border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg px-2 text-xs leading-4 font-medium text-components-button-secondary-text shadow-xs shadow-shadow-shadow-3 backdrop-blur-[10px] not-group-hover:not-group-focus-within:sr-only hover:border-components-button-secondary-border-hover hover:bg-components-button-secondary-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          onClick={() => onPreview(pageId)}
          data-testid={`notion-page-preview-${pageId}`}
        >
          {t(($) => $['dataSource.notion.selector.preview'], { ns: 'common' })}
        </button>
      )}
      {searchValue && (
        <div
          className="ms-1 max-w-30 shrink-0 truncate text-xs text-text-quaternary"
          title={breadcrumbs.join(' / ')}
        >
          {breadcrumbs.join(' / ')}
        </div>
      )}
    </div>
  )
}

export default memo(NotionPageRow)
