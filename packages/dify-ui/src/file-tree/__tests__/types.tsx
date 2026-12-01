import type {
  FileTreeBadgeProps,
  FileTreeFileProps,
  FileTreeFolderPanelProps,
  FileTreeFolderProps,
  FileTreeFolderTriggerProps,
  FileTreeGuideProps,
  FileTreeIconProps,
  FileTreeIconType,
  FileTreeLabelProps,
  FileTreeListProps,
  FileTreeMetaProps,
  FileTreeProps,
} from '@langgenius/dify-ui/file-tree'
import type * as React from 'react'
import {
  FileTree,
  FileTreeBadge,
  FileTreeFile,
  FileTreeFolder,
  FileTreeFolderPanel,
  FileTreeFolderTrigger,
  FileTreeGuide,
  FileTreeIcon,
  FileTreeLabel,
  FileTreeList,
  FileTreeMeta,
} from '@langgenius/dify-ui/file-tree'
import { expectTypeOf } from 'vite-plus/test'

type ExpectedFileTreeFileState = {
  selected: boolean
  disabled: boolean
  level: number
}

export function fileTreeTypeContracts(
  sectionRef: React.Ref<HTMLElement>,
  ulRef: React.Ref<HTMLUListElement>,
  liRef: React.Ref<HTMLLIElement>,
  divRef: React.Ref<HTMLDivElement>,
  buttonRef: React.Ref<HTMLButtonElement>,
  spanRef: React.Ref<HTMLSpanElement>,
) {
  expectTypeOf<FileTreeIconType>().toEqualTypeOf<
    | 'folder'
    | 'file'
    | 'markdown'
    | 'json'
    | 'image'
    | 'code'
    | 'database'
    | 'text'
    | 'pdf'
    | 'table'
    | 'archive'
  >()
  expectTypeOf<FileTreeIconProps['type']>().toEqualTypeOf<FileTreeIconType | undefined>()
  expectTypeOf<FileTreeFileProps['selected']>().toEqualTypeOf<boolean | undefined>()
  expectTypeOf<FileTreeFileProps['level']>().toEqualTypeOf<number | undefined>()
  expectTypeOf<FileTreeFolderTriggerProps['level']>().toEqualTypeOf<number | undefined>()

  const checkPartProps = (
    tree: FileTreeProps,
    list: FileTreeListProps,
    folder: FileTreeFolderProps,
    panel: FileTreeFolderPanelProps,
    guide: FileTreeGuideProps,
    label: FileTreeLabelProps,
    meta: FileTreeMetaProps,
    badge: FileTreeBadgeProps,
  ) => ({ badge, folder, guide, label, list, meta, panel, tree })

  const tree = (
    <FileTree
      ref={sectionRef}
      aria-label="Project files"
      render={(props) => <nav {...props} aria-label="Project files" />}
    >
      <FileTreeList ref={ulRef}>
        <FileTreeFolder
          ref={divRef}
          defaultOpen
          onOpenChange={(open, details) => {
            expectTypeOf(open).toEqualTypeOf<boolean>()
            expectTypeOf(details.reason).toEqualTypeOf<'trigger-press' | 'none'>()
            details.cancel()
          }}
          className={(state) => (state.open ? 'font-medium' : undefined)}
          style={(state) => ({ opacity: state.disabled ? 0.5 : 1 })}
          render={<li ref={liRef} />}
        >
          <FileTreeFolderTrigger
            ref={buttonRef}
            level={1}
            disabled={false}
            className={(state) => (state.open ? 'bg-state-base-hover' : undefined)}
            render={(props, state) => <button {...props} data-open={state.open} />}
          >
            <FileTreeIcon type="folder" ref={spanRef} />
            <FileTreeLabel ref={spanRef}>src</FileTreeLabel>
          </FileTreeFolderTrigger>
          <FileTreeFolderPanel
            ref={divRef}
            keepMounted
            hiddenUntilFound={false}
            className={(state) => (state.open ? 'block' : undefined)}
            render={(props, state) => <ul {...props} data-open={state.open} />}
          >
            <FileTreeFile
              ref={buttonRef}
              selected
              level={2}
              disabled={false}
              onClick={() => {}}
              render={(props, state) => {
                expectTypeOf(state).toEqualTypeOf<ExpectedFileTreeFileState>()
                return <button {...props} data-level={state.level} />
              }}
            >
              <FileTreeGuide ref={spanRef} />
              <FileTreeIcon type="code" />
              <FileTreeLabel>index.ts</FileTreeLabel>
              <FileTreeMeta ref={spanRef}>1.2 KB</FileTreeMeta>
              <FileTreeBadge ref={spanRef}>TS</FileTreeBadge>
            </FileTreeFile>
            <FileTreeFile>
              <FileTreeIcon>
                <span className="size-4" />
              </FileTreeIcon>
              <FileTreeLabel>custom.bin</FileTreeLabel>
            </FileTreeFile>
          </FileTreeFolderPanel>
        </FileTreeFolder>
      </FileTreeList>
    </FileTree>
  )

  // @ts-expect-error FileTreeFile forces type="button" and forbids overriding type.
  const fileWithSubmitType = <FileTreeFile type="submit">index.ts</FileTreeFile>
  // @ts-expect-error FileTreeFile forbids passing type even if set to "button".
  const fileWithButtonType = <FileTreeFile type="button">index.ts</FileTreeFile>
  // @ts-expect-error selected must be a boolean.
  const fileInvalidSelected = <FileTreeFile selected="yes">index.ts</FileTreeFile>
  // @ts-expect-error level must be a number.
  const fileInvalidLevel = <FileTreeFile level="2">index.ts</FileTreeFile>
  // @ts-expect-error FileTreeFolderTrigger level must be a number.
  const folderTriggerInvalidLevel = <FileTreeFolderTrigger level="1">src</FileTreeFolderTrigger>

  // @ts-expect-error Only defined FileTreeIconType values are allowed.
  const invalidIconType = <FileTreeIcon type="video" />
  // @ts-expect-error FileTreeIcon type does not accept null.
  const nullIconType = <FileTreeIcon type={null} />

  const invalidFileStateRender = (
    <FileTreeFile
      // @ts-expect-error FileTreeFile render state must match FileTreeFileState.
      render={(props, state: { selected: string }) => (
        <button {...props} data-selected={state.selected} />
      )}
    />
  )

  return {
    checkPartProps,
    fileInvalidLevel,
    fileInvalidSelected,
    fileWithButtonType,
    fileWithSubmitType,
    folderTriggerInvalidLevel,
    invalidFileStateRender,
    invalidIconType,
    nullIconType,
    tree,
  }
}
