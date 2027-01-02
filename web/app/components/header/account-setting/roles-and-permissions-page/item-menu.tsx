import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useTranslation } from 'react-i18next'

export function ItemMenu({
  name,
  isBuiltin,
  readOnly = false,
  onOpen,
  onDuplicate,
  onDelete,
}: {
  name: string
  isBuiltin: boolean
  readOnly?: boolean
  onOpen: () => void
  onDuplicate: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation(['common', 'permission'])
  const isReadOnly = isBuiltin || readOnly

  return (
    <Menu>
      <MenuTrigger
        render={
          <IconButton
            size="lg"
            aria-label={`${t(($) => $['operation.moreActions'], { ns: 'common' })} ${name}`}
            className="data-popup-open:bg-state-base-hover"
          >
            <span aria-hidden className="i-ri-more-fill size-4" />
          </IconButton>
        }
      />
      <MenuContent align="end" className="min-w-40">
        <MenuItem onClick={onOpen}>
          {isReadOnly
            ? t(($) => $['operation.view'], { ns: 'common' })
            : t(($) => $['operation.edit'], { ns: 'common' })}
        </MenuItem>
        <MenuItem disabled={readOnly} onClick={onDuplicate}>
          {t(($) => $['common.duplicateAction'], { ns: 'permission' })}
        </MenuItem>
        {!isReadOnly && (
          <>
            <MenuSeparator />
            <MenuItem variant="destructive" onClick={onDelete}>
              {t(($) => $['operation.delete'], { ns: 'common' })}
            </MenuItem>
          </>
        )}
      </MenuContent>
    </Menu>
  )
}
