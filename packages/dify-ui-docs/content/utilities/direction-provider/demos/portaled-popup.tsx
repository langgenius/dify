import { Button } from '@langgenius/dify-ui/button'
import { DirectionProvider, useDirection } from '@langgenius/dify-ui/direction-provider'
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuSubmenu,
  MenuSubmenuTrigger,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'

const folders = ['وثائق المنتج', 'تذاكر الدعم', 'ملاحظات الإصدار']

function DocumentMenu() {
  const direction = useDirection()

  return (
    <Menu>
      <MenuTrigger
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        إجراءات المستند
        <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4 text-text-tertiary" />
      </MenuTrigger>
      <MenuContent dir={direction} lang="ar" className="w-48">
        <MenuItem>إعادة التسمية</MenuItem>
        <MenuItem>تنزيل</MenuItem>
        <MenuSubmenu>
          <MenuSubmenuTrigger>نقل إلى</MenuSubmenuTrigger>
          <MenuContent dir={direction} lang="ar" className="w-44">
            {folders.map((folder) => (
              <MenuItem key={folder}>{folder}</MenuItem>
            ))}
          </MenuContent>
        </MenuSubmenu>
        <MenuSeparator />
        <MenuItem variant="destructive">حذف</MenuItem>
      </MenuContent>
    </Menu>
  )
}

export function DirectionProviderPortaledPopupDemo() {
  return (
    <DirectionProvider direction="rtl">
      <div dir="rtl" lang="ar">
        <DocumentMenu />
      </div>
    </DirectionProvider>
  )
}
