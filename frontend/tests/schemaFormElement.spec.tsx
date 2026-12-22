import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import SchemaForm, {
  SchemaSection,
  hasEditable,
  resolveForm
} from '@/components/SchemaForm';

import { oneSection } from './accountSchemaFixture';

/**
 * `x-widget: "element"`: a runtime element of the application in place of a
 * field -- a control the schema has no word for (a top-up with its own sum and
 * route). The element is the app's `public/elements/<x-element>.jsx`; the
 * field's value is its `props.value`, and the form edits nothing there.
 */

vi.mock('@/components/i18n', () => ({
  Translator: ({ path }: { path: string }) => <span>{path}</span>
}));

vi.mock('@/components/i18n/Translator', () => ({
  useTranslation: () => ({ t: (key: string) => key })
}));

vi.mock('@/components/AppElement', () => ({
  default: ({ name, props }: { name: string; props: { value: unknown } }) => (
    <div data-testid="app-element" data-name={name}>
      {JSON.stringify(props.value)}
    </div>
  )
}));

const SCHEMA = oneSection({
  topup: {
    title: 'Пополнить',
    readOnly: true,
    type: 'string',
    'x-widget': 'element',
    'x-element': 'TopUp',
    default: ''
  },
  broken: {
    title: 'Без имени',
    readOnly: true,
    type: 'string',
    'x-widget': 'element',
    default: ''
  }
});

describe('x-widget: element', () => {
  it('resolves to an element only with a name', () => {
    const [tab] = resolveForm(SCHEMA).tabs;
    expect(tab.fields.map((field) => [field.name, field.kind])).toEqual([
      ['topup', 'element'],
      ['broken', 'unsupported']
    ]);
  });

  it('is not something to save', () => {
    const [tab] = resolveForm(SCHEMA).tabs;
    expect(hasEditable(tab.fields.filter((f) => f.kind === 'element'))).toBe(
      false
    );
  });

  it('draws the application element with the value as props', () => {
    render(
      <SchemaForm
        schema={SCHEMA}
        values={{ general: { topup: 'main', broken: '' } }}
        onSubmit={vi.fn()}
      >
        <SchemaSection name="general" />
      </SchemaForm>
    );
    const element = screen.getByTestId('app-element');
    expect(element.dataset.name).toBe('TopUp');
    expect(element.textContent).toBe('"main"');
  });
});
