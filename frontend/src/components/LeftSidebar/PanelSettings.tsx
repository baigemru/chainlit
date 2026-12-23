import { useMemo } from 'react';
import { Link } from 'react-router-dom';

import { firstOpen, panelPages } from '@/components/AccountPage/pages';
import Icon from '@/components/Icon';
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem
} from '@/components/ui/sidebar';

import { useAccountLayer } from '@/hooks/useAccountLayer';

import { useAccountForm } from './usePinnedSections';

/**
 * The settings pages the application placed in the panel
 * (`x-place: "panel"`, e.g. «Настройки модулей»): rows of the panel's header,
 * right under «Поиск по чатам» (owner 23.12) -- a place the panel leads to,
 * not one of the «Разделы» where the user's work lives. Each opens the
 * page's first open section in the account layer, and is the active row
 * while one of the page's sections is open. Nothing at all without such a
 * page.
 */
export default function PanelSettings() {
  const form = useAccountForm();
  const pages = useMemo(() => (form ? panelPages(form) : []), [form]);
  const { section: active, link } = useAccountLayer();

  if (pages.length === 0) return null;

  return (
    <SidebarMenu>
      {pages.map((page) => (
        <SidebarMenuItem key={page.group}>
          <SidebarMenuButton
            asChild
            className="h-9 gap-2.5 rounded-[10px] px-2.5"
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
  );
}
