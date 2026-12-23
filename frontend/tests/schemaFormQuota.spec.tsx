import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import type { IJsonSchema } from '@chainlit/react-client';

import SchemaForm, {
  SchemaSection,
  SchemaSubmit,
  hasEditable,
  resolveForm
} from '@/components/SchemaForm';

import { oneSection } from './accountSchemaFixture';

vi.mock('@/components/i18n', () => ({
  Translator: ({ path }: { path: string }) => <span>{path}</span>
}));

// The count is a translation; the stub spells its arguments out so a spec
// can see which numbers went in.
vi.mock('@/components/i18n/Translator', () => ({
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) =>
      options ? `${key}(${options.left}/${options.total})` : key
  })
}));

/**
 * `msgspec.json.schema` output, verbatim, generated on 22.12.2026 by msgspec
 * 0.21.1 from:
 *
 *     class QuotaRow(msgspec.Struct):
 *         label: str = ""
 *         left: int | None = None
 *         total: int | None = None
 *         text: str = ""
 *         note: str = ""
 *         badge: str = ""
 *
 *     class Plan(msgspec.Struct):
 *         quotas: Annotated[list[QuotaRow], Meta(title="Осталось в этом периоде",
 *             extra_json_schema={"x-widget": "quota", "readOnly": True})] = ...
 *
 *     class Account(msgspec.Struct):
 *         plan: Annotated[Plan, Meta(title="Тариф и квоты",
 *             extra_json_schema={"x-group": "Аккаунт", "x-icon": "gauge"})]
 *         reports: Annotated[Reports, Meta(title="Отчёты",
 *             extra_json_schema={"x-group": "Моё"})]
 *
 * The group is a key of the property, layered over the `$ref`, not of the
 * Struct's def.
 */
const ACCOUNT: IJsonSchema = {
  $ref: '#/$defs/Account',
  $defs: {
    Account: {
      title: 'Account',
      type: 'object',
      properties: {
        plan: {
          title: 'Тариф и квоты',
          'x-group': 'Аккаунт',
          'x-icon': 'gauge',
          $ref: '#/$defs/Plan'
        },
        reports: {
          title: 'Отчёты',
          'x-group': 'Моё',
          $ref: '#/$defs/Reports'
        }
      },
      required: []
    },
    Plan: {
      title: 'Plan',
      type: 'object',
      properties: {
        quotas: {
          title: 'Осталось в этом периоде',
          'x-widget': 'quota',
          readOnly: true,
          type: 'array',
          items: { $ref: '#/$defs/QuotaRow' },
          default: []
        }
      },
      required: []
    },
    QuotaRow: {
      title: 'QuotaRow',
      type: 'object',
      properties: {
        label: { type: 'string', default: '' },
        left: {
          anyOf: [{ type: 'integer' }, { type: 'null' }],
          default: null
        },
        total: {
          anyOf: [{ type: 'integer' }, { type: 'null' }],
          default: null
        },
        text: { type: 'string', default: '' },
        note: { type: 'string', default: '' },
        badge: { type: 'string', default: '' }
      },
      required: []
    },
    Reports: {
      title: 'Reports',
      type: 'object',
      properties: {
        note: { title: 'Заметка', type: 'string', default: '' }
      },
      required: []
    }
  }
};

const row = (over: Record<string, unknown>) => ({
  label: '',
  left: null,
  total: null,
  text: '',
  note: '',
  badge: '',
  ...over
});

const QUOTAS = [
  row({ label: 'Быстрые поиски', left: 23, total: 30 }),
  row({
    label: 'Проверки поставщика',
    left: 0,
    total: 15,
    note: 'дальше — 2 кредита'
  }),
  row({ label: 'Аналитика Amazon', badge: 'скоро', text: '2 в месяц' }),
  row({ label: 'Слишком много', left: 40, total: 30 })
];

const VALUES = () => ({
  plan: { quotas: QUOTAS },
  reports: { note: '' }
});

const mount = () => {
  const onSubmit = vi.fn((sent: Record<string, unknown>) =>
    Promise.resolve<Record<string, unknown>>(sent)
  );
  render(
    <SchemaForm schema={ACCOUNT} values={VALUES()} onSubmit={onSubmit}>
      <SchemaSection name="plan" />
      <SchemaSection name="reports" />
      <SchemaSubmit />
    </SchemaForm>
  );
  return { onSubmit };
};

/** The rows of the bar list, each as its own `div`. */
const lines = () =>
  Array.from(
    screen.getByText('Осталось в этом периоде').parentElement?.children ?? []
  ).slice(1) as HTMLElement[];

describe('x-group', () => {
  it('reads the group off the section property, $ref or not', () => {
    const form = resolveForm(ACCOUNT);

    expect(form.tabs.map((tab) => [tab.name, tab.group, tab.icon])).toEqual([
      ['plan', 'Аккаунт', 'gauge'],
      ['reports', 'Моё', undefined]
    ]);
  });
});

describe('x-widget: quota', () => {
  it('resolves a list of Structs to a quota field, not to unsupported', () => {
    const [field] = resolveForm(ACCOUNT).tabs[0].fields;

    expect(field.kind).toBe('quota');
    expect(field.readOnly).toBe(true);
    // A section of bars has nothing to save.
    expect(hasEditable([field])).toBe(false);
  });

  it('leaves a list of strings that asks for quota to its own kind', () => {
    const schema = oneSection({
      words: {
        type: 'array',
        'x-widget': 'quota',
        items: { type: 'string' },
        default: []
      }
    });

    expect(resolveForm(schema).tabs[0].fields[0].kind).toBe('tags');
  });

  it('draws what is left of the total as a bar, the count beside it', () => {
    mount();

    const [quick] = lines();
    expect(quick).toHaveTextContent('Быстрые поиски');
    expect(quick).toHaveTextContent('account.quota.of(23/30)');
    const bar = quick.querySelector('[role="progressbar"]');
    expect(bar).not.toBeNull();
    // 23 of 30 left: the indicator is shifted by the part used.
    expect(
      (bar?.firstElementChild as HTMLElement | null)?.style.transform
    ).toBe(`translateX(-${100 - (23 / 30) * 100}%)`);
  });

  it('marks an exhausted quota, its count and its note', () => {
    mount();

    expect(screen.getByText('account.quota.of(0/15)')).toHaveClass(
      'text-warning'
    );
    expect(screen.getByText('дальше — 2 кредита')).toHaveClass('text-warning');
    // Only the exhausted one.
    expect(screen.getByText('account.quota.of(23/30)')).not.toHaveClass(
      'text-warning'
    );
  });

  it('fills a bar in the text colour, amber once a fifth or less is left', () => {
    mount();

    const fill = (line: HTMLElement) =>
      line.querySelector('[role="progressbar"]')!.firstElementChild!;
    const [quick, supplier] = lines();
    expect(fill(quick)).toHaveClass('bg-foreground/70');
    expect(fill(quick)).not.toHaveClass('bg-warning');
    expect(fill(supplier)).toHaveClass('bg-warning');
  });

  it('draws a row with nothing to count as its text and badge, no bar', () => {
    mount();

    const soon = lines()[2];
    expect(soon.querySelector('[role="progressbar"]')).toBeNull();
    expect(soon).toHaveTextContent('Аналитика Amazon');
    expect(soon).toHaveTextContent('скоро');
    expect(soon).toHaveTextContent('2 в месяц');
    expect(soon).not.toHaveTextContent('account.quota.of');
  });

  it('keeps an overfull bar inside its track', () => {
    mount();

    const bar = lines()[3].querySelector('[role="progressbar"]');
    expect(
      (bar?.firstElementChild as HTMLElement | null)?.style.transform
    ).toBe('translateX(-0%)');
  });

  it('sends the bars back as they came, beside an edit elsewhere', async () => {
    const { onSubmit } = mount();

    fireEvent.change(screen.getByLabelText('Заметка'), {
      target: { value: 'новое' }
    });
    fireEvent.click(screen.getByText('account.actions.save'));

    await waitFor(() => expect(onSubmit).toHaveBeenCalled());
    const [sent] = onSubmit.mock.calls[0];
    expect((sent.plan as { quotas: unknown }).quotas).toEqual(QUOTAS);
    expect((sent.reports as { note: unknown }).note).toBe('новое');
  });
});
