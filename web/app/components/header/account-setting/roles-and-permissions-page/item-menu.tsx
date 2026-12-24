import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useTranslation } from 'react-i18next'

export function ItemMenu({
  name,
  isBuiltin,
  onOpen,
  onDuplicate,
  onDelete,
}: {
  name: string
  isBuiltin: boolean
  onOpen: () => void
  onDuplicate: () => void
  onDelete: () => void
}) {
  const { t } = useTranslation(['common', 'permission'])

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
          {isBuiltin
            ? t(($) => $['operation.view'], { ns: 'common' })
            : t(($) => $['operation.edit'], { ns: 'common' })}
        </MenuItem>
        <MenuItem onClick={onDuplicate}>
          {t(($) => $['common.duplicateAction'], { ns: 'permission' })}
        </MenuItem>
        {!isBuiltin && (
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
