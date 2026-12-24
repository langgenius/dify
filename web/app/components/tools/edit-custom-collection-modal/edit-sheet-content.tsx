import {
  SheetBody,
  SheetContent,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
} from '@langgenius/dify-ui/sheet'
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { selectCustomCollection } from '../utils/query-select'
import { toCustomCollectionUpdateBody } from '../utils/request-body'
import { CustomCollectionForm } from './index'

type EditCustomToolSheetContentProps = {
  /** The name the provider is stored under. */
  provider: string
  onSaved: () => void
  onDeleted: () => void
}

export function EditCustomToolSheetContent(props: EditCustomToolSheetContentProps) {
  const { t } = useTranslation(['common', 'tools'])

  return (
    <SheetContent className="w-160">
      <SheetHeader>
        <SheetTitle>{t(($) => $['createTool.editTitle'], { ns: 'tools' })}</SheetTitle>
        <SheetHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
      </SheetHeader>
      <CustomToolEditor {...props} />
    </SheetContent>
  )
}

function CustomToolEditor({ provider, onSaved, onDeleted }: EditCustomToolSheetContentProps) {
  const collectionQuery = useQuery(
    consoleQuery.workspaces.current.toolProvider.api.get.get.queryOptions({
      input: { query: { provider } },
      select: selectCustomCollection,
      // Renaming the provider changes the key while the saved sheet closes.
      placeholderData: keepPreviousData,
      meta: { errorToast: false },
    }),
  )
  const update = useMutation(
    consoleQuery.workspaces.current.toolProvider.api.update.post.mutationOptions(),
  )

  // The form replaces the whole stored provider, so it opens only on the loaded one.
  if (!collectionQuery.data)
    return (
      <SheetBody>
        {collectionQuery.isLoadingError ? (
          <LoadError
            isRetrying={collectionQuery.isFetching}
            onRetry={() => void collectionQuery.refetch()}
          />
        ) : (
          <LoadingPlaceholder className="h-full" />
        )}
      </SheetBody>
    )

  return (
    <CustomCollectionForm
      payload={{ ...collectionQuery.data, provider }}
      isSaving={update.isPending}
      onSave={(collection) => {
        if (update.isPending) return
        update.mutate({ body: toCustomCollectionUpdateBody(collection) }, { onSuccess: onSaved })
      }}
      onDeleted={onDeleted}
    />
  )
}
