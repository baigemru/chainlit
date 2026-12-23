import { layerHash } from '@/lib/accountLayer';
import { cn } from '@/lib/utils';
import { ChevronRight, LogOut } from 'lucide-react';
import { type ReactNode, useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useRecoilValue } from 'recoil';

import {
  type IWalletLabel,
  accountBadgeState,
  useApi,
  useAuth,
  useConfig
} from '@chainlit/react-client';

import { firstOpen, menuPages } from '@/components/AccountPage/pages';
import { resolveForm } from '@/components/SchemaForm/resolve';
import { useTheme } from '@/components/ThemeProvider';
import UserAvatar from '@/components/UserAvatar';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu';
import {
  Popover,
  PopoverContent,
  PopoverTrigger
} from '@/components/ui/popover';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle
} from '@/components/ui/sheet';
import { Translator } from 'components/i18n';
import { useTranslation } from 'components/i18n/Translator';

import { useIsMobile } from '@/hooks/use-mobile';
import { useAccountLayer } from '@/hooks/useAccountLayer';
import { useOpenHref } from '@/hooks/useOpenHref';

import WalletLimits, { useWalletSections } from './WalletLimits';

/**
 * Everything about the person and their money, behind the avatar.
 *
 * One handle for the account: the name, the balance with its top-up, the
 * plan when the application has one, the account page, the theme and the
 * door out. The header keeps only a compact balance beside the avatar -- a
 * click on it opens this same menu -- so neither the theme switch nor a
 * "buy" link stands in the header on its own.
 *
 * A computer gets a dropdown, a phone a bottom sheet with the same rows: at
 * 380 px a dropdown hangs off the edge and the theme segments do not fit its
 * width. In the header's overflow menu (`collapsed`) the rows are drawn
 * straight into that menu.
 *
 * The balance is the application's words, fetched from `ui.wallet.label_url`
 * (`IWalletLabel`): the engine knows nothing about money. Opening the menu
 * re-fetches it, so the figure in the block is never a minute old.
 */

interface Props {
  /**
   * Render the menu's rows straight into the header's overflow menu instead
   * of behind an avatar of its own.
   */
  collapsed?: boolean;
}

type Theme = 'light' | 'dark' | 'system';
const THEMES: Theme[] = ['light', 'dark', 'system'];

/**
 * The wallet's words, or `undefined` while there are none.
 *
 * Keyed on the user as well as the config: the endpoint is the user's
 * money, and a login page asking for it would only collect a 401.
 */
export function useWallet() {
  const { config } = useConfig();
  const { user } = useAuth();
  const wallet = config?.ui?.wallet;
  const { data, mutate } = useApi<IWalletLabel>(
    wallet && user ? wallet.label_url : null,
    {
      refreshInterval: wallet?.refresh_interval
        ? wallet.refresh_interval * 1000
        : 0
    }
  );
  return {
    wallet,
    label: wallet && user ? data : undefined,
    refresh: () => (wallet && user ? mutate() : undefined)
  };
}

/**
 * «Светлая · Тёмная · Системная» as one row. In the dropdown each segment is
 * a menu item, so the keyboard reaches it, whose `onSelect` is cancelled:
 * the menu stays open and the change is seen with the menu still there.
 */
function ThemeSegments({ inMenu }: { inMenu: boolean }) {
  const { theme, setTheme } = useTheme();
  const { t } = useTranslation();
  return (
    <div
      role="radiogroup"
      aria-label={t('navigation.user.menu.theme')}
      data-user-menu-theme=""
      className={cn('flex rounded-md border p-0.5', !inMenu && 'w-full')}
    >
      {THEMES.map((value) => {
        const className = cn(
          'cursor-pointer rounded px-2 py-0.5 text-xs text-muted-foreground hover:text-foreground focus:bg-accent focus:text-foreground focus:outline-none',
          !inMenu && 'flex-1 py-1.5 text-center text-sm',
          theme === value && 'bg-accent font-medium text-foreground'
        );
        const label = (
          <Translator path={`navigation.user.menu.themeOption.${value}`} />
        );
        return inMenu ? (
          <DropdownMenuItem
            key={value}
            role="radio"
            aria-checked={theme === value}
            data-theme-option={value}
            onSelect={(e) => {
              e.preventDefault();
              setTheme(value);
            }}
            className={className}
          >
            {label}
          </DropdownMenuItem>
        ) : (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={theme === value}
            data-theme-option={value}
            onClick={() => setTheme(value)}
            className={className}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}

interface BodyProps {
  /** Rows are dropdown items (keyboard, close on pick) or plain buttons (sheet). */
  inMenu: boolean;
  onDone: () => void;
}

function MenuBody({ inMenu, onDone }: BodyProps) {
  const { user, logout } = useAuth();
  const { config } = useConfig();
  const navigate = useNavigate();
  const openHref = useOpenHref();
  const badge = useRecoilValue(accountBadgeState);
  const { wallet, label } = useWallet();

  if (!user) return null;
  const displayName = user.display_name || user.identifier;
  // An address under the name when there is one: the provider's, or the
  // identifier itself when the provider made the address the identifier.
  const email =
    (user.metadata?.email as string | undefined) ||
    (user.identifier.includes('@') && user.identifier !== displayName
      ? user.identifier
      : undefined);
  const account = config?.ui?.account;
  const unseen = badge ?? 0;
  const pages = account?.schema ? menuPages(resolveForm(account.schema)) : [];

  const go = (url: string) => {
    onDone();
    openHref(url);
  };

  const row = (key: string, onSelect: () => void, children: ReactNode) =>
    inMenu ? (
      <DropdownMenuItem
        key={key}
        data-user-menu-row={key}
        onSelect={onSelect}
        className="py-2"
      >
        {children}
      </DropdownMenuItem>
    ) : (
      <button
        key={key}
        type="button"
        data-user-menu-row={key}
        onClick={onSelect}
        className="flex w-full items-center gap-2 rounded-md px-2 py-2.5 text-left text-sm hover:bg-accent"
      >
        {children}
      </button>
    );

  const topupLabel = wallet?.topup_label || (
    <Translator path="navigation.user.menu.topup" />
  );
  const topup = wallet?.topup_url ? (
    inMenu ? (
      <DropdownMenuItem asChild className="p-0 focus:bg-transparent">
        <Button asChild size="sm" data-user-menu-topup="">
          <a
            href={wallet.topup_url}
            target={wallet.topup_target}
            rel="noopener noreferrer"
          >
            {topupLabel}
          </a>
        </Button>
      </DropdownMenuItem>
    ) : (
      <Button asChild size="sm" data-user-menu-topup="">
        <a
          href={wallet.topup_url}
          target={wallet.topup_target}
          rel="noopener noreferrer"
          onClick={() => onDone()}
        >
          {topupLabel}
        </a>
      </Button>
    )
  ) : null;

  return (
    <div className="flex flex-col gap-1" data-user-menu="">
      <div className="flex items-center gap-2.5 px-2 py-1.5">
        <UserAvatar
          displayName={displayName}
          image={user.metadata?.image}
          className="h-8 w-8"
        />
        <div className="flex min-w-0 flex-col">
          <span className="truncate text-sm font-medium" data-user-menu-name="">
            {displayName}
          </span>
          {email ? (
            <span className="truncate text-xs text-muted-foreground">
              {email}
            </span>
          ) : null}
        </div>
      </div>

      {wallet ? (
        <div
          data-user-menu-wallet=""
          data-tone={label?.tone || 'ok'}
          className="flex items-center gap-3 rounded-md bg-muted/60 px-2.5 py-2"
        >
          <div className="flex min-w-0 flex-1 flex-col">
            <span className="text-xs text-muted-foreground">
              <Translator path="navigation.user.menu.balance" />
            </span>
            <span
              data-user-menu-balance=""
              className={cn(
                'truncate text-base font-semibold',
                label?.tone === 'debt' && 'text-destructive'
              )}
            >
              {label?.label ?? '…'}
            </span>
            {label?.note ? (
              <span className="text-xs text-muted-foreground">
                {label.note}
              </span>
            ) : null}
          </div>
          {topup}
        </div>
      ) : null}

      {label?.plan
        ? row(
            'plan',
            () => go(label.plan_url || layerHash()),
            <>
              <span className="truncate text-muted-foreground">
                {label.plan}
              </span>
              <ChevronRight className="ml-auto size-4" />
            </>
          )
        : null}

      {/* One row per settings page of the account (`stack` and `list`
          groups; the pages the left panel pins are the panel's). An
          account whose schema has not arrived is one row to its first page. */}
      {account?.enabled
        ? (pages.length
            ? pages
            : [{ group: '', layout: 'stack' as const, sections: [] }]
          ).map((page, index) =>
            row(
              index === 0 ? 'account' : `account-${index}`,
              () =>
                go(layerHash(page.sections.length ? firstOpen(page) : null)),
              <>
                <span className="truncate">
                  {page.group || account.title || (
                    <Translator path="navigation.user.menu.account" />
                  )}
                </span>
                {index === 0 && unseen > 0 ? (
                  <Badge
                    variant="destructive"
                    data-testid="user-nav-account-count"
                    className="px-1.5 py-0"
                  >
                    {unseen}
                  </Badge>
                ) : null}
                <ChevronRight className="ml-auto size-4" />
              </>
            )
          )
        : null}

      {/* A phone's sheet gives the segments the whole width (larger
          targets); the dropdown keeps label and segments on one line. */}
      <div
        className={cn(
          'flex gap-2 px-2 py-1.5 text-sm',
          inMenu ? 'items-center' : 'flex-col'
        )}
      >
        <span>
          <Translator path="navigation.user.menu.theme" />
        </span>
        <span className={inMenu ? 'ml-auto' : 'w-full'}>
          <ThemeSegments inMenu={inMenu} />
        </span>
      </div>

      {inMenu ? (
        <DropdownMenuSeparator />
      ) : (
        <div className="my-1 h-px bg-border" />
      )}

      {row(
        'logout',
        () => {
          onDone();
          // Home first, then the logout's reload. The address bar is the
          // thread request now, so reloading on `/thread/<id>` would hand
          // the next person to log in here a request for the previous
          // user's conversation -- the server disowns it, but the address
          // must not carry it in the first place. `logout` awaits the
          // network before it reloads, so the router's replaceState has
          // landed long before the page goes.
          navigate('/', { replace: true });
          logout(true);
        },
        <>
          <Translator path="navigation.user.menu.logout" />
          <LogOut className="ml-auto size-4" />
        </>
      )}
    </div>
  );
}

/**
 * «257 кр.» beside the avatar. With `[UI.wallet] sections` a click opens
 * «Лимиты» -- a popover under the chip, a bottom sheet on a phone; without
 * them it opens the user menu, which has the same balance.
 */
function WalletChip({ onOpen }: { onOpen: () => void }) {
  const { label, refresh } = useWallet();
  const sections = useWalletSections();
  const isMobile = useIsMobile();
  const { t } = useTranslation();
  const layer = useAccountLayer();
  const { key } = useLocation();
  const [open, setOpen] = useState(false);

  // Whatever moves the address -- «Открыть в кабинете», a button that opens
  // a thread or a page, a link inside a section -- leaves «Лимиты» behind.
  useEffect(() => setOpen(false), [key]);

  if (!label) return null;

  const show = (next: boolean) => {
    if (next) refresh();
    setOpen(next);
  };
  // Under the account layer the sections are on screen already: the chip
  // goes to the first of them there rather than drawing the same form twice.
  const inLayer = layer.isOpen && sections.length > 0;
  const limits = sections.length > 0 && !inLayer;

  const chip = (
    <Button
      id="wallet-chip"
      variant="outline"
      size="sm"
      data-tone={label.tone || 'ok'}
      aria-expanded={limits && isMobile ? open : undefined}
      // The popover's trigger opens it itself; the sheet, the layer and the
      // menu are opened from here.
      onClick={
        inLayer
          ? () => layer.open(sections[0].name)
          : !limits
            ? onOpen
            : isMobile
              ? () => show(true)
              : undefined
      }
      className={cn(
        'h-9 whitespace-nowrap rounded-[12px] bg-secondary px-3 text-sm font-semibold max-md:px-2.5',
        label.tone === 'debt' && 'border-destructive/50 text-destructive'
      )}
    >
      {label.short || label.label}
    </Button>
  );

  if (!limits) return chip;

  const body = (title?: ReactNode) => (
    <WalletLimits
      sections={sections}
      onDone={() => show(false)}
      onAction={refresh}
      title={title}
    />
  );

  if (isMobile) {
    return (
      <>
        {chip}
        <Sheet open={open} onOpenChange={show}>
          <SheetContent
            side="bottom"
            className="max-h-[85svh] overflow-y-auto rounded-t-xl px-4 pb-6 pt-8"
            data-wallet-sheet=""
          >
            <SheetDescription className="sr-only">
              {label.label}
            </SheetDescription>
            {body(
              <SheetTitle className="text-left font-heading text-lg font-medium">
                {t('account.limits.title')}
              </SheetTitle>
            )}
          </SheetContent>
        </Sheet>
      </>
    );
  }

  return (
    <Popover open={open} onOpenChange={show}>
      <PopoverTrigger asChild>{chip}</PopoverTrigger>
      <PopoverContent
        align="end"
        data-wallet-popover=""
        aria-label={t('account.limits.title')}
        className="max-h-[min(80vh,640px)] w-[380px] overflow-y-auto p-4"
      >
        {body()}
      </PopoverContent>
    </Popover>
  );
}

export default function UserNav({ collapsed }: Props) {
  const { user } = useAuth();
  const isMobile = useIsMobile();
  const badge = useRecoilValue(accountBadgeState);
  const { refresh } = useWallet();
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);

  if (!user) return null;
  const displayName = user.display_name || user.identifier;

  const setMenu = (next: boolean) => {
    if (next) refresh();
    setOpen(next);
  };

  if (collapsed) {
    return <MenuBody inMenu onDone={() => undefined} />;
  }

  const avatar = (
    <Button
      id="user-nav-button"
      variant="ghost"
      className="relative h-9 w-9 rounded-full p-0"
      aria-label={t('navigation.user.menu.open')}
      onClick={isMobile ? () => setMenu(true) : undefined}
    >
      <UserAvatar
        displayName={displayName}
        image={user.metadata?.image}
        unseen={badge ?? 0}
        className="h-9 w-9"
      />
    </Button>
  );

  if (isMobile) {
    return (
      <div className="flex items-center gap-1">
        <WalletChip onOpen={() => setMenu(true)} />
        {avatar}
        <Sheet open={open} onOpenChange={setMenu}>
          <SheetContent
            side="bottom"
            className="rounded-t-xl px-3 pb-6 pt-8"
            data-user-menu-sheet=""
          >
            <SheetTitle className="sr-only">{displayName}</SheetTitle>
            <SheetDescription className="sr-only">
              {t('navigation.user.menu.open')}
            </SheetDescription>
            <MenuBody inMenu={false} onDone={() => setMenu(false)} />
          </SheetContent>
        </Sheet>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <WalletChip onOpen={() => setMenu(true)} />
      <DropdownMenu open={open} onOpenChange={setMenu}>
        <DropdownMenuTrigger asChild>{avatar}</DropdownMenuTrigger>
        <DropdownMenuContent className="w-80 p-1.5" align="end">
          <MenuBody inMenu onDone={() => setMenu(false)} />
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
