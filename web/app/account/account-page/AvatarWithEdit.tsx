import type { AvatarProps } from '@langgenius/dify-ui/avatar'
import type { ImageIconInputValue } from '@/app/components/base/icon-picker/image-input'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Separator } from '@langgenius/dify-ui/separator'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ImageIconInput } from '@/app/components/base/icon-picker/image-input'
import { toast } from '@/app/notifications'
import { DISABLE_UPLOAD_IMAGE_AS_ICON } from '@/config'
import { isAppAccessError } from '@/features/app-access-error/state'
import { isAbortError } from '@/service/client-error'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getAvatarInitial } from '@/utils/avatar'
import { getErrorMessage } from '@/utils/error-message'
import { createAvatarImageFile, createCroppedAvatarImage } from './avatar-image'

const AVATAR_MAX_FILE_SIZE_MB = 3
const AVATAR_MAX_FILE_SIZE_BYTES = AVATAR_MAX_FILE_SIZE_MB * 1024 * 1024

type AvatarWithEditProps = {
  avatar: string | null
  name: string
  size?: AvatarProps['size']
}

const AvatarWithEdit = ({ avatar, name, size }: AvatarWithEditProps) => {
  const { t } = useTranslation(['app', 'common'])
  const describeRequestError = useRequestErrorDescriber()
  const { mutateAsync: updateProfile } = useMutation(
    consoleQuery.account.profile.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: uploadFile } = useMutation(
    consoleQuery.files.upload.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )

  const [inputImageInfo, setInputImageInfo] = useState<ImageIconInputValue | null>(null)
  const [isShowAvatarPicker, setIsShowAvatarPicker] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [isShowDeleteConfirm, setIsShowDeleteConfirm] = useState(false)
  const uploadRequestIdRef = useRef(0)

  const canDeleteAvatar = !!avatar

  useEffect(
    () => () => {
      uploadRequestIdRef.current += 1
    },
    [],
  )

  const closeAvatarPicker = useCallback(() => {
    uploadRequestIdRef.current += 1
    setIsShowAvatarPicker(false)
    setUploading(false)
  }, [])

  const handleDeleteAvatar = useCallback(async () => {
    try {
      await updateProfile({ body: { avatar: '' } })
      setIsShowDeleteConfirm(false)
    } catch (e) {
      toast.error(getErrorMessage(e))
    }
  }, [updateProfile])

  const handleDeleteAvatarClick = useCallback(() => {
    closeAvatarPicker()
    setIsShowDeleteConfirm(true)
  }, [closeAvatarPicker])

  const handleSelect = useCallback(async () => {
    if (!inputImageInfo || uploading) return
    const requestId = ++uploadRequestIdRef.current
    setUploading(true)
    try {
      let file: File
      try {
        if (inputImageInfo.type === 'file') {
          file = inputImageInfo.file
        } else {
          const blob = await createCroppedAvatarImage(
            inputImageInfo.url,
            inputImageInfo.area,
            inputImageInfo.fileName,
          )
          file = createAvatarImageFile(blob, inputImageInfo.fileName)
        }
      } catch {
        if (uploadRequestIdRef.current === requestId)
          toast.error(t(($) => $['imageUploader.uploadFromComputerReadError'], { ns: 'common' }))
        return
      }

      if (uploadRequestIdRef.current !== requestId) return

      if (file.size > AVATAR_MAX_FILE_SIZE_BYTES) {
        toast.error(
          t(($) => $['imageUploader.uploadFromComputerLimit'], {
            ns: 'common',
            size: AVATAR_MAX_FILE_SIZE_MB,
          }),
        )
        return
      }

      let uploadedFileId: string
      try {
        const uploaded = await uploadFile({ body: { file } })
        uploadedFileId = uploaded.id
      } catch (error) {
        if (
          uploadRequestIdRef.current === requestId &&
          !isAppAccessError(error) &&
          !isAbortError(error)
        ) {
          toast.error(
            describeRequestError(
              error,
              t(($) => $['imageUploader.uploadFromComputerUploadError'], { ns: 'common' }),
            ),
          )
        }
        return
      }

      if (uploadRequestIdRef.current !== requestId) return

      try {
        await updateProfile({ body: { avatar: uploadedFileId } })
        if (uploadRequestIdRef.current === requestId) {
          setInputImageInfo(null)
          setIsShowAvatarPicker(false)
        }
      } catch (error) {
        if (uploadRequestIdRef.current === requestId) toast.error(getErrorMessage(error))
      }
    } finally {
      if (uploadRequestIdRef.current === requestId) setUploading(false)
    }
  }, [describeRequestError, inputImageInfo, t, updateProfile, uploadFile, uploading])

  if (DISABLE_UPLOAD_IMAGE_AS_ICON) {
    return (
      <Avatar size={size} aria-hidden="true">
        <AvatarFallback>{getAvatarInitial(name)}</AvatarFallback>
        <AvatarImage src={avatar || undefined} alt="" />
      </Avatar>
    )
  }

  return (
    <>
      <div>
        <button
          type="button"
          aria-label={t(($) => $['avatar.editAction'], { ns: 'common' })}
          className="group relative inline-flex overflow-hidden rounded-full border-none bg-transparent p-0 outline-hidden hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid active:opacity-80"
          onClick={() => {
            setInputImageInfo(null)
            setIsShowAvatarPicker(true)
          }}
        >
          <Avatar size={size} aria-hidden="true">
            <AvatarFallback>{getAvatarInitial(name)}</AvatarFallback>
            <AvatarImage src={avatar || undefined} alt="" />
          </Avatar>
          <span className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-full bg-black/50 text-white opacity-0 group-hover:opacity-100 motion-safe:transition-opacity">
            <span aria-hidden="true" className="i-ri-pencil-line size-5" />
          </span>
        </button>
      </div>

      <Dialog open={isShowAvatarPicker} onOpenChange={(open) => !open && closeAvatarPicker()}>
        <DialogContent className="w-90.5">
          <DialogTitle className="sr-only">
            {t(($) => $['avatar.editAction'], { ns: 'common' })}
          </DialogTitle>
          <ImageIconInput onChange={setInputImageInfo} cropShape="round" disabled={uploading} />
          <Separator decorative className="m-0 h-[0.5px]" />

          <div className="flex w-full items-center justify-center gap-2 p-3">
            {canDeleteAvatar && (
              <Button tone="destructive" className="shrink-0" onClick={handleDeleteAvatarClick}>
                {t(($) => $['operation.delete'], { ns: 'common' })}
              </Button>
            )}
            <Button className="min-w-0 flex-1" onClick={closeAvatarPicker}>
              {t(($) => $['iconPicker.cancel'], { ns: 'app' })}
            </Button>

            <Button
              variant="primary"
              className="min-w-0 flex-1"
              disabled={!inputImageInfo}
              loading={uploading}
              onClick={() => void handleSelect()}
            >
              {t(($) => $['iconPicker.ok'], { ns: 'app' })}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog
        open={isShowDeleteConfirm}
        onOpenChange={(open) => !open && setIsShowDeleteConfirm(false)}
      >
        <DialogContent className="w-90.5">
          <DialogHeader>
            <DialogTitle>{t(($) => $['avatar.deleteTitle'], { ns: 'common' })}</DialogTitle>
          </DialogHeader>
          <DialogBody>
            <p className="text-text-secondary">
              {t(($) => $['avatar.deleteDescription'], { ns: 'common' })}
            </p>
          </DialogBody>
          <DialogFooter>
            <Button className="w-full" onClick={() => setIsShowDeleteConfirm(false)}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </Button>

            <Button
              variant="primary"
              tone="destructive"
              className="w-full"
              onClick={() => void handleDeleteAvatar()}
            >
              {t(($) => $['operation.delete'], { ns: 'common' })}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

export default AvatarWithEdit
