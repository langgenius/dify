import type {
  AvatarFallbackProps,
  AvatarGroupCountProps,
  AvatarGroupProps,
  AvatarImageProps,
  AvatarProps,
  AvatarSize,
} from '@langgenius/dify-ui/avatar'
import type * as React from 'react'
import {
  Avatar,
  AvatarFallback,
  AvatarGroup,
  AvatarGroupCount,
  AvatarImage,
} from '@langgenius/dify-ui/avatar'
import { expectTypeOf } from 'vite-plus/test'

export function avatarTypeContracts(
  spanRef: React.Ref<HTMLSpanElement>,
  imgRef: React.Ref<HTMLImageElement>,
) {
  expectTypeOf<AvatarSize>().toEqualTypeOf<
    'xxs' | 'xs' | 'sm' | 'md' | 'lg' | 'xl' | '2xl' | '3xl'
  >()
  expectTypeOf<AvatarProps['size']>().toEqualTypeOf<AvatarSize | undefined>()
  expectTypeOf<AvatarGroupProps['size']>().toEqualTypeOf<AvatarSize | undefined>()
  expectTypeOf<AvatarGroupCountProps['size']>().toEqualTypeOf<AvatarSize | undefined>()
  expectTypeOf<AvatarFallbackProps['delay']>().toEqualTypeOf<number | undefined>()
  expectTypeOf<AvatarImageProps['keepMounted']>().toEqualTypeOf<boolean | undefined>()

  const group = (
    <AvatarGroup ref={spanRef} size="sm" className="gap-0">
      <Avatar
        ref={spanRef}
        size="xl"
        role="img"
        aria-label="Alex Doe"
        className={(state) => {
          expectTypeOf(state.imageLoadingStatus).toEqualTypeOf<
            'idle' | 'loading' | 'loaded' | 'error'
          >()
          return state.imageLoadingStatus === 'error' ? 'bg-state-destructive-hover' : undefined
        }}
        style={(state) => ({
          opacity: state.imageLoadingStatus === 'loading' ? 0.8 : 1,
        })}
      >
        <AvatarFallback
          ref={spanRef}
          delay={150}
          className={(state) => {
            expectTypeOf(state.imageLoadingStatus).toEqualTypeOf<
              'idle' | 'loading' | 'loaded' | 'error'
            >()
            return undefined
          }}
        >
          AD
        </AvatarFallback>
        <AvatarImage
          ref={imgRef}
          src="/avatar.png"
          alt=""
          keepMounted
          loading="lazy"
          onLoadingStatusChange={(status) => {
            expectTypeOf(status).toEqualTypeOf<'idle' | 'loading' | 'loaded' | 'error'>()
          }}
          className={(state) => {
            expectTypeOf(state.imageLoadingStatus).toEqualTypeOf<
              'idle' | 'loading' | 'loaded' | 'error'
            >()
            expectTypeOf(state.transitionStatus).toEqualTypeOf<
              'starting' | 'ending' | 'idle' | undefined
            >()
            return undefined
          }}
        />
      </Avatar>
      <AvatarGroupCount ref={spanRef} size="2xl" role="img" aria-label="3 more members">
        +3
      </AvatarGroupCount>
    </AvatarGroup>
  )

  const allSizes = [
    <Avatar key="xxs" size="xxs" />,
    <Avatar key="xs" size="xs" />,
    <Avatar key="sm" size="sm" />,
    <Avatar key="md" size="md" />,
    <Avatar key="lg" size="lg" />,
    <Avatar key="xl" size="xl" />,
    <Avatar key="2xl" size="2xl" />,
    <Avatar key="3xl" size="3xl" />,
    <AvatarGroup key="group" size="lg" />,
    <AvatarGroupCount key="count" size="3xl">
      +4
    </AvatarGroupCount>,
  ]

  // @ts-expect-error Avatar size does not accept null.
  const avatarNullSize = <Avatar size={null} />
  // @ts-expect-error Only defined AvatarSize tokens are allowed.
  const avatarInvalidSize = <Avatar size="medium" />

  // @ts-expect-error AvatarGroup size does not accept null.
  const groupNullSize = <AvatarGroup size={null} />
  // @ts-expect-error Only defined AvatarSize tokens are allowed.
  const groupInvalidSize = <AvatarGroup size="4xl" />

  // @ts-expect-error AvatarGroupCount size does not accept null.
  const countNullSize = <AvatarGroupCount size={null}>+2</AvatarGroupCount>
  // @ts-expect-error Only defined AvatarSize tokens are allowed.
  const countInvalidSize = <AvatarGroupCount size="large">+2</AvatarGroupCount>

  // @ts-expect-error AvatarFallback inherits size from Avatar or AvatarGroup.
  const fallbackWithSize = <AvatarFallback size="sm">A</AvatarFallback>
  // @ts-expect-error AvatarImage inherits size from Avatar or AvatarGroup.
  const imageWithSize = <AvatarImage size="sm" src="/avatar.png" alt="" />

  const invalidLoadingCallback = (
    // @ts-expect-error onLoadingStatusChange receives all ImageLoadingStatus variants.
    <AvatarImage src="/avatar.png" alt="" onLoadingStatusChange={(status: 'loaded') => status} />
  )

  const groupStateCallback = (
    // @ts-expect-error AvatarGroup is a native span wrapper without Base UI state callbacks.
    <AvatarGroup className={(state) => String(state)} />
  )

  return {
    allSizes,
    avatarInvalidSize,
    avatarNullSize,
    countInvalidSize,
    countNullSize,
    fallbackWithSize,
    group,
    groupInvalidSize,
    groupNullSize,
    groupStateCallback,
    imageWithSize,
    invalidLoadingCallback,
  }
}
