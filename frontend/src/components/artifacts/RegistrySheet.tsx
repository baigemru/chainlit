import type { ReactElement } from 'react';
import { useTranslation } from 'react-i18next';

import { useArtifacts } from '@chainlit/react-client';

import {
  Popover,
  PopoverContent,
  PopoverTrigger
} from '@/components/ui/popover';
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetTrigger
} from '@/components/ui/sheet';

import { useIsMobile } from '@/hooks/use-mobile';

import ArtifactRegistry from './ArtifactRegistry';

/**
 * Where the chip opens the registry: a popover over the composer on a
 * computer, a sheet from the bottom on a phone.
 *
 * The phone's sheet is two thirds of the screen and not the side panel: the
 * panel there is a full-screen overlay, and the registry is a place to
 * choose what to write about -- the feed and the field have to be right
 * there when it closes. On a computer a popover anchored to the chip keeps
 * the feed and the panel as they were; a dialog would dim both for a choice
 * that takes one click.
 *
 * Both close on any choice. A row chooses: the chip moves (and flashes), the
 * tab switches, the panel stays where it was -- `select` in the client never
 * raises it. The arrow opens: the panel comes up on the artifact, on a phone
 * too, because that is what the person asked for. The panel half of both is
 * `useArtifacts`' own, so it happens once whoever calls it.
 */
export default function RegistrySheet({
  open,
  onOpenChange,
  trigger
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The chip's label button: what the popover is anchored to. */
  trigger: ReactElement;
}) {
  const { state, tree, select, open: openArtifact } = useArtifacts();
  const isMobile = useIsMobile();
  const { t } = useTranslation();

  const title = t('artifacts.registry.title', {
    count: state.artifacts.length,
    defaultValue: 'Everything in this chat · {{count}}'
  });

  const registry = (
    <ArtifactRegistry
      state={state}
      tree={tree}
      onSelect={(topic, aid) => {
        select(topic, aid);
        onOpenChange(false);
      }}
      onOpen={(aid) => {
        openArtifact(aid);
        onOpenChange(false);
      }}
    />
  );

  if (isMobile) {
    return (
      <Sheet open={open} onOpenChange={onOpenChange}>
        <SheetTrigger asChild>{trigger}</SheetTrigger>
        <SheetContent
          side="bottom"
          id="artifact-registry-sheet"
          // No description: the title and the tree under it are the whole
          // of what there is to say.
          aria-describedby={undefined}
          className="flex h-2/3 flex-col gap-2 rounded-t-2xl px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3"
        >
          <div
            aria-hidden
            className="mx-auto h-1 w-10 shrink-0 rounded-full bg-border"
          />
          <SheetTitle className="text-base">{title}</SheetTitle>
          <div className="min-h-0 flex-1 overflow-y-auto">{registry}</div>
        </SheetContent>
      </Sheet>
    );
  }

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <PopoverContent
        id="artifact-registry-popover"
        side="top"
        align="start"
        sideOffset={8}
        className="flex max-h-[min(60vh,560px)] w-[380px] flex-col gap-2 p-3"
      >
        <h2 className="text-sm font-semibold">{title}</h2>
        <div className="min-h-0 flex-1 overflow-y-auto">{registry}</div>
      </PopoverContent>
    </Popover>
  );
}
