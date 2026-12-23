import { cn } from '@/lib/utils';
import { GripVertical, X } from 'lucide-react';
import { useMemo, useState } from 'react';
import { toast } from 'sonner';

import type { IPanelLayout } from '@chainlit/react-client';

import Icon from '@/components/Icon';
import type { ResolvedTab } from '@/components/SchemaForm/resolve';
import { Translator } from '@/components/i18n';
import { useTranslation } from '@/components/i18n/Translator';
import { Button } from '@/components/ui/button';
import {
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader
} from '@/components/ui/sidebar';
import { Switch } from '@/components/ui/switch';

import { toStore, usePinnedSections } from './usePinnedSections';

/** `list` with `name` moved to where `target` stands. */
const moveTo = (list: string[], name: string, target: string) => {
  const rest = list.filter((item) => item !== name);
  rest.splice(list.indexOf(target), 0, name);
  return rest;
};

function SectionRow({
  tab,
  on,
  onToggle,
  drag
}: {
  tab: ResolvedTab;
  on: boolean;
  onToggle: (on: boolean) => void;
  drag?: {
    dragging: boolean;
    onStart: () => void;
    onOver: () => void;
    onEnd: () => void;
  };
}) {
  const { t } = useTranslation();
  const note = tab.soon ? t('account.soon') : undefined;
  return (
    <li
      draggable={!!drag}
      onDragStart={(event) => {
        event.dataTransfer.effectAllowed = 'move';
        drag?.onStart();
      }}
      onDragOver={(event) => {
        if (!drag) return;
        event.preventDefault();
        drag.onOver();
      }}
      onDragEnd={drag?.onEnd}
      data-section={tab.name}
      className={cn(
        'flex min-h-[46px] items-center gap-2.5 rounded-[12px] border border-transparent px-2.5 py-1.5',
        drag?.dragging && 'border-primary bg-primary/10'
      )}
    >
      <span className="w-4 shrink-0 text-muted-foreground">
        {drag ? (
          <GripVertical className="size-4 cursor-grab" aria-hidden />
        ) : null}
      </span>
      <Icon
        name={tab.icon || 'settings-2'}
        className="!size-[17px] shrink-0 text-muted-foreground"
      />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="whitespace-normal break-words text-sm leading-snug">
          {tab.title}
        </span>
        {note ? (
          <span className="whitespace-normal break-words text-[11px] text-muted-foreground">
            {note}
          </span>
        ) : null}
      </span>
      <Switch checked={on} onCheckedChange={onToggle} aria-label={tab.title} />
    </li>
  );
}

/**
 * The pinned sections' editor, drawn in the panel's place: drag to reorder
 * the ones in the panel, switch one off to move it under «Ещё». «Готово»
 * stores the layout (`PUT /project/account/panel`), «По умолчанию» drops it
 * back to the application's default, the cross leaves without storing.
 */
export default function SidebarCustomize({ onClose }: { onClose: () => void }) {
  const { shown, more, auto, save, reset } = usePinnedSections();
  const { t } = useTranslation();
  const [draft, setDraft] = useState<IPanelLayout>(() => ({
    order: shown.map((tab) => tab.name),
    more: more.map((tab) => tab.name)
  }));
  const [dragged, setDragged] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const byName = useMemo(
    () => new Map([...shown, ...more].map((tab) => [tab.name, tab])),
    [shown, more]
  );
  const tabsOf = (names: string[]) =>
    names
      .map((name) => byName.get(name))
      .filter((tab): tab is ResolvedTab => !!tab);

  const toggle = (name: string, on: boolean) =>
    setDraft(({ order, more }) =>
      on
        ? { order: [...order, name], more: more.filter((n) => n !== name) }
        : { order: order.filter((n) => n !== name), more: [...more, name] }
    );

  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await work();
      onClose();
    } catch (err) {
      const failure = err as { detail?: string; message?: string };
      toast.error(failure.detail || failure.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <SidebarHeader className="px-4 pb-1 pt-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="whitespace-nowrap font-heading text-[15px] font-medium">
            <Translator path="account.panel.customize" />
          </h2>
          <Button
            size="icon"
            variant="ghost"
            className="text-muted-foreground"
            aria-label={t('account.panel.close')}
            onClick={onClose}
          >
            <X className="!size-5" />
          </Button>
        </div>
        <p className="text-[13px] leading-snug text-muted-foreground">
          <Translator path="account.panel.hint" />
        </p>
      </SidebarHeader>
      <SidebarContent className="px-1.5">
        <SidebarGroup>
          <SidebarGroupLabel className="text-xs font-semibold">
            <Translator path="account.panel.inPanel" />
          </SidebarGroupLabel>
          <ul className="flex flex-col gap-1">
            {tabsOf(draft.order).map((tab) => (
              <SectionRow
                key={tab.name}
                tab={tab}
                on
                onToggle={(on) => toggle(tab.name, on)}
                drag={{
                  dragging: dragged === tab.name,
                  onStart: () => setDragged(tab.name),
                  onOver: () => {
                    if (!dragged || dragged === tab.name) return;
                    setDraft((current) => ({
                      ...current,
                      order: moveTo(current.order, dragged, tab.name)
                    }));
                  },
                  onEnd: () => setDragged(null)
                }}
              />
            ))}
          </ul>
        </SidebarGroup>
        {draft.more.length > 0 ? (
          <SidebarGroup>
            <SidebarGroupLabel className="text-xs font-semibold">
              <Translator path="account.panel.inMore" />
            </SidebarGroupLabel>
            <ul className="flex flex-col gap-1">
              {tabsOf(draft.more).map((tab) => (
                <SectionRow
                  key={tab.name}
                  tab={tab}
                  on={false}
                  onToggle={(on) => toggle(tab.name, on)}
                />
              ))}
            </ul>
          </SidebarGroup>
        ) : null}
      </SidebarContent>
      <SidebarFooter className="flex-row gap-2 p-3">
        <Button
          className="h-10 flex-1 rounded-[12px]"
          disabled={busy}
          onClick={() => run(() => save(toStore(draft, auto)))}
        >
          <Translator path="account.panel.done" />
        </Button>
        <Button
          variant="secondary"
          className="h-10 flex-1 rounded-[12px]"
          disabled={busy}
          onClick={() => run(reset)}
        >
          <Translator path="account.panel.reset" />
        </Button>
      </SidebarFooter>
    </>
  );
}
