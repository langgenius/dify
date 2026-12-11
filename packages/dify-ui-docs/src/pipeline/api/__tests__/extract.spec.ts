import { describe, expect, it } from 'vite-plus/test'
import { readModuleGraph, resolveDifyUiModule } from '../dify-ui'
import { apiCacheKey, extractApiReference, inspectApiReference } from '../extract'
import { apiReferenceToMarkdown } from '../markdown'

describe('extractApiReference', { timeout: 60_000 }, () => {
  it('documents Dify props in full and folds inherited Base UI props', async () => {
    const [button] = await extractApiReference('button')
    expect(button?.name).toBe('Button')
    expect(button?.props.map((prop) => prop.name)).toEqual(['size', 'variant', 'tone', 'loading'])
    expect(button?.props.find((prop) => prop.name === 'tone')?.type).toBe(
      "'default' | 'destructive'",
    )
    expect(button?.inherited).toMatchObject({
      part: 'Button',
      url: 'https://base-ui.com/react/components/button',
    })
    const inheritedNames = button?.inherited?.props.map((prop) => prop.name)
    expect(inheritedNames).toEqual(expect.arrayContaining(['className', 'render']))
    expect(inheritedNames).not.toContain('onClick')
    expect(button?.inherited?.props.find((prop) => prop.name === 'nativeButton')?.type).toBe(
      'boolean',
    )
  })

  it('lists the branches of a discriminated union', async () => {
    const [button] = await extractApiReference('button')
    expect(
      button?.combinations.map((combination) =>
        combination.props.map((prop) => `${prop.name}:${prop.type}`),
      ),
    ).toEqual([
      ["variant:'ghost' | 'primary' | 'secondary' | 'tertiary'", "tone:'default' | 'destructive'"],
      ["variant:'ghost-accent' | 'secondary-accent'", "tone:'default'"],
    ])
  })

  it('resolves direct aliases and composites to their Base UI parts', async () => {
    const parts = await extractApiReference('dialog')
    const portal = parts.find((part) => part.name === 'DialogPortal')
    expect(portal?.inherited?.part).toBe('Dialog.Portal')
    expect(portal?.inherited?.props.map((prop) => prop.name)).toContain('keepMounted')
    const content = parts.find((part) => part.name === 'DialogContent')
    expect(content?.props.map((prop) => prop.name)).toEqual(['children', 'backdropProps'])
    expect(content?.inherited?.part).toBe('Dialog.Popup')
    expect(content?.dataAttributes.map((attribute) => attribute.name)).toContain('data-nested')
    expect(content?.cssVariables.map((variable) => variable.name)).toEqual(['--nested-dialogs'])
  })

  it('collects CSS variables from every Base UI part a composite bundles', async () => {
    const parts = await extractApiReference('select')
    const content = parts.find((part) => part.name === 'SelectContent')
    expect(content?.cssVariables.map((variable) => variable.name)).toContain('--available-height')
  })

  it('prefers Dify JSDoc and keeps shared props on parts without a Base UI part', async () => {
    const parts = await extractApiReference('date-picker')
    const clear = parts.find((part) => part.name === 'DatePickerClear')
    expect(JSON.stringify(clear?.description)).toContain('Clears the committed value.')
    expect(clear?.inherited?.part).toBe('Button')
    const group = parts.find((part) => part.name === 'DatePickerGroup')
    expect(JSON.stringify(group?.description)).toContain('Groups Trigger and Clear')
    expect(group?.inherited).toBeNull()
    expect(group?.props.map((prop) => prop.name)).toEqual(['className', 'style'])
  })

  it('leaves native element parts without inherited props', async () => {
    const parts = await extractApiReference('dialog')
    const body = parts.find((part) => part.name === 'DialogBody')
    expect(body).toMatchObject({ props: [], inherited: null })
  })

  it('renders every part of a module with button-based parts to Markdown', async () => {
    const parts = await extractApiReference('alert-dialog')
    const markdown = apiReferenceToMarkdown(parts)
    expect(markdown).not.toContain('undefined')
    for (const part of parts) expect(markdown).toContain(`### ${part.name}`)
  })

  it('reports undocumented Dify attributes and merges registered ones', async () => {
    const unregistered = await inspectApiReference('menu')
    expect(unregistered.problems).toContain(
      'menu: data-variant is defined in source but not documented; add it to dataAttributes in attributes.ts beside the page, list it under internal with a reason, or rename it to data-dify-*',
    )
    const variant = {
      name: 'data-variant',
      type: "'default' | 'destructive'",
      description: 'The item variant.',
    }
    const registered = await inspectApiReference('menu', {
      MenuItem: { dataAttributes: [variant] },
      MenuLinkItem: { dataAttributes: [variant] },
      MenuSubmenuTrigger: { dataAttributes: [variant] },
    })
    expect(registered.problems).toEqual([])
    expect(
      registered.parts
        .find((part) => part.name === 'MenuItem')
        ?.dataAttributes.map((attribute) => attribute.name),
    ).toContain('data-variant')
  })

  it('extracts functions and hooks for utility modules', async () => {
    const mediaQuery = await inspectApiReference('use-media-query')
    expect(mediaQuery.functions.map((fn) => fn.name)).toEqual(['useMediaQuery'])
    expect(mediaQuery.functions[0]?.parameters.map((param) => param.name)).toEqual([
      'query',
      'options',
    ])

    const cn = await inspectApiReference('cn')
    expect(cn.functions[0]?.parameters.map((param) => param.name)).toEqual(['...inputs'])

    const mergeProps = await inspectApiReference('merge-props')
    expect(mergeProps.functions.map((fn) => fn.name)).toEqual(['mergeProps'])

    const timeout = await inspectApiReference('use-timeout')
    expect(timeout.functions.map((fn) => fn.name)).toEqual(['useTimeout'])
    expect(timeout.functions[0]?.signature).toBe('useTimeout(): Timeout')
    expect(timeout.functions[0]?.returns?.type).toBe('Timeout')
    expect(timeout.problems).toEqual([])
  })
  it('preserves every overload in the generated reference without exposing unexported helpers', async () => {
    const refs = await inspectApiReference('use-merged-refs')
    const [fn] = refs.functions
    expect(fn?.signature.match(/useMergedRefs</g)).toHaveLength(3)
    expect(fn?.signature).toContain('d: InputRef<I>')
    const markdown = apiReferenceToMarkdown(refs.parts, refs.functions)
    expect(markdown.match(/useMergedRefs</g)).toHaveLength(3)
    expect(markdown).not.toContain('useMergedRefsN')
    expect(markdown.match(/^### useMergedRefs$/gm)).toHaveLength(1)
    expect(markdown).toContain('**Shared parameters**')

    const init = await inspectApiReference('use-ref-with-init')
    expect(init.functions[0]?.signature.match(/useRefWithInit</g)).toHaveLength(2)
    expect(init.functions[0]?.signature).toContain('initArg: U')

    const merge = await inspectApiReference('merge-props')
    expect(merge.functions[0]?.signature.match(/mergeProps</g)).toHaveLength(4)
    expect(merge.functions[0]?.signature).toContain('e: InputProps<T>')
    expect(merge.functions[0]?.signature).toContain(' extends ')

    const render = await inspectApiReference('use-render')
    expect(render.functions[0]?.signature).toMatch(
      /Enabled extends (?:boolean \| undefined|undefined \| boolean) = undefined/,
    )
  })

  it('tracks cross-subpath dependencies and cache invalidation while scoping attribute coverage to the module', async () => {
    const passwordField = await inspectApiReference('password-field')
    const inputGroupFile = resolveDifyUiModule('input-group')
    const iconButtonFile = resolveDifyUiModule('icon-button')

    expect(passwordField.dependencies).toContain(resolveDifyUiModule('password-field'))
    expect(passwordField.dependencies).toContain(inputGroupFile)
    expect(passwordField.dependencies).toContain(iconButtonFile)
    expect(passwordField.dependencies).toEqual(
      [...passwordField.dependencies].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)),
    )
    // `input-group` sets `data-align`; attribute coverage must stay scoped to `password-field`'s own files.
    expect(passwordField.problems).toEqual([])

    const alertDialog = await inspectApiReference('alert-dialog')
    expect(alertDialog.dependencies).toContain(resolveDifyUiModule('alert-dialog'))
    expect(alertDialog.dependencies).toContain(resolveDifyUiModule('button'))
    expect(alertDialog.dependencies).toEqual(
      [...alertDialog.dependencies].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)),
    )

    const dependencyGraph = readModuleGraph(resolveDifyUiModule('password-field'), {
      includePublicEntries: true,
    })
    const keyBefore = apiCacheKey('password-field', dependencyGraph)
    const keyAfterSiblingEdit = apiCacheKey(
      'password-field',
      dependencyGraph.map((entry) =>
        entry.file === inputGroupFile ? { ...entry, source: `${entry.source}\n// edit` } : entry,
      ),
    )
    expect(keyAfterSiblingEdit).not.toBe(keyBefore)
  })
})
