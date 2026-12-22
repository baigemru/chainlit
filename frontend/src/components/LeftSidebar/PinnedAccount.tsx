import { cn } from '@/lib/utils';
import { useMemo } from 'react';
import { Link, useMatch } from 'react-router-dom';

import { useAuth, useConfig } from '@chainlit/react-client';

import { sectionHref } from '@/components/AccountPage/pages';
import Icon from '@/components/Icon';
import { resolveForm } from '@/components/SchemaForm/resolve';
import SoonChip from '@/components/SoonChip';
import {
  SidebarGroup,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem
} from '@/components/ui/sidebar';

/**
 * The account sections the application pinned (`x-pinned: true`): the
 * panel's «Разделы», the pages where the user's work lives, above the chat
 * history. Captioned with the group of the first of them.
 *
 * Read off `ui.account.schema`, which `/project/settings` carries, and not
 * off `GET /project/account`: that route is the occasion on which the
 * application marks things seen, and the panel draws on every page.
 *
 * A section marked `x-soon` keeps its row with a "soon" chip and opens
 * nothing.
 */
export default function PinnedAccount() {
  const { config } = useConfig();
  const { user } = useAuth();
  const match = useMatch('/account/:section');

  const account = config?.ui?.account;
  const schema = account?.schema;
  const tabs = useMemo(
    () => (schema ? resolveForm(schema).tabs.filter((tab) => tab.pinned) : []),
    [schema]
  );

  if (!account?.enabled || !schema || !user || tabs.length === 0) return null;
  const active = match?.params.section;

  return (
    <SidebarGroup className="py-0">
      {tabs[0].group ? (
        <SidebarGroupLabel className="h-8 text-xs font-semibold">
          {tabs[0].group}
        </SidebarGroupLabel>
      ) : null}
      <SidebarMenu>
        {tabs.map((tab) => {
          const body = (
            <>
              <Icon
                name={tab.icon || 'settings-2'}
                className="!size-[17px] text-muted-foreground"
              />
              <span className="truncate">{tab.title}</span>
              {tab.soon ? <SoonChip className="ml-auto" /> : null}
            </>
          );
          return (
            <SidebarMenuItem key={tab.name}>
              {tab.soon ? (
                <SidebarMenuButton
                  aria-disabled
                  data-soon=""
                  className={cn('h-9 cursor-default hover:bg-transparent')}
                >
                  {body}
                </SidebarMenuButton>
              ) : (
                <SidebarMenuButton
                  asChild
                  className="h-9"
                  isActive={tab.name === active}
                >
                  <Link to={sectionHref(tab.name)}>{body}</Link>
                </SidebarMenuButton>
              )}
            </SidebarMenuItem>
          );
        })}
      </SidebarMenu>
    </SidebarGroup>
  );
}
