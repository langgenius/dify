import {
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { toCustomCollectionCreateBody } from '../utils/request-body'
import { CustomCollectionForm } from './index'

type CreateCustomToolSheetContentProps = {
  onCreated: () => void
}

export function CreateCustomToolSheetContent(props: CreateCustomToolSheetContentProps) {
  const { t } = useTranslation(['common', 'tools'])

  return (
    <SheetContent className="w-160">
      <SheetHeader>
        <SheetTitle>{t(($) => $['createTool.title'], { ns: 'tools' })}</SheetTitle>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <CustomToolCreator {...props} />
    </SheetContent>
  )
}

function CustomToolCreator({ onCreated }: CreateCustomToolSheetContentProps) {
  const creation = useMutation(
    consoleQuery.workspaces.current.toolProvider.api.add.post.mutationOptions(),
  )

  return (
    <CustomCollectionForm
      isSaving={creation.isPending}
      onSave={(collection) => {
        if (creation.isPending) return
        creation.mutate(
          { body: toCustomCollectionCreateBody(collection) },
          { onSuccess: onCreated },
        )
      }}
    />
  )
}
