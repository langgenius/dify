import type { ApiAttribute, ApiProp } from '../data/api-reference'
import type { ApiPartProps } from '../mdx/contract'
import { RichTextView } from './rich-text'

function PropsTable({ caption, props }: { caption: string; props: ApiProp[] }) {
  return (
    <table>
      <caption>{caption}</caption>
      <thead>
        <tr>
          <th scope="col">Prop</th>
          <th scope="col">Type</th>
          <th scope="col">Default</th>
          <th scope="col">Description</th>
        </tr>
      </thead>
      <tbody>
        {props.map((prop) => (
          <tr key={prop.name}>
            <th scope="row">
              <code>
                {prop.name}
                {prop.required ? '' : '?'}
              </code>
            </th>
            <td>
              <code>{prop.type}</code>
            </td>
            <td>{prop.default && <code>{prop.default}</code>}</td>
            <td>
              {prop.deprecated && <strong>Deprecated. </strong>}
              <RichTextView value={prop.description} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function AttributesTable({
  caption,
  header,
  attributes,
}: {
  caption: string
  header: string
  attributes: ApiAttribute[]
}) {
  const withType = attributes.some((attribute) => attribute.type !== null)
  return (
    <table>
      <caption>{caption}</caption>
      <thead>
        <tr>
          <th scope="col">{header}</th>
          {withType && <th scope="col">Type</th>}
          <th scope="col">Description</th>
        </tr>
      </thead>
      <tbody>
        {attributes.map((attribute) => (
          <tr key={attribute.name}>
            <th scope="row">
              <code>{attribute.name}</code>
            </th>
            {withType && <td>{attribute.type && <code>{attribute.type}</code>}</td>}
            <td>
              <RichTextView value={attribute.description} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function ApiPart({ part }: ApiPartProps) {
  return (
    <div className="docs-api-part">
      <RichTextView value={part.description} />
      {part.props.length > 0 && <PropsTable caption="Props" props={part.props} />}
      {part.combinations.length > 0 && (
        <div>
          <p>Valid prop combinations:</p>
          <ul>
            {part.combinations.map((combination) => (
              <li key={combination.props.map((prop) => `${prop.name}:${prop.type}`).join(';')}>
                {combination.props.map((prop, index) => (
                  <span key={prop.name}>
                    {index > 0 && ', '}
                    <code>
                      {prop.name}
                      {prop.required ? '' : '?'}: {prop.type}
                    </code>
                  </span>
                ))}
              </li>
            ))}
          </ul>
        </div>
      )}
      {part.inherited && (
        <details>
          <summary>
            Inherits {part.inherited.props.length} props from Base UI {part.inherited.part}
          </summary>
          <p>
            {part.inherited.props.map((name, index) => (
              <span key={name}>
                {index > 0 && ', '}
                <code>{name}</code>
              </span>
            ))}
          </p>
          <p>
            <a href={part.inherited.url}>Base UI {part.inherited.part} reference</a>
          </p>
        </details>
      )}
      {part.props.length === 0 && !part.inherited && (
        <p>Accepts the props of the element it renders.</p>
      )}
      {part.dataAttributes.length > 0 && (
        <AttributesTable
          caption="Data attributes"
          header="Attribute"
          attributes={part.dataAttributes}
        />
      )}
      {part.cssVariables.length > 0 && (
        <AttributesTable caption="CSS variables" header="Variable" attributes={part.cssVariables} />
      )}
    </div>
  )
}

export { ApiPart }
