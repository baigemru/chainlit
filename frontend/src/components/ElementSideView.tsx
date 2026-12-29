import { scrollStripTo } from '@/lib/scrollWithin';
import { cn } from '@/lib/utils';
import { ArrowLeft, X } from 'lucide-react';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { selector, useRecoilValue } from 'recoil';

import {
  IArtifactNode,
  IElementSidebarSlot,
  TOPIC_SLOT_PREFIX,
  askUserState,
  findMessageById,
  messagesState,
  panelTopicTitleState,
  useArtifacts,
  useElementSidebar,
  useFreshSlots,
  useSidebarHistory
} from '@chainlit/react-client';

import ArtifactRegistry from '@/components/artifacts/ArtifactRegistry';
import { Card, CardContent } from '@/components/ui/card';
import { ResizableHandle, ResizablePanel } from '@/components/ui/resizable';
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle
} from '@/components/ui/sheet';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

import { useIsMobile } from '@/hooks/use-mobile';

import { Element } from './Elements';
import { Button } from './ui/button';

/**
 * The element panel, drawn from the session's own model.
 *
 * Two things here are load-bearing and easy to undo.
 *
 * **Every slot is mounted, always.** `TabsContent forceMount` keeps the
 * inactive ones in the tree with `hidden` on them, so switching tabs does not
 * remount a custom element and lose whatever the user had typed into it. That
 * is what the old `key` field was really trying to buy, by forbidding updates
 * instead.
 *
 * **The `Tabs` tree exists whatever the slot count is.** A one-slot panel
 * simply has no tab strip. Rendering a lone slot outside `Tabs` and moving it
 * in when a second appeared would remount it on the way — the exact thing the
 * paragraph above is about.
 *
 * **On a phone, an ask that claims the screen outranks the sheet.** The
 * sheet is modal: its overlay covers the feed. Most asks can wait behind it
 * -- the user raised the sheet and closes it when they choose. An ask whose
 * message is anchored to the top (`metadata.anchor === "top"`, the
 * application's `anchor="top"`) has said it wants to be read now, and an
 * anchor that scrolls the question to the top of a feed nobody can see is
 * no anchor at all. While such an ask stands the sheet is closed by its
 * `open` prop -- a prop change, which Radix's `useControllableState` never
 * reports through `onOpenChange`, so no `hide` reaches the server and the
 * sheet comes back by itself, on the same tab, when the ask ends. The
 * accepted cost is the one exception to the first rule: a closed Radix
 * dialog unmounts its content, so element-local state in the sheet does not
 * survive such an ask. Keeping it would need a force-mounted portal, and a
 * modal dialog that is force-mounted still aria-hides the feed. The desktop
 * panel sits beside the feed and is left alone.
 */

/**
 * "An ask anchored to the top stands", as one boolean.
 *
 * A selector, not `useChatMessages()` in the panel: that subscribed the
 * whole panel -- every slot body, every custom element in it -- to the feed,
 * so each `step.update` of a streaming answer re-rendered the sheet and ran
 * a recursive lookup over the transcript. Recoil only reports a selector to
 * its readers when its value changes, and its dependencies are the atoms it
 * read on the last run: with no ask standing it never reads `messagesState`
 * at all, and with one it re-renders the panel only when the answer flips.
 * The ask's `stepId` is the id of the message that asks it.
 */
const askClaimsScreenState = selector<boolean>({
  key: 'ElementSideView/AskClaimsScreen',
  get: ({ get }) => {
    const ask = get(askUserState);
    if (!ask) return false;
    return (
      findMessageById(get(messagesState), ask.spec.stepId)?.metadata?.anchor ===
      'top'
    );
  }
});

/**
 * The engine's pinned registry tab (`cl.Artifacts.pin_registry_tab()`).
 *
 * The one slot with no elements: it is drawn from the artifact tree, which
 * is current with every `artifacts.state`, so an element standing in for it
 * would be a second copy of the tree. Spelled here as on the server
 * (`ws/sidebar.REGISTRY_SLOT`); the wire has no constant for it.
 */
const REGISTRY_SLOT = '__artifacts';

/**
 * The engine's tabs are titled by the client: the server cannot know the
 * reader's language, so they travel with `title: ""`. The registry is named
 * by the catalog, a topic's tab by its topic -- «T1 · Роутер».
 */
const useSlotTitle = () => {
  const { t } = useTranslation();
  const topicTitle = useRecoilValue(panelTopicTitleState);
  return (slot: IElementSidebarSlot | undefined): string => {
    if (slot?.id === REGISTRY_SLOT) {
      return t('artifacts.registry.tab', {
        defaultValue: 'Everything in this chat'
      });
    }
    if (slot?.id.startsWith(TOPIC_SLOT_PREFIX)) {
      // One topic tab at a time, so the panel's topic is this slot's.
      const id = slot.id.slice(TOPIC_SLOT_PREFIX.length);
      return topicTitle !== null ? `${id} · ${topicTitle}` : id;
    }
    return slot?.title ?? '';
  };
};

/**
 * The registry in the tab: a topic's heading opens the topic's tab, an
 * artifact's row opens its result -- the panel half included, which is
 * `useArtifacts`' own and never a `sidebar.user` from here.
 *
 * Its own component so that only a panel *holding* the registry subscribes
 * to the artifact atoms.
 */
const RegistryTab = () => {
  const { state, tree, select, open } = useArtifacts();
  return (
    <ArtifactRegistry
      state={state}
      tree={tree}
      onTopic={select}
      onOpen={open}
    />
  );
};

/**
 * A topic's tab (owner's decision 23.12): what the topic holds -- each
 * artifact's kind, what it found, its status and date -- and nothing to
 * press but «Open result» for a result whose tab is already in the panel,
 * which only brings that tab forward: no payment, no move of the address.
 */
const TopicTab = ({ topic }: { topic: string }) => {
  const { t } = useTranslation();
  const { state, tree } = useArtifacts();
  const { state: panel, dispatch } = useElementSidebar();
  const mine = tree.filter((item) => item.topic.id === topic);
  if (!mine.length) {
    return (
      <p data-topic-gone className="text-sm text-muted-foreground">
        {t('artifacts.topic.gone', {
          defaultValue: 'This topic is no longer in the chat.'
        })}
      </p>
    );
  }
  const resultLink = (node: IArtifactNode) => {
    const slot = node.slot;
    return slot && panel.slots.some((s) => s.id === slot)
      ? () => dispatch({ op: 'activate', slot })
      : undefined;
  };
  return (
    <ArtifactRegistry
      state={state}
      tree={mine}
      counters={false}
      resultLink={resultLink}
    />
  );
};

/**
 * The registry last, whatever order the slots arrived in. The server keeps
 * it last already; the client's optimistic `preview` appends at the end and
 * would put a preview after it until the server's answer lands.
 */
const ordered = (slots: IElementSidebarSlot[]): IElementSidebarSlot[] => {
  const registry = slots.filter((slot) => slot.id === REGISTRY_SLOT);
  return registry.length
    ? [...slots.filter((slot) => slot.id !== REGISTRY_SLOT), ...registry]
    : slots;
};

/**
 * The slot bodies, kept mounted, with only the active one visible.
 *
 * `hidden` is stated on the element rather than left to Radix. With
 * `forceMount` Radix's own `present` is true for every slot, so its
 * `hidden={!present}` never fires and the inactive ones are only ever hidden
 * by a stylesheet — which is exactly the kind of invisible dependency a test
 * cannot see and a missing Tailwind utility would silently break.
 */
const Bodies = ({
  slots,
  active
}: {
  slots: IElementSidebarSlot[];
  active: string;
}) =>
  slots.map((slot) => (
    <TabsContent
      key={slot.id}
      value={slot.id}
      forceMount
      hidden={slot.id !== active}
      className={cn(
        'mt-0 flex-col flex-grow gap-4',
        slot.id === active ? 'flex' : 'hidden'
      )}
      data-slot-id={slot.id}
    >
      {slot.id === REGISTRY_SLOT ? (
        <RegistryTab />
      ) : slot.id.startsWith(TOPIC_SLOT_PREFIX) ? (
        <TopicTab topic={slot.id.slice(TOPIC_SLOT_PREFIX.length)} />
      ) : (
        slot.elements.map((element) => (
          <Element key={element.id} element={element} />
        ))
      )}
    </TabsContent>
  ));

/**
 * "Close this slot", wherever the slot is addressed from.
 *
 * Its own button, never nested inside a `TabsTrigger`: interactive content
 * inside a tab is invalid, and the click would have to be fought off the
 * trigger with `preventDefault` — which then also swallows the focus the
 * trigger activates on. A sibling has none of that to explain.
 *
 * Distinct from the handle at the edge of the feed and the sheet's own
 * close, which *hide* the panel with everything in it.
 */
const CloseSlot = ({
  slot,
  onClose,
  className
}: {
  slot: IElementSidebarSlot;
  onClose: (id: string) => void;
  className?: string;
}) =>
  slot.closable ? (
    <button
      type="button"
      data-close-slot={slot.id}
      aria-label={`Close ${slot.title}`}
      onClick={() => onClose(slot.id)}
      className={cn(
        // One ring of its own for the keyboard, none for a click.
        'flex-none rounded-full p-1 text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary',
        className
      )}
    >
      <X className="size-3" />
    </button>
  ) : null;

/**
 * The tab strip, whenever there is more than one slot — on both layouts, and
 * whatever the active slot is. A canvas slot suppresses *chrome*, not
 * navigation: hiding the strip because the tab you are on happens to be a
 * canvas would leave no way to the others.
 *
 * Each tab is a pill, and the pill is the wrapper, not the trigger: the
 * "×" has to sit inside it and still be a sibling of the trigger (see
 * `CloseSlot`), so the trigger is drawn bare and the frame around both of
 * them carries the border. `components/ui/tabs` is left alone — the custom
 * elements' import map hands it to host code, which expects shadcn's
 * segmented control.
 *
 * The dot is "changed while you were on another tab" (`useFreshSlots`). It
 * is `aria-hidden` and the trigger says it in words instead, so a screen
 * reader is not told about a decoration it cannot see.
 *
 * One line that scrolls sideways, never a second row: a wrapped strip
 * pushes the panel's content down by a row every time a tab opens. The
 * scrollbar is hidden because the row is short enough to be dragged and a
 * bar under 22px of pills is taller than the gap it would sit in. `lead` is
 * whatever has to share the line -- the back button on the desktop -- and
 * sits outside the tablist, because it is not a tab.
 */
const Strip = ({
  slots,
  active,
  fresh,
  onClose,
  lead
}: {
  slots: IElementSidebarSlot[];
  active: string;
  fresh: ReadonlySet<string>;
  onClose: (id: string) => void;
  lead?: ReactNode;
}) => {
  const title = useSlotTitle();
  const strip = useRef<HTMLDivElement>(null);
  // The tab on screen stays in sight, whoever switched to it: the back
  // button and the server reach tabs the line has scrolled away. Observed,
  // not computed once: on a reload the strip mounts in a panel that has no
  // width yet, and there is nothing to scroll until it gets one.
  useEffect(() => {
    const line = strip.current;
    if (!line) return;
    const observer = new ResizeObserver(() =>
      scrollStripTo(
        line,
        line.querySelector('[data-state="active"]')?.parentElement
      )
    );
    observer.observe(line);
    return () => observer.disconnect();
  }, [active, slots.length]);
  if (slots.length < 2) return null;
  return (
    <div className="flex min-w-0 items-center gap-1.5">
      {lead}
      <TabsList
        ref={strip}
        id="side-view-tabs"
        className="flex h-auto min-w-0 flex-1 flex-nowrap justify-start gap-1.5 overflow-x-auto rounded-none bg-transparent p-0 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      >
        {slots.map((slot) => {
          const isActive = slot.id === active;
          const isFresh = fresh.has(slot.id);
          return (
            <span
              key={slot.id}
              data-slot-tab={slot.id}
              data-new={isFresh || undefined}
              className={cn(
                // The mockup's `.tab`: 11px on 3px by 9-10px, the accent at
                // 45% for the tab on screen.
                'inline-flex flex-none items-center whitespace-nowrap rounded-full border py-[3px] pl-2.5 text-[11px] leading-4 transition-colors',
                // Focus is drawn on the pill, round its own border, and only
                // for the keyboard. The trigger's shadcn ring sat *inside* the
                // pill, smaller than it, and doubled the active tab's outline
                // with a second red line.
                'has-[[role=tab]:focus-visible]:border-primary has-[[role=tab]:focus-visible]:ring-1 has-[[role=tab]:focus-visible]:ring-primary',
                slot.closable ? 'pr-1' : 'pr-2.5',
                isActive
                  ? 'border-control bg-primary/10 text-foreground'
                  : 'border-control text-muted-foreground hover:bg-accent hover:text-foreground'
              )}
            >
              <TabsTrigger
                value={slot.id}
                aria-description={isFresh ? 'updated' : undefined}
                className="rounded-full p-0 text-[11px] font-normal leading-4 focus-visible:ring-0 focus-visible:ring-offset-0 data-[state=active]:bg-transparent data-[state=active]:font-semibold data-[state=active]:shadow-none"
              >
                {/* Bounded, so one long product name cannot take the whole
                  line from the other tabs. */}
                <span className="max-w-[14rem] truncate">{title(slot)}</span>
                {isFresh ? (
                  <span
                    aria-hidden
                    data-new-dot
                    className="ml-1.5 inline-block size-1.5 flex-none rounded-full bg-primary"
                  />
                ) : null}
              </TabsTrigger>
              <CloseSlot
                slot={slot}
                onClose={onClose}
                className="ml-0.5 p-0.5"
              />
            </span>
          );
        })}
      </TabsList>
    </div>
  );
};

export default function ElementSideView() {
  const { state: raw, dispatch } = useElementSidebar();
  const state = { ...raw, slots: ordered(raw.slots) };
  const title = useSlotTitle();
  const { back } = useSidebarHistory();
  const { t } = useTranslation();
  const fresh = useFreshSlots();
  const isMobile = useIsMobile();
  const askClaimsScreen = useRecoilValue(askClaimsScreenState);
  const [isVisible, setIsVisible] = useState(false);

  const active = state.active ?? state.slots[0]?.id ?? '';
  const current = state.slots.find((slot) => slot.id === active);
  // A property of the slot now. It used to be `title === 'canvas'`, which
  // made a panel titled "canvas" in any language a different widget.
  const isCanvas = !!current?.canvas;
  // A canvas gives up its header — but only while it is the whole panel.
  // With a second slot beside it the header is where the tab strip lives,
  // and dropping it strands the user on the canvas.
  const chromeless = isCanvas && state.slots.length === 1;
  // With one slot there is no strip to carry a "×", so the header does.
  const soleSlot = state.slots.length === 1 ? current : undefined;

  useEffect(() => {
    if (state.visible) {
      // Delay setting visibility to trigger animation
      requestAnimationFrame(() => {
        setIsVisible(true);
      });
    } else {
      setIsVisible(false);
    }
  }, [state.visible]);

  if (!state.visible) return null;

  const close = (id: string) => dispatch({ op: 'close', slot: id });
  const hasStrip = state.slots.length > 1;
  // The previous *tab*, as in a browser; putting the panel away is the
  // handle's. Disabled rather than absent with nowhere to go, so the pills
  // do not shift under the pointer.
  const backLabel = t('chat.input.actions.previousSidePanelTab', {
    defaultValue: 'Previous tab'
  });
  const backButton = (
    <Button
      id="side-view-back"
      className="-ml-1.5 size-7 flex-none"
      onClick={back}
      disabled={!back}
      size="icon"
      variant="ghost"
      aria-label={backLabel}
      title={backLabel}
    >
      <ArrowLeft />
    </Button>
  );
  const onValueChange = (slot: string) => dispatch({ op: 'activate', slot });

  if (isMobile) {
    return (
      <Sheet
        open={!askClaimsScreen}
        onOpenChange={(open) => !open && dispatch({ op: 'hide' })}
      >
        {/* Almost the whole screen: the sheet's default three quarters left a
            product card squeezed against a 175px image on a phone. */}
        <SheetContent
          className={cn(
            'md:hidden flex flex-col w-[95vw] sm:max-w-[95vw] bg-panel',
            chromeless && 'p-0'
          )}
        >
          <Tabs
            value={active}
            onValueChange={onValueChange}
            className="flex flex-col flex-grow overflow-hidden"
          >
            {!chromeless ? (
              <SheetHeader>
                <div className="flex items-center gap-1">
                  {/* With a strip the active tab already says this, so the
                      title is for a screen reader only -- the dialog still
                      needs one. */}
                  <SheetTitle
                    id="side-view-title"
                    className={cn('flex-grow', hasStrip && 'sr-only')}
                  >
                    {title(current)}
                  </SheetTitle>
                  {soleSlot ? (
                    <CloseSlot slot={soleSlot} onClose={close} />
                  ) : null}
                </div>
              </SheetHeader>
            ) : null}
            {/* `pr-8` keeps the last pill clear of the sheet's own "×",
                which is absolutely placed in this corner and is the way
                back on a phone. */}
            <div className="pr-8 empty:hidden">
              <Strip
                slots={state.slots}
                active={active}
                fresh={fresh}
                onClose={close}
              />
            </div>
            <div
              id="side-view-content"
              className={cn(
                'overflow-auto flex-grow flex flex-col',
                isCanvas ? 'p-0' : 'gap-4 mt-4'
              )}
            >
              <Bodies slots={state.slots} active={active} />
            </div>
          </Tabs>
        </SheetContent>
      </Sheet>
    );
  }

  return (
    <>
      {/* `-ml-px` puts the separator under the feed's last pixel, where the
          panel's handle ends: the resize library hears a press within 5px
          of the separator (15 for a finger), and yields only to what lies
          over it. Side by side, half of the handle would not click. */}
      <ResizableHandle className="-ml-px sm:hidden md:block bg-transparent" />
      <ResizablePanel
        minSize={isCanvas ? 30 : 10}
        defaultSize={50}
        className={`md:flex flex-col flex-grow sm:hidden transform transition-transform duration-300 ease-in-out ${
          isVisible ? 'translate-x-0' : 'translate-x-full'
        }`}
      >
        {/* Docked to the window's right and bottom edges: a 16px margin on
            the right read as a stray gap between the panel and the edge. */}
        <aside className="relative flex-grow overflow-auto">
          <Card className="overflow-auto h-full relative flex flex-col bg-panel rounded-none rounded-tl-xl border-b-0 border-r-0">
            <Tabs
              value={active}
              onValueChange={onValueChange}
              className="flex flex-col flex-grow"
            >
              {chromeless ? null : (
                <div
                  id="side-view-title"
                  className={cn(
                    'text-foreground px-6 flex items-center gap-1',
                    hasStrip ? 'py-3' : 'text-lg font-semibold py-4'
                  )}
                >
                  {hasStrip ? (
                    // No title over a strip: it would only repeat the active
                    // tab.
                    <Strip
                      slots={state.slots}
                      active={active}
                      fresh={fresh}
                      onClose={close}
                      lead={backButton}
                    />
                  ) : (
                    <>
                      <span className="flex-grow">{title(current)}</span>
                      {soleSlot ? (
                        <CloseSlot slot={soleSlot} onClose={close} />
                      ) : null}
                    </>
                  )}
                </div>
              )}
              <CardContent
                id="side-view-content"
                className={cn(
                  'flex flex-col flex-grow',
                  isCanvas ? 'p-0' : 'gap-4'
                )}
              >
                <Bodies slots={state.slots} active={active} />
              </CardContent>
            </Tabs>
          </Card>
        </aside>
      </ResizablePanel>
    </>
  );
}
