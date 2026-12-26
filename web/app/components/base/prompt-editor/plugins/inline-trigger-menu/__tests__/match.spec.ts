// @vitest-environment node

import type { InlineTriggerRule } from '../types'
import {
  $createParagraphNode,
  $getRoot,
  $getSelection,
  $isParagraphNode,
  $isRangeSelection,
  $isTextNode,
  createEditor,
  TextNode,
} from 'lexical'
import { $createCustomTextNode, CustomTextNode } from '../../custom-text/node'
import { $createQueryBlockNode, QueryBlockNode } from '../../query-block/node'
import {
  $insertInlineBlockNode,
  $readInlineTriggerMatch,
  findInlineTriggerMatch,
  replaceInlineTriggerMatch,
  resolveInlineTriggerSpacing,
} from '../match'

const SLASH_AND_BRACE: readonly InlineTriggerRule[] = [
  { char: '/', requireBoundary: true },
  { char: '{', requireBoundary: false },
]

function createHeadlessEditor() {
  return createEditor({
    nodes: [
      CustomTextNode,
      QueryBlockNode,
      {
        replace: TextNode,
        with: (node: TextNode) => new CustomTextNode(node.__text),
        withKlass: CustomTextNode,
      },
    ],
    onError: (error) => {
      throw error
    },
  })
}

describe('findInlineTriggerMatch', () => {
  it('matches slash at start of text and after whitespace', () => {
    expect(findInlineTriggerMatch('/query', SLASH_AND_BRACE)).toEqual({
      trigger: '/',
      start: 0,
      end: 6,
      text: '/query',
      query: 'query',
    })
    expect(findInlineTriggerMatch('prefix /al', SLASH_AND_BRACE)).toEqual({
      trigger: '/',
      start: 7,
      end: 10,
      text: '/al',
      query: 'al',
    })
  })

  it.each(['https://example.com/api', 'path/to/file', 'Review/'])(
    'ignores slash without a preceding whitespace boundary in %s',
    (text) => {
      expect(findInlineTriggerMatch(text, [{ char: '/', requireBoundary: true }])).toBeNull()
    },
  )

  it('matches brace without requiring a whitespace boundary', () => {
    expect(findInlineTriggerMatch('https://api/{host', SLASH_AND_BRACE)).toEqual({
      trigger: '{',
      start: 12,
      end: 17,
      text: '{host',
      query: 'host',
    })
  })

  it('prefers the trigger closest to the caret when multiple rules match', () => {
    expect(findInlineTriggerMatch('/{qu', SLASH_AND_BRACE)).toEqual({
      trigger: '{',
      start: 1,
      end: 4,
      text: '{qu',
      query: 'qu',
    })
    expect(findInlineTriggerMatch('{ /al', SLASH_AND_BRACE)).toEqual({
      trigger: '/',
      start: 2,
      end: 5,
      text: '/al',
      query: 'al',
    })
  })

  it('stops searching at newlines and enforces maxLength', () => {
    expect(findInlineTriggerMatch('/line1\nline2', SLASH_AND_BRACE)).toBeNull()
    expect(
      findInlineTriggerMatch('/abc', [{ char: '/', requireBoundary: true, maxLength: 2 }]),
    ).toBeNull()
    expect(
      findInlineTriggerMatch('/ab', [{ char: '/', requireBoundary: true, maxLength: 2 }]),
    ).toEqual({
      trigger: '/',
      start: 0,
      end: 3,
      text: '/ab',
      query: 'ab',
    })
  })
})

describe('resolveInlineTriggerSpacing', () => {
  it.each([
    {
      name: 'defaults to exact insertion with neither leading nor trailing space',
      input: { prefix: 'Review', suffix: 'now' },
      expected: { needsLeadingSpace: false, trailingBehavior: 'none' },
    },
    {
      name: 'empty line opt-in prose slash adds trailing space',
      input: { prefix: '', suffix: '', leadingSpace: true, trailingSpace: true },
      expected: { needsLeadingSpace: false, trailingBehavior: 'insert-space' },
    },
    {
      name: 'opt-in prose slash after word without space adds both leading and trailing spaces',
      input: { prefix: 'Review', suffix: '', leadingSpace: true, trailingSpace: true },
      expected: { needsLeadingSpace: true, trailingBehavior: 'insert-space' },
    },
    {
      name: 'opt-in prose slash after whitespace skips leading space and adds trailing space',
      input: { prefix: 'Review ', suffix: '', leadingSpace: true, trailingSpace: true },
      expected: { needsLeadingSpace: false, trailingBehavior: 'insert-space' },
    },
    {
      name: 'brace after URL prefix never adds leading or trailing space before attaching slash',
      input: { prefix: 'https://api/', suffix: '/v1', leadingSpace: false, trailingSpace: true },
      expected: { needsLeadingSpace: false, trailingBehavior: 'none' },
    },
    {
      name: 'opt-in trailing space reuses an existing trailing space instead of duplicating it',
      input: { prefix: 'Review ', suffix: ' now', leadingSpace: true, trailingSpace: true },
      expected: { needsLeadingSpace: false, trailingBehavior: 'reuse-existing' },
    },
    {
      name: 'opt-in trailing space inserts a space before an adjacent word',
      input: { prefix: 'User ', suffix: 'question', leadingSpace: true, trailingSpace: true },
      expected: { needsLeadingSpace: false, trailingBehavior: 'insert-space' },
    },
    {
      name: 'opt-in trailing space skips before ASCII punctuation',
      input: { prefix: 'Hello ', suffix: '!', leadingSpace: false, trailingSpace: true },
      expected: { needsLeadingSpace: false, trailingBehavior: 'none' },
    },
    {
      name: 'opt-in trailing space skips before CJK punctuation',
      input: { prefix: '你好 ', suffix: '，世界', leadingSpace: true, trailingSpace: true },
      expected: { needsLeadingSpace: false, trailingBehavior: 'none' },
    },
    {
      name: 'adds leading space after a preceding inline chip when leadingSpace is enabled',
      input: {
        prefix: '',
        suffix: '',
        hasPrevSibling: true,
        leadingSpace: true,
        trailingSpace: true,
      },
      expected: { needsLeadingSpace: true, trailingBehavior: 'insert-space' },
    },
  ])('$name', ({ input, expected }) => {
    expect(resolveInlineTriggerSpacing(input)).toEqual(expected)
  })
})

describe('replaceInlineTriggerMatch & $insertInlineBlockNode', () => {
  it('replaces a mid-sentence slash atomically without extra spaces by default and places caret strictly after the block', () => {
    const editor = createHeadlessEditor()
    let match: ReturnType<typeof $readInlineTriggerMatch> = null

    editor.update(
      () => {
        const textNode = $createCustomTextNode('User /question')
        $getRoot().append($createParagraphNode().append(textNode))
        textNode.select(6, 6)
        match = $readInlineTriggerMatch(SLASH_AND_BRACE)
      },
      { discrete: true },
    )

    expect(match).not.toBeNull()
    replaceInlineTriggerMatch(editor, match!, () => {
      $insertInlineBlockNode($createQueryBlockNode())
    })

    editor.update(
      () => {
        const selection = $getSelection()
        expect($isRangeSelection(selection)).toBe(true)
        if ($isRangeSelection(selection)) selection.insertText('next ')
      },
      { discrete: true },
    )

    expect(editor.getEditorState().read(() => $getRoot().getTextContent())).toBe(
      'User {{#query#}}next question',
    )
  })

  it('supports opt-in prose spacing that reuses an existing following space and advances caret past it', () => {
    const editor = createHeadlessEditor()
    let match: ReturnType<typeof $readInlineTriggerMatch> = null

    editor.update(
      () => {
        const textNode = $createCustomTextNode('Review / now')
        $getRoot().append($createParagraphNode().append(textNode))
        textNode.select(8, 8)
        match = $readInlineTriggerMatch(SLASH_AND_BRACE)
      },
      { discrete: true },
    )

    replaceInlineTriggerMatch(editor, match!, () => [$createQueryBlockNode()], {
      leadingSpace: true,
      trailingSpace: true,
    })

    editor.update(
      () => {
        const selection = $getSelection()
        if ($isRangeSelection(selection)) selection.insertText('next ')
      },
      { discrete: true },
    )

    expect(editor.getEditorState().read(() => $getRoot().getTextContent())).toBe(
      'Review {{#query#}} next now',
    )
  })

  it('keeps caret strictly after the block without spaces inside a URL template', () => {
    const editor = createHeadlessEditor()
    let match: ReturnType<typeof $readInlineTriggerMatch> = null

    editor.update(
      () => {
        const textNode = $createCustomTextNode('https://api/{/v1')
        $getRoot().append($createParagraphNode().append(textNode))
        textNode.select(13, 13)
        match = $readInlineTriggerMatch(SLASH_AND_BRACE)
      },
      { discrete: true },
    )

    replaceInlineTriggerMatch(editor, match!, () => [$createQueryBlockNode()])

    editor.update(
      () => {
        const selection = $getSelection()
        if ($isRangeSelection(selection)) selection.insertText('-prod')
      },
      { discrete: true },
    )

    expect(editor.getEditorState().read(() => $getRoot().getTextContent())).toBe(
      'https://api/{{#query#}}-prod/v1',
    )
  })

  it('places caret after $insertInlineBlockNode without jumping to the end of trailing text', () => {
    const editor = createHeadlessEditor()
    let caretSnapshot: { isRange: boolean; isText: boolean; text: string; offset: number } | null =
      null

    editor.update(
      () => {
        const textNode = $createCustomTextNode('Hello world')
        $getRoot().append($createParagraphNode().append(textNode))
        textNode.select(6, 6)
        $insertInlineBlockNode($createQueryBlockNode())

        const selection = $getSelection()
        if ($isRangeSelection(selection)) {
          const anchorNode = selection.anchor.getNode()
          caretSnapshot = {
            isRange: true,
            isText: $isTextNode(anchorNode),
            text: anchorNode.getTextContent(),
            offset: selection.anchor.offset,
          }
        }
      },
      { discrete: true },
    )

    expect(caretSnapshot).toEqual({
      isRange: true,
      isText: true,
      text: 'world',
      offset: 0,
    })

    const paragraphSnapshot = editor.getEditorState().read(() => {
      const paragraph = $getRoot().getFirstChildOrThrow()
      return {
        isParagraph: $isParagraphNode(paragraph),
        text: paragraph.getTextContent(),
      }
    })
    expect(paragraphSnapshot).toEqual({
      isParagraph: true,
      text: 'Hello {{#query#}}world',
    })
  })

  it('detects command-style insertion at start=0 and applies opt-in trailing space', () => {
    const editor = createHeadlessEditor()
    let match: ReturnType<typeof $readInlineTriggerMatch> = null

    editor.update(
      () => {
        const textNode = $createCustomTextNode('/question')
        $getRoot().append($createParagraphNode().append(textNode))
        textNode.select(1, 1)
        match = $readInlineTriggerMatch(SLASH_AND_BRACE)
      },
      { discrete: true },
    )

    expect(match).not.toBeNull()
    replaceInlineTriggerMatch(
      editor,
      match!,
      () => {
        $insertInlineBlockNode($createQueryBlockNode())
      },
      { trailingSpace: true },
    )

    editor.update(
      () => {
        const selection = $getSelection()
        if ($isRangeSelection(selection)) selection.insertText('next ')
      },
      { discrete: true },
    )

    expect(editor.getEditorState().read(() => $getRoot().getTextContent())).toBe(
      '{{#query#}} next question',
    )
  })

  it('rejects boundary-requiring slash immediately after an inline chip while still matching brace', () => {
    const editor = createHeadlessEditor()
    let slashMatch: ReturnType<typeof $readInlineTriggerMatch> = null
    let braceMatch: ReturnType<typeof $readInlineTriggerMatch> = null

    editor.update(
      () => {
        const slashText = $createCustomTextNode('/v1')
        const paragraph = $createParagraphNode().append($createQueryBlockNode(), slashText)
        $getRoot().append(paragraph)
        slashText.select(3, 3)
        slashMatch = $readInlineTriggerMatch(SLASH_AND_BRACE)
      },
      { discrete: true },
    )

    editor.update(
      () => {
        const braceText = $createCustomTextNode('{id')
        const paragraph = $createParagraphNode().append($createQueryBlockNode(), braceText)
        $getRoot().clear().append(paragraph)
        braceText.select(3, 3)
        braceMatch = $readInlineTriggerMatch(SLASH_AND_BRACE)
      },
      { discrete: true },
    )

    expect(slashMatch).toBeNull()
    expect(braceMatch).toMatchObject({ trigger: '{', start: 0, end: 3, query: 'id' })
  })
})
