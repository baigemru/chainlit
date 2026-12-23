import { MoreHorizontal } from 'lucide-react';
import { memo } from 'react';
import { useNavigate } from 'react-router-dom';

import { useAuth, useConfig } from '@chainlit/react-client';

import ButtonLink from '@/components/ButtonLink';
import Wordmark from '@/components/Wordmark';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu';
import { useSidebar } from '@/components/ui/sidebar';

import { useIsMobile } from '@/hooks/use-mobile';
import { useHasLeftSidebar } from '@/hooks/useHasLeftSidebar';

import ApiKeys from './ApiKeys';
import ChatProfiles from './ChatProfiles';
import Crumb from './Crumb';
import NewChatButton from './NewChat';
import ReadmeButton from './Readme';
import ShareButton from './Share';
import SidebarTrigger from './SidebarTrigger';
import { ThemeToggle } from './ThemeToggle';
import UserNav from './UserNav';

/** The built-in header buttons, in the order the header places them. */
export const HEADER_ITEMS = [
  'new_chat',
  'chat_profiles',
  'share',
  'readme',
  'api_keys',
  'theme',
  'user_nav'
] as const;

/** Mirrors `DEFAULT_MOBILE_HEADER` in `backend/chainlit/config.py`. */
export const DEFAULT_MOBILE_HEADER: string[] = [
  'new_chat',
  'chat_profiles',
  'user_nav'
];

/**
 * Whether a built-in button keeps its place in the header of a narrow
 * screen. Everything else moves into the overflow menu — including, if the
 * config says so, the user menu, which is why the overflow is a button of
 * its own and not a section of the avatar's dropdown.
 */
export function staysInHeader(name: string, mobileHeader?: string[]): boolean {
  return (mobileHeader ?? DEFAULT_MOBILE_HEADER).includes(name);
}

const Header = memo(() => {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { config } = useConfig();
  const { open, openMobile, isMobile: sidebarIsMobile } = useSidebar();
  // The layout is decided by the viewport, never by the `device` label: the
  // label picks what is offered, the width picks how it is drawn.
  const isMobile = useIsMobile();

  const sidebarOpen = sidebarIsMobile ? openMobile : open;

  const inSidebar = useHasLeftSidebar();
  const showNewChat = inSidebar ? !sidebarOpen : true;

  const links = (config?.ui?.header_links || []).filter(
    (link) => !link.authenticated_only || !!user
  );
  const pinnedLinks = isMobile
    ? links.filter((link) => link.collapse_on_mobile === false)
    : links;
  const collapsedLinks = isMobile
    ? links.filter((link) => link.collapse_on_mobile !== false)
    : [];

  const mobileHeader = config?.ui?.mobile_header;
  const stays = (name: string) =>
    !isMobile || staysInHeader(name, mobileHeader);

  // Whether a collapsed button would draw anything at all — each of them
  // hides itself when its feature is off, and an overflow button that opens
  // an empty menu is worse than no overflow button.
  // A phone with the left panel has «Новый чат» at the head of its sheet; a
  // second copy folded into the overflow menu would conjure a "…" button
  // for nothing but a duplicate.
  const newChatInMenu = showNewChat && !(isMobile && inSidebar);
  const drawn: Record<string, boolean> = {
    new_chat: newChatInMenu,
    chat_profiles: (config?.chatProfiles?.length ?? 0) > 1,
    share: Boolean(config?.dataPersistence && (config as any)?.threadSharing),
    readme: !!config?.markdown,
    api_keys: !!config?.userEnv?.length,
    // The theme is a row of the user menu once there is a user; the header
    // draws its own switch only for a deployment nobody logs in to.
    theme: !user,
    user_nav: !!user
  };
  const hasOverflow =
    collapsedLinks.length > 0 ||
    HEADER_ITEMS.some((name) => !stays(name) && drawn[name]);

  const renderLink = (
    link: (typeof links)[number],
    index: number,
    prefix: string
  ) => (
    <ButtonLink
      key={`${prefix}-${link.name}-${link.url}-${index}`}
      name={link.name}
      displayName={link.display_name}
      iconUrl={link.icon_url}
      iconUrlLight={link.icon_url_light}
      iconUrlDark={link.icon_url_dark}
      iconMask={link.icon_mask}
      url={link.url}
      target={link.target}
      labelUrl={link.label_url}
      labelRefreshInterval={link.label_refresh_interval}
    />
  );

  // `flex-none`: in the page's column the header kept its height only while
  // the work area fitted; a tall panel squeezed it until the buttons touched
  // the panel's top edge.
  return (
    <div
      className="relative flex h-14 flex-none items-center justify-between gap-1 border-b px-2 md:h-16 md:gap-2 md:px-8"
      id="header"
    >
      <div className="flex items-center">
        {inSidebar && !sidebarOpen ? <SidebarTrigger /> : null}
        {/* The app's own name, set in the header's own type rather than
            fetched as a picture: a deployment that has a logo file already
            has `Logo`, and one that has not must not be told to draw a PNG
            to put its name on the screen. Deliberately outside
            `HEADER_ITEMS` — that list is what `hasOverflow` counts, and a
            wordmark has no menu row to fold into, so counting it would
            conjure an overflow button with an empty menu behind it. It still
            answers to `mobile_header`, which is how a phone is given the
            choice between the name and the three buttons it has room for. */}
        {/* The app's mark where the panel that carries it is not on screen:
            a phone (when `mobile_header` names it) or a folded panel. */}
        {config?.ui?.header_wordmark &&
        stays('wordmark') &&
        (isMobile || !inSidebar || !sidebarOpen) ? (
          <Wordmark id="header-wordmark" className="px-1 md:px-2" />
        ) : null}
        {isMobile ? null : <Crumb />}
        {showNewChat && stays('new_chat') ? (
          <NewChatButton navigate={navigate} />
        ) : null}

        {stays('chat_profiles') ? <ChatProfiles navigate={navigate} /> : null}
      </div>

      <div />
      <div className="flex items-center gap-1 md:gap-2">
        {stays('share') ? <ShareButton /> : null}
        {stays('readme') ? <ReadmeButton /> : null}
        {stays('api_keys') ? <ApiKeys /> : null}
        {pinnedLinks.map((link, index) => renderLink(link, index, 'header'))}
        {!user && stays('theme') ? <ThemeToggle /> : null}
        {stays('user_nav') ? <UserNav /> : null}
        {hasOverflow ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                id="header-overflow-button"
                size="icon"
                variant="ghost"
                className="text-muted-foreground hover:text-muted-foreground"
              >
                <MoreHorizontal className="!size-5" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-[12rem]">
              {/* The buttons that own a dialog of their own are rendered as
                  themselves, not as menu rows: their dialog is mounted here
                  and a row that closed the menu would take it down with it. */}
              {newChatInMenu && !stays('new_chat') ? (
                <div className="flex items-center px-1 py-0.5">
                  <NewChatButton navigate={navigate} />
                </div>
              ) : null}
              {!stays('chat_profiles') ? (
                <div className="flex items-center px-1 py-0.5">
                  <ChatProfiles navigate={navigate} />
                </div>
              ) : null}
              {!stays('share') ? <ShareButton collapsed /> : null}
              {!stays('readme') ? <ReadmeButton collapsed /> : null}
              {!stays('api_keys') ? <ApiKeys collapsed /> : null}
              {collapsedLinks.map((link, index) => (
                <div
                  key={`overflow-${link.name}-${link.url}-${index}`}
                  className="flex items-center px-1 py-0.5"
                >
                  {renderLink(link, index, 'overflow')}
                </div>
              ))}
              {!user && !stays('theme') ? <ThemeToggle collapsed /> : null}
              {!stays('user_nav') ? <UserNav collapsed /> : null}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : null}
      </div>
    </div>
  );
});

export { Header };
