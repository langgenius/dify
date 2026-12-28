import type {
  ToastActionProps,
  ToastApi,
  ToasterProps,
  ToastLabels,
  ToastManager,
  ToastOptions,
  ToastPromiseOptions,
  ToastType,
  ToastUpdateOptions,
  TypedToastOptions,
} from '@langgenius/dify-ui/toast'
import { createToast, createToastManager, Toaster } from '@langgenius/dify-ui/toast'
import { expectTypeOf } from 'vite-plus/test'

type ExportResult = {
  fileName: string
  bytes: number
}

export function toastTypeContracts() {
  const manager = createToastManager()
  expectTypeOf(manager).toEqualTypeOf<ToastManager>()

  const toast = createToast(manager)
  expectTypeOf(toast).toEqualTypeOf<ToastApi>()
  expectTypeOf<ToastType>().toEqualTypeOf<'success' | 'error' | 'warning' | 'info'>()

  const actionProps: ToastActionProps = {
    children: 'Undo',
    variant: 'primary',
    onClick: () => {},
  }
  const typedOptions: TypedToastOptions = {
    description: 'Stored in workspace history',
    timeout: 4000,
    actionProps,
  }
  const fullOptions: ToastOptions = {
    type: 'info',
    ...typedOptions,
  }
  const updateOptions: ToastUpdateOptions = {
    type: 'success',
    title: 'Updated',
    actionProps: { children: 'Open', variant: 'secondary-accent' },
  }

  const mainId = toast('Saved', fullOptions)
  expectTypeOf(mainId).toEqualTypeOf<string>()
  const shortcutIds = [
    toast.success('Saved'),
    toast.error('Failed', typedOptions),
    toast.warning('Check settings', { description: 'Optional fields missing' }),
    toast.info('Synced'),
  ]
  toast.update(mainId, updateOptions)
  toast.dismiss(mainId)
  toast.dismiss()

  const promiseOptions: ToastPromiseOptions<ExportResult> = {
    loading: 'Exporting workflow',
    success: (result) => {
      expectTypeOf(result).toEqualTypeOf<ExportResult>()
      return {
        title: `Exported ${result.fileName}`,
        description: `${result.bytes} bytes`,
      }
    },
    error: (error) => {
      expectTypeOf(error).toEqualTypeOf<unknown>()
      return 'Export failed'
    },
  }
  const promiseResult = toast.promise(
    Promise.resolve<ExportResult>({ fileName: 'app.yml', bytes: 128 }),
    promiseOptions,
  )
  expectTypeOf(promiseResult).toEqualTypeOf<Promise<ExportResult>>()
  void toast.promise(Promise.resolve(), {
    loading: { id: mainId, title: 'Exporting workflow' },
    success: 'Exported',
    error: 'Export failed',
  })

  const fullLabels: ToastLabels = {
    notifications: 'Notifications',
    close: 'Close notification',
  }
  const toaster = (
    <Toaster toastManager={manager} timeout={3000} limit={5} side="bottom" labels={fullLabels} />
  )
  const topToaster = <Toaster toastManager={manager} side="top" />
  const partialLabelsToaster = <Toaster toastManager={manager} labels={{ close: 'Dismiss' }} />
  expectTypeOf<ToasterProps['toastManager']>().toEqualTypeOf<ToastManager>()
  expectTypeOf<ToasterProps['side']>().toEqualTypeOf<'top' | 'bottom' | undefined>()
  expectTypeOf<ToasterProps['labels']>().toEqualTypeOf<Partial<ToastLabels> | undefined>()

  // @ts-expect-error Main toast call requires an options object with type.
  toast('Missing options')
  // @ts-expect-error Main toast call requires type in options.
  toast('Missing type', { description: 'No type provided' })
  // @ts-expect-error Main toast call reserves loading for toast.promise.
  toast('Working', { type: 'loading' })
  // @ts-expect-error Shortcut methods fix type and disallow overriding it.
  toast.success('Saved', { type: 'success' })
  // @ts-expect-error Shortcut methods disallow reserved loading type.
  toast.info('Working', { type: 'loading' })
  // @ts-expect-error Update options disallow reserved loading type.
  toast.update(mainId, { type: 'loading' })
  void toast.promise(Promise.resolve(), {
    // @ts-expect-error Promise loading options keep the reserved loading type.
    loading: { title: 'Exporting workflow', type: 'info' },
    success: 'Exported',
    error: 'Export failed',
  })
  // @ts-expect-error Toaster requires a toastManager instance.
  const missingManagerToaster = <Toaster timeout={3000} />
  // @ts-expect-error Toaster no longer accepts a viewport offset prop.
  const removedOffsetToaster = <Toaster toastManager={manager} offset={{ top: 16 }} />
  // @ts-expect-error Toaster side only accepts top or bottom.
  const invalidSideToaster = <Toaster toastManager={manager} side="left" />
  // @ts-expect-error Toaster labels only accepts known ToastLabels keys.
  const invalidLabelsToaster = <Toaster toastManager={manager} labels={{ dismiss: 'Dismiss' }} />

  return {
    shortcutIds,
    toaster,
    topToaster,
    partialLabelsToaster,
    missingManagerToaster,
    removedOffsetToaster,
    invalidSideToaster,
    invalidLabelsToaster,
  }
}
