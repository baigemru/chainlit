import { cn } from '@/lib/utils';
import { Controller, FieldValues, useFormContext } from 'react-hook-form';

import { Markdown } from '@/components/Markdown';
import { Translator } from '@/components/i18n';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { Textarea } from '@/components/ui/textarea';

import Cards, { ActionButtons } from './Cards';
import EnumSelect, { optionLabel } from './EnumSelect';
import Quota from './Quota';
import TagsInput from './TagsInput';
import { FieldGrid, useSchemaForm } from './index';
import { type ResolvedField, actionsOf, columnsOf } from './resolve';

interface Props {
  field: ResolvedField;
}

/**
 * `x-appearance` of a Markdown read-out. The page is otherwise one loudness of
 * text, and a card that is a price, a line of state and a block of fine print
 * reads as three paragraphs of the same weight.
 */
const APPEARANCE: Record<string, string> = {
  // Not bold as a whole: the amount is `**…**` in the text, «в месяц» is not.
  lead: 'text-xl',
  muted: 'text-sm leading-snug text-muted-foreground',
  boxed:
    'rounded-md border border-dashed px-3 py-2 text-sm leading-snug text-muted-foreground'
};

const asList = (value: unknown): unknown[] =>
  Array.isArray(value) ? value : [];

const Description = ({ text }: { text?: string }) =>
  text ? <p className="text-sm text-muted-foreground">{text}</p> : null;

/**
 * One resolved field, drawn.
 *
 * Every `disabled` below sits on the DOM element, never on the `Controller`:
 * react-hook-form's own `disabled` prop drops the field from the submitted
 * object, which would quietly delete every read-only value the server sent —
 * `plan`, a link, anything the page only displays.
 */
const Field = ({ field }: Props) => {
  const { control } = useFormContext<FieldValues>();
  const { readonly, onAction } = useSchemaForm();
  const name = field.path.join('.');
  const off = readonly || field.readOnly;

  // Not registered, not drawn. The value still goes back on the save: a
  // submit is a clone of the form's values, seeded from what the page was
  // filled with, not a walk over the fields that registered (see `Cards`).
  if (field.kind === 'hidden') return null;

  // Outside the Controller below: a card list owns one Controller per switch
  // it draws, and a Controller around all of them would register the array
  // itself as a field.
  if (field.kind === 'cards') {
    return <Cards field={field} />;
  }

  if (field.kind === 'group') {
    // A card of its own; `x-appearance: plate` is the tinted plate a section
    // leads with (a plan, a status), with its `x-actions` inside it.
    const plate = field.schema['x-appearance'] === 'plate';
    const actions = actionsOf(field.schema);
    return (
      <fieldset
        data-appearance={plate ? 'plate' : undefined}
        className={cn(
          'flex min-w-0 flex-col gap-3 rounded-[14px] border p-5',
          plate ? 'border-primary/40 bg-primary/10' : 'bg-card'
        )}
      >
        {field.title ? (
          <legend className="float-left w-full font-heading text-[17px] font-medium leading-snug">
            {field.title}
          </legend>
        ) : null}
        <Description text={field.description} />
        <FieldGrid
          fields={field.fields ?? []}
          columns={columnsOf(field.schema)}
        />
        {actions ? (
          <ActionButtons
            actions={actions}
            path={field.path.join('.')}
            item={null}
            onAction={onAction}
          />
        ) : null}
      </fieldset>
    );
  }

  return (
    <Controller
      control={control}
      name={name}
      rules={
        // An empty number box on a field that cannot be null has no value to
        // send; say so here rather than let the server answer with a path.
        field.kind === 'number' && !field.nullable && !off
          ? {
              validate: (value) =>
                value === '' ||
                value === null ||
                value === undefined ||
                Number.isNaN(value)
                  ? 'Required'
                  : true
            }
          : undefined
      }
      render={({ field: rhf, fieldState }) => {
        const error = fieldState.error?.message ? (
          <p className="text-sm text-destructive">{fieldState.error.message}</p>
        ) : null;

        switch (field.kind) {
          case 'markdown':
            return (
              <div
                className="flex flex-col gap-1"
                data-appearance={field.schema['x-appearance'] ?? undefined}
              >
                {/* On the Markdown root, not around it: `prose` sets its own
                    size and colour, and only a utility on the same element
                    outranks it. */}
                <Markdown
                  className={
                    APPEARANCE[String(field.schema['x-appearance'] ?? '')]
                  }
                >
                  {String(rhf.value ?? '')}
                </Markdown>
              </div>
            );

          case 'link': {
            const href = String(rhf.value ?? '');
            if (!href) return <div />;
            return (
              <div className="flex flex-col gap-2">
                <div>
                  <Button asChild variant="outline">
                    <a
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      id={name}
                    >
                      {field.title}
                    </a>
                  </Button>
                </div>
                <Description text={field.description} />
              </div>
            );
          }

          case 'quota':
            return <Quota title={field.title} value={rhf.value} />;

          case 'boolean':
            return (
              <div className="flex items-center justify-between gap-4">
                <div className="flex flex-col gap-1">
                  <Label htmlFor={name}>{field.title}</Label>
                  <Description text={field.description} />
                </div>
                <Switch
                  id={name}
                  checked={rhf.value === true}
                  disabled={off}
                  onCheckedChange={(checked) => rhf.onChange(checked)}
                />
              </div>
            );

          case 'enum':
            return (
              <div className="flex flex-col gap-2">
                <Label htmlFor={name}>{field.title}</Label>
                {field.widget === 'radio' ? (
                  <div role="radiogroup" className="flex flex-col gap-2">
                    {(field.enumValues ?? []).map((candidate) => (
                      <Label
                        key={String(candidate)}
                        className="flex items-center gap-2 font-normal"
                      >
                        <input
                          type="radio"
                          name={name}
                          value={String(candidate)}
                          checked={rhf.value === candidate}
                          disabled={off}
                          onChange={() => rhf.onChange(candidate)}
                        />
                        {optionLabel(candidate, field.enumLabels)}
                      </Label>
                    ))}
                  </div>
                ) : (
                  <EnumSelect
                    id={name}
                    values={field.enumValues ?? []}
                    labels={field.enumLabels}
                    value={rhf.value}
                    disabled={off}
                    onChange={rhf.onChange}
                  />
                )}
                <Description text={field.description} />
                {error}
              </div>
            );

          case 'number': {
            const step = field.step === 'any' ? 'any' : field.step;
            return (
              <div className="flex flex-col gap-2">
                <Label htmlFor={name}>{field.title}</Label>
                {field.widget === 'slider' ? (
                  <div className="flex items-center gap-3">
                    <input
                      id={name}
                      type="range"
                      className="w-full"
                      min={field.min}
                      max={field.max}
                      step={step}
                      value={
                        rhf.value === null ||
                        rhf.value === undefined ||
                        rhf.value === ''
                          ? field.min
                          : Number(rhf.value)
                      }
                      disabled={off}
                      onChange={(event) =>
                        rhf.onChange(Number(event.target.value))
                      }
                    />
                    <span className="w-14 shrink-0 text-right text-sm tabular-nums">
                      {rhf.value === null || rhf.value === undefined
                        ? ''
                        : String(rhf.value)}
                    </span>
                  </div>
                ) : (
                  <Input
                    id={name}
                    type="number"
                    min={field.min}
                    max={field.max}
                    step={step}
                    disabled={off}
                    value={
                      rhf.value === null || rhf.value === undefined
                        ? ''
                        : String(rhf.value)
                    }
                    onChange={(event) => {
                      const raw = event.target.value;
                      if (raw === '') {
                        rhf.onChange(field.nullable ? null : '');
                        return;
                      }
                      rhf.onChange(Number(raw));
                    }}
                  />
                )}
                <Description text={field.description} />
                {error}
              </div>
            );
          }

          case 'string': {
            const text =
              rhf.value === null || rhf.value === undefined
                ? ''
                : String(rhf.value);
            // An emptied nullable string is `null`, not `""` — the two are
            // different values to the Struct, and only one of them is "unset".
            const write = (raw: string) => {
              if (raw === '') {
                rhf.onChange(field.nullable ? null : '');
                return;
              }
              // `datetime-local` drops the seconds when they are zero, and
              // msgspec decodes `datetime` as RFC 3339, which requires them:
              // `msgspec.convert('2026-09-19T12:00', datetime)` raises
              // "Invalid RFC3339 encoded datetime" (verified on 0.21.1).
              rhf.onChange(
                field.format === 'date-time' &&
                  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(raw)
                  ? `${raw}:00`
                  : raw
              );
            };
            const type =
              field.format === 'date'
                ? 'date'
                : field.format === 'date-time'
                  ? 'datetime-local'
                  : field.widget === 'password'
                    ? 'password'
                    : 'text';
            return (
              <div className="flex flex-col gap-2">
                <Label htmlFor={name}>{field.title}</Label>
                {field.widget === 'textarea' ? (
                  <Textarea
                    id={name}
                    value={text}
                    disabled={off}
                    onChange={(event) => write(event.target.value)}
                  />
                ) : (
                  <Input
                    id={name}
                    type={type}
                    value={text}
                    disabled={off}
                    onChange={(event) => write(event.target.value)}
                  />
                )}
                <Description text={field.description} />
                {error}
              </div>
            );
          }

          case 'tags':
            return (
              <div className="flex flex-col gap-2">
                <Label htmlFor={name}>{field.title}</Label>
                <TagsInput
                  id={name}
                  value={asList(rhf.value).map(String)}
                  disabled={off}
                  onChange={rhf.onChange}
                />
                <Description text={field.description} />
              </div>
            );

          case 'multiselect': {
            const chosen = asList(rhf.value);
            return (
              <div className="flex flex-col gap-2">
                <span className="text-sm font-medium leading-none">
                  {field.title}
                </span>
                <div className="flex flex-col gap-2">
                  {(field.enumValues ?? []).map((candidate) => {
                    const id = `${name}.${String(candidate)}`;
                    return (
                      <div
                        key={String(candidate)}
                        className="flex items-center gap-2"
                      >
                        <Checkbox
                          id={id}
                          checked={chosen.includes(candidate)}
                          disabled={off}
                          onCheckedChange={(checked) =>
                            rhf.onChange(
                              checked === true
                                ? [
                                    ...(field.enumValues ?? []).filter(
                                      (value) =>
                                        value === candidate ||
                                        chosen.includes(value)
                                    )
                                  ]
                                : chosen.filter((value) => value !== candidate)
                            )
                          }
                        />
                        <Label htmlFor={id} className="font-normal">
                          {optionLabel(candidate, field.enumLabels)}
                        </Label>
                      </div>
                    );
                  })}
                </div>
                <Description text={field.description} />
              </div>
            );
          }

          default:
            return (
              <div className="flex flex-col gap-2">
                <span className="text-sm font-medium leading-none">
                  {field.title}
                </span>
                <p className="text-sm text-muted-foreground">
                  <Translator path="account.unsupported" />
                </p>
                <pre className="overflow-x-auto rounded-md bg-muted p-2 text-xs">
                  {JSON.stringify(rhf.value ?? null, null, 2)}
                </pre>
              </div>
            );
        }
      }}
    />
  );
};

export default Field;
