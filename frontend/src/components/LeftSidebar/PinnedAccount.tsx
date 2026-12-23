import { cn } from '@/lib/utils';
import { ChevronDown, MoreHorizontal, SlidersHorizontal } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useRecoilValue } from 'recoil';

import { accountBadgeState } from '@chainlit/react-client';

import { firstOpen } from '@/components/AccountPage/pages';
import Icon from '@/components/Icon';
import type { ResolvedTab } from '@/components/SchemaForm/resolve';
import SoonChip from '@/components/SoonChip';
import { Translator } from '@/components/i18n';
import { useTranslation } from '@/components/i18n/Translator';
import { Button } from '@/components/ui/button';
import {
  SidebarGroup,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSub
} from '@/components/ui/sidebar';

import { useAccountLayer } from '@/hooks/useAccountLayer';

import { usePinnedSections } from './usePinnedSections';

function Row({ tab, active }: { tab: ResolvedTab; active?: string }) {
  const unseen = useRecoilValue(accountBadgeState) ?? 0;
  const { link } = useAccountLayer();
  const body = (
    <>
      <Icon
        name={tab.icon || 'settings-2'}
        className="!size-[17px] text-muted-foreground"
      />
      <span className="truncate">{tab.title}</span>
      {tab.soon ? <SoonChip className="ml-auto" /> : null}
      {tab.badge && unseen > 0 ? (
        <span
          data-panel-badge=""
          className="ml-auto min-w-5 shrink-0 rounded-full bg-primary px-1.5 text-center text-[11px] font-semibold leading-5 text-primary-foreground"
        >
          {unseen}
        </span>
      ) : null}
    </>
  );
  return (
    <SidebarMenuItem>
      {tab.soon ? (
        <SidebarMenuButton
          aria-disabled
          data-soon=""
          className="h-9 cursor-default hover:bg-transparent"
        >
          {body}
        </SidebarMenuButton>
      ) : (
        <SidebarMenuButton
          asChild
          className="h-9"
          isActive={tab.name === active}
        >
          <Link {...link(tab.name)}>{body}</Link>
        </SidebarMenuButton>
      )}
    </SidebarMenuItem>
  );
}

/**
 * The account sections the application pinned (`x-pinned: true`): the
 * panel's «Разделы», the pages where the user's work lives, above the chat
 * history. Captioned with the group of the first of them.
 *
 * Read off `ui.account.schema`, which `/project/settings` carries, and not
 * off `GET /project/account`: that route is the occasion on which the
 * application marks things seen, and the panel draws on every page.
 *
 * When the application keeps a layout (`x-panel`), the sections the user
 * moved out sit under a folding «Ещё», and «Настроить разделы» opens the
 * editor in the panel's place (`onCustomize`) -- a small icon on the
 * caption's line, not a row of its own.
 *
 * Settings pages the application placed in the panel (`x-place: "panel"`,
 * e.g. «Настройки модулей») follow as rows of their own.
 *
 * A section marked `x-soon` keeps its row with a "soon" chip and opens
 * nothing.
 */
export default function PinnedAccount({
  onCustomize
}: {
  onCustomize?: () => void;
}) {
  const { enabled, customizable, group, shown, more, settings } =
    usePinnedSections();
  // The section the account layer has open over the page, if any.
  const { section: active, link } = useAccountLayer();
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const expanded = open || more.some((tab) => tab.name === active);

  if (!enabled) return null;

  return (
    <SidebarGroup className="py-0">
      {group || (customizable && onCustomize) ? (
        <SidebarGroupLabel className="h-8 justify-between gap-2 pr-1 text-xs font-semibold">
          <span className="truncate">{group}</span>
          {customizable && onCustomize ? (
            // A small icon on the caption's line, always visible (a phone
            // has no hover): an editor of the list, not a row of it.
            <Button
              type="button"
              size="icon"
              variant="ghost"
              data-panel-customize=""
              aria-label={t('account.panel.customize')}
              title={t('account.panel.customize')}
              onClick={onCustomize}
              className="size-7 shrink-0 rounded-md text-muted-foreground hover:bg-sidebar-accent hover:text-foreground"
            >
              <SlidersHorizontal className="!size-[15px]" />
            </Button>
          ) : null}
        </SidebarGroupLabel>
      ) : null}
      <SidebarMenu>
        {shown.map((tab) => (
          <Row key={tab.name} tab={tab} active={active} />
        ))}
        {more.length > 0 ? (
          <SidebarMenuItem>
            <SidebarMenuButton
              className="h-9"
              aria-expanded={expanded}
              data-panel-more=""
              onClick={() => setOpen(!expanded)}
            >
              <MoreHorizontal className="!size-[17px] text-muted-foreground" />
              <Translator path="account.panel.more" />
              <ChevronDown
                className={cn(
                  'ml-auto !size-4 text-muted-foreground transition-transform',
                  !expanded && '-rotate-90'
                )}
              />
            </SidebarMenuButton>
            {expanded ? (
              <SidebarMenuSub className="mr-0 border-l-0 pr-0">
                {more.map((tab) => (
                  <Row key={tab.name} tab={tab} active={active} />
                ))}
              </SidebarMenuSub>
            ) : null}
          </SidebarMenuItem>
        ) : null}
        {settings.map((page) => (
          <SidebarMenuItem key={page.group}>
            <SidebarMenuButton
              asChild
              className="h-9"
              data-panel-settings=""
              isActive={page.sections.some((tab) => tab.name === active)}
            >
              <Link {...link(firstOpen(page))}>
                <Icon
                  name="settings-2"
                  className="!size-[17px] text-muted-foreground"
                />
                <span className="truncate">{page.group}</span>
              </Link>
            </SidebarMenuButton>
          </SidebarMenuItem>
        ))}
      </SidebarMenu>
    </SidebarGroup>
  );
}
