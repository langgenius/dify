import type { ApiAttribute, ApiFunction, ApiPart, ApiProp } from '../../data/api-reference'
import { markdownTable } from 'fumadocs-core/mdx-plugins/stringifier'
import { richTextToMarkdown } from '../rich-text'

function code(text: string) {
  return text.includes('`') ? `\`\` ${text} \`\`` : `\`${text}\``
}

function cell(markdown: string) {
  return markdown.replaceAll('|', '\\|') || '—'
}

function propsTable(props: ApiProp[]) {
  return markdownTable([
    ['Prop', 'Type', 'Default', 'Description'],
    ...props.map((prop) =>
      [
        code(`${prop.name}${prop.required ? '' : '?'}`),
        code(prop.type),
        prop.default ? code(prop.default) : '',
        `${prop.deprecated ? '**Deprecated.** ' : ''}${richTextToMarkdown(prop.description, ' ')}`,
      ].map(cell),
    ),
  ])
}

function attributesTable(header: string, attributes: ApiAttribute[], withType: boolean) {
  return markdownTable([
    withType ? [header, 'Type', 'Description'] : [header, 'Description'],
    ...attributes.map((attribute) =>
      [
        code(attribute.name),
        ...(withType ? [attribute.type ? code(attribute.type) : ''] : []),
        richTextToMarkdown(attribute.description, ' '),
      ].map(cell),
    ),
  ])
}

function apiPartToMarkdown(part: ApiPart) {
  const blocks = [`### ${part.name}`]
  if (part.description.length > 0) blocks.push(richTextToMarkdown(part.description))
  if (part.props.length > 0) blocks.push('**Props**', propsTable(part.props))
  if (part.combinations.length > 0) {
    blocks.push(
      'Valid prop combinations:',
      part.combinations
        .map(
          (combination) =>
            `- ${combination.props
              .map((prop) => code(`${prop.name}${prop.required ? '' : '?'}: ${prop.type}`))
              .join(', ')}`,
        )
        .join('\n'),
    )
  }
  if (part.inherited) {
    blocks.push(
      `Inherits ${part.inherited.props.map((prop) => code(prop.name)).join(', ')} from [Base UI ${part.inherited.part}](${part.inherited.url}).`,
    )
  }
  if (part.props.length === 0 && !part.inherited)
    blocks.push('Accepts the props of the element it renders.')
  if (part.dataAttributes.length > 0)
    blocks.push('**Data attributes**', attributesTable('Attribute', part.dataAttributes, false))
  if (part.cssVariables.length > 0)
    blocks.push('**CSS variables**', attributesTable('Variable', part.cssVariables, true))
  return blocks.join('\n\n')
}

function namedEntriesTable(header: string, entries: ApiProp[]) {
  return markdownTable([
    [header, 'Type', 'Description'],
    ...entries.map((entry) =>
      [
        code(`${entry.name}${entry.required ? '' : '?'}`),
        code(entry.type),
        `${entry.deprecated ? '**Deprecated.** ' : ''}${richTextToMarkdown(entry.description, ' ')}`,
      ].map(cell),
    ),
  ])
}

function apiFunctionToMarkdown(fn: ApiFunction) {
  const blocks = [`### ${fn.name}`]
  if (fn.description.length > 0) blocks.push(richTextToMarkdown(fn.description))
  blocks.push(`\`\`\`ts\n${fn.signature}\n\`\`\``)
  if (fn.parameters.length > 0)
    blocks.push(
      fn.signature.includes('\n\n') ? '**Shared parameters**' : '**Parameters**',
      namedEntriesTable('Parameter', fn.parameters),
    )
  if (fn.returns) {
    const returnLine = [
      `**Returns:** ${code(fn.returns.type)}`,
      ...(fn.returns.description.length > 0 ? [richTextToMarkdown(fn.returns.description)] : []),
    ].join('\n\n')
    blocks.push(returnLine)
    if (fn.returns.callSignatures.length > 0) {
      blocks.push(
        '**Call signatures**',
        fn.returns.callSignatures.map((signature) => `- ${code(signature)}`).join('\n'),
      )
    }
    if (fn.returns.members.length > 0)
      blocks.push('**Return properties**', namedEntriesTable('Member', fn.returns.members))
  }
  return blocks.join('\n\n')
}

function apiReferenceToMarkdown(parts: ApiPart[], functions: ApiFunction[] = []) {
  return [...parts.map(apiPartToMarkdown), ...functions.map(apiFunctionToMarkdown)].join('\n\n')
}

export { apiFunctionToMarkdown, apiReferenceToMarkdown }
