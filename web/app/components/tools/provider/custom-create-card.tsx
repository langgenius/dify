import type { SheetActions } from '@langgenius/dify-ui/sheet'
import { Button } from '@langgenius/dify-ui/button'
import { Sheet, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { CreateCustomToolSheetContent } from '@/app/components/tools/edit-custom-collection-modal/create-sheet-content'
import { useCanManageTools } from '@/app/components/tools/hooks/use-tool-permissions'
import { useDocLink } from '@/context/i18n'
import { CreateEntryCard, CreateEntryCardButton } from './create-entry-card'

export function NewCustomToolButton() {
  const { t } = useTranslation(['tools'])
  const canManageTools = useCanManageTools()
  const actionsRef = useRef<SheetActions>(null)

  if (!canManageTools) return null

  return (
    <Sheet actionsRef={actionsRef} disablePointerDismissal>
      <SheetTrigger
        render={
          <Button
            variant="secondary"
            className="px-3!"
            title={t(($) => $.addSwaggerAPIAsTool, { ns: 'tools' })}
          />
        }
      >
        <span aria-hidden className="i-ri-add-line size-4 shrink-0" />
        {t(($) => $.addSwaggerAPIAsTool, { ns: 'tools' })}
      </SheetTrigger>
      <CreateCustomToolSheetContent onCreated={() => actionsRef.current?.close()} />
    </Sheet>
  )
}

export function CustomCreateCard({ stepByStepTourTarget }: { stepByStepTourTarget?: string }) {
  const { t } = useTranslation(['tools'])
  const docLink = useDocLink()
  const canManageTools = useCanManageTools()
  const actionsRef = useRef<SheetActions>(null)

  if (!canManageTools) return null

  return (
    <CreateEntryCard
      className="min-w-0"
      linkText={t(($) => $.swaggerAPIAsToolTip, { ns: 'tools' })}
      linkUrl={docLink('/use-dify/workspace/tools#swagger-api')}
      stepByStepTourTarget={stepByStepTourTarget}
    >
      <Sheet actionsRef={actionsRef} disablePointerDismissal>
        <SheetTrigger
          render={
            <CreateEntryCardButton title={t(($) => $.createSwaggerAPIAsTool, { ns: 'tools' })} />
          }
        />
        <CreateCustomToolSheetContent onCreated={() => actionsRef.current?.close()} />
      </Sheet>
    </CreateEntryCard>
  )
}
