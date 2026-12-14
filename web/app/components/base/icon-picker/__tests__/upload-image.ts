import type { Locator } from 'vite-plus/test/browser'
import { page, userEvent } from 'vite-plus/test/browser'

/** The picker itself is native UI; files arrive through the hidden input it fills. */
export async function uploadImage(file: File, scope: Pick<Locator, 'getByTestId'> = page) {
  const dropArea = scope.getByTestId('image-drop')
  await expect.element(dropArea).toBeInTheDocument()
  await userEvent.upload(
    dropArea.element().querySelector<HTMLInputElement>('input[type="file"]')!,
    file,
  )
}
