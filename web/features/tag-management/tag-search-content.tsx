import type { TagType } from '@dify/contracts/api/console/tags/types.gen'
import type { TagComboboxItem } from './tag-option'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  SelectClear,
  SelectEmpty,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectSeparator,
} from '@langgenius/dify-ui/select'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { hasPermission } from '@/utils/permission'
import { getTagManagePermissionKey } from './permissions'
import { isCreateTagOption } from './tag-option'

type TagSearchContentProps = {
  type: TagType
  items: readonly TagComboboxItem[]
  listLabel?: string
  nameTooLong?: boolean
  isTagCatalogEmpty?: boolean
  onOpenTagManagement?: () => void
  onClose?: () => void
  canBindOrUnbindTags?: boolean
  requiresTargetEditPermission?: boolean
  showTagManagement?: boolean
  allowCreate?: boolean
}

type TagSearchContentViewProps = TagSearchContentProps & {
  canManageTags: boolean
}

export const TagSearchContentView = ({
  type,
  items,
  listLabel,
  nameTooLong = false,
  isTagCatalogEmpty = false,
  onOpenTagManagement,
  onClose,
  canBindOrUnbindTags = false,
  requiresTargetEditPermission = false,
  showTagManagement = true,
  allowCreate = true,
  canManageTags,
}: TagSearchContentViewProps) => {
  const { t } = useTranslation(['common'])
  const canChangeBindings = requiresTargetEditPermission
    ? canBindOrUnbindTags
    : canBindOrUnbindTags || canManageTags
  const canCreate = allowCreate && canManageTags
  const isCardTagSelector = allowCreate && (type === 'agent' || type === 'app')
  const placeholder = canCreate
    ? t(($) => $['tag.selectorPlaceholder'], { ns: 'common' })
    : t(($) => $['tag.searchTags'], { ns: 'common' })
  const accessibleListLabel = listLabel ?? t(($) => $['tag.tags'], { ns: 'common' })
  const showEmptyCatalog = isCardTagSelector && isTagCatalogEmpty
  const emptyMessage = showEmptyCatalog
    ? canCreate
      ? t(($) => $['tag.noTagsYetCreateHint'])
      : t(($) => $['tag.noTagsYet'])
    : t(($) => $['tag.noTag'])

  return (
    <>
      <SelectInputGroup>
        <span
          aria-hidden="true"
          className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
        />
        <SelectInput
          aria-label={placeholder}
          aria-invalid={nameTooLong || undefined}
          placeholder={placeholder}
          enterKeyHint="search"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
        />
        <SelectClear />
      </SelectInputGroup>
      {!nameTooLong ? (
        <SelectEmpty className="p-1">
          <div className="flex flex-col items-center gap-y-1 p-3">
            <span
              className={cn(
                'size-6 text-text-quaternary',
                showEmptyCatalog
                  ? 'i-ri-price-tag-3-line'
                  : 'i-custom-vender-line-financeAndECommerce-tag-01',
              )}
              aria-hidden="true"
            />
            <p className="text-center system-xs-regular wrap-break-word text-text-tertiary">
              {emptyMessage}
            </p>
          </div>
        </SelectEmpty>
      ) : null}
      <SelectList aria-label={accessibleListLabel} className="max-h-58">
        {items.map((tag) => {
          if (isCreateTagOption(tag)) {
            if (!canCreate) return null
            return (
              <SelectItem<string> key={tag.id} value={tag.id} label={tag.name}>
                <SelectItemText className="flex items-center gap-x-1">
                  <span
                    aria-hidden="true"
                    className="i-ri-add-line size-4 shrink-0 text-text-tertiary"
                  />
                  <span className="min-w-0 grow truncate px-1">
                    {`${t(($) => $['tag.create'], { ns: 'common' })} `}
                    <span className="font-medium">{`'${tag.name}'`}</span>
                  </span>
                </SelectItemText>
              </SelectItem>
            )
          }

          return (
            <SelectItem<string>
              key={tag.id}
              value={tag.id}
              label={tag.name}
              disabled={!canChangeBindings}
            >
              <SelectItemText title={tag.name}>{tag.name}</SelectItemText>
              <SelectItemIndicator />
            </SelectItem>
          )
        })}
      </SelectList>
      {canManageTags && showTagManagement ? (
        <>
          <SelectSeparator />
          <div className="p-1">
            <Button
              variant="ghost"
              size="md"
              className="w-full justify-start gap-x-1 px-2 py-1.5 text-start"
              onClick={() => {
                onOpenTagManagement?.()
                onClose?.()
              }}
            >
              <span
                className="i-custom-vender-line-financeAndECommerce-tag-01 size-4 text-text-tertiary"
                aria-hidden="true"
              />
              <span className="min-w-0 grow truncate px-1 system-md-regular text-text-secondary">
                {t(($) => $['tag.manageTags'], { ns: 'common' })}
              </span>
            </Button>
          </div>
        </>
      ) : null}
    </>
  )
}

export const TagSearchContent = (props: TagSearchContentProps) => {
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canManageTags = hasPermission(
    workspacePermissionKeys,
    getTagManagePermissionKey(props.type),
  )

  return <TagSearchContentView {...props} canManageTags={canManageTags} />
}
